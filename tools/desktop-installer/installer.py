#!/usr/bin/env python3
"""Safely install a selected NixOS host from the embedded configuration."""
from __future__ import annotations

import getpass
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT = "/mnt"
MAPPER = "cryptroot"
MARKER = "/etc/nixos-install-media"
SOURCE = "@SOURCE@"
MIN_DISK = 32 * 1024**3
GIB = 1024**3
USER_UID, USER_GID = 1000, 100
HOST_RE = re.compile(r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z", re.ASCII)
SOURCE_ENTRIES = ("flake.nix", "flake.lock", "INSTALLATION.md", "DESKTOP-TRIAL.md", "home", "hosts", "modules", "installer", "tools")


class InstallError(Exception):
    """A safe, user-facing installation failure."""


class Runner:
    def run(self, argv: list[str], *, input: str | None = None,
            capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(argv, input=input, text=True, capture_output=capture,
                              check=check, shell=False)


def command(runner: Runner, argv: list[str], *, capture: bool = False,
            input: str | None = None) -> str:
    try:
        result = runner.run(argv, input=input, capture=capture)
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError(f"Command failed: {argv[0]}") from exc
    return result.stdout if capture else ""


def parse_lsblk(data: str) -> list[dict[str, Any]]:
    try:
        rows = json.loads(data)["blockdevices"]
        if not isinstance(rows, list) or not all(isinstance(n, dict) for n in rows):
            raise ValueError
        return rows
    except (ValueError, KeyError, TypeError) as exc:
        raise InstallError("Could not parse block-device inventory") from exc


def descendants(node: dict[str, Any]) -> Iterable[dict[str, Any]]:
    yield node
    for child in node.get("children") or []:
        yield from descendants(child)


def _mountpoints(node: dict[str, Any]) -> list[str]:
    values = node.get("mountpoints")
    if values is None:
        values = [node.get("mountpoint")]
    return [str(v) for v in values if v]


def _identity(node: dict[str, Any], sysroot: str = "/sys") -> tuple[bool, str]:
    mm = node.get("maj:min")
    try:
        major, minor = (int(x) for x in str(mm).split(":"))
        resolved = (Path(sysroot) / "dev/block" / str(mm)).resolve(strict=True)
        holders = resolved / "holders"
        if not holders.is_dir():
            return False, "sysfs identity/holders unavailable"
        if any(holders.iterdir()):
            return False, "active device-mapper holder"
        dev = os.stat(str(node.get("path", "")))
        if not stat.S_ISBLK(dev.st_mode):
            return False, "not a block device"
        if (os.major(dev.st_rdev), os.minor(dev.st_rdev)) != (major, minor):
            return False, "block-device identity changed"
    except (OSError, ValueError, TypeError):
        return False, "missing or inaccessible sysfs/block identity"
    return True, ""


def label_conflicts(chosen: dict[str, Any], disks: list[dict[str, Any]]) -> list[str]:
    conflicts = []
    for disk in disks:
        if disk.get("path") == chosen.get("path"):
            continue
        for node in descendants(disk):
            if (node.get("partlabel") in {"NIXOS_EFI", "NIXOS_CRYPT"}
                    or node.get("label") == "NIXOS_ROOT"):
                conflicts.append(f"{disk.get('path')}: conflicting NixOS label")
                break
    return conflicts


def inspect_disks(disks: list[dict[str, Any]], required_size: int,
                  sysroot: str = "/sys") -> list[tuple[dict[str, Any], list[str]]]:
    result = []
    for disk in disks:
        if disk.get("type") != "disk":
            continue
        reasons: list[str] = []
        if disk.get("ro") in (True, 1, "1"):
            reasons.append("read-only")
        if disk.get("rm") in (True, 1, "1"):
            reasons.append("removable")
        if str(disk.get("tran") or "").lower() == "usb":
            reasons.append("USB transport")
        try:
            if int(disk.get("size") or 0) < required_size:
                reasons.append("too small")
        except (ValueError, TypeError):
            reasons.append("unknown size")
        for node in descendants(disk):
            if _mountpoints(node):
                reasons.append("mounted filesystem or active swap")
            if node.get("ro") in (True, 1, "1"):
                reasons.append("read-only descendant")
            ok, why = _identity(node, sysroot)
            if not ok:
                reasons.append(why)
        result.append((disk, list(dict.fromkeys(reasons))))
    return result


def disk_fingerprint(disk: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(disk.get(k) for k in ("path", "maj:min", "size", "model", "serial", "wwn"))


def disk_state(disk: dict[str, Any]) -> tuple[tuple[Any, ...], ...]:
    state = [(disk_fingerprint(node), node.get("type")) for node in descendants(disk)]
    return tuple(sorted(state, key=lambda row: str(row[0][0])))


def preflight(runner: Runner, *, system: str | None = None, source: str = SOURCE,
              root: str = ROOT, marker: str = MARKER, sysroot: str = "/sys",
              stdin_tty: bool | None = None, stdout_tty: bool | None = None) -> int:
    if os.geteuid() != 0:
        raise InstallError("Run this installer as root")
    if stdin_tty is None:
        stdin_tty = sys.stdin.isatty()
    if stdout_tty is None:
        stdout_tty = sys.stdout.isatty()
    if not stdin_tty or not stdout_tty:
        raise InstallError("Interactive terminal input and output are required")
    try:
        st = os.stat(marker)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise InstallError("Installation-media marker is not trusted")
    except OSError as exc:
        raise InstallError("Installation-media marker is unavailable") from exc
    if not Path(sysroot, "firmware/efi").is_dir():
        raise InstallError("Booted system is not in UEFI mode")
    if not (Path(source) / "flake.nix").is_file() or not (Path(source) / "flake.lock").is_file():
        raise InstallError("Embedded configuration source is incomplete")
    mapper = Path("/dev/mapper") / MAPPER
    if mapper.exists() or mapper.is_symlink():
        raise InstallError("/dev/mapper/cryptroot already exists")
    rp = Path(root)
    if rp.exists() or rp.is_symlink():
        try:
            st = rp.lstat()
            if (not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022
                    or any(rp.iterdir()) or os.path.ismount(root)):
                raise InstallError("/mnt must be absent or a safe, empty root-owned directory")
        except OSError as exc:
            raise InstallError("/mnt is not a safe directory") from exc
    if system is None:
        return MIN_DISK
    if (not system.startswith("/nix/store/")
            or not Path(system, "bin/switch-to-configuration").is_file()):
        raise InstallError("Built system path is invalid")
    req = command(runner, ["nix-store", "--query", "--requisites", system], capture=True)
    paths = req.splitlines()
    if not paths or system not in paths:
        raise InstallError("System closure query returned no complete closure")
    for item in paths:
        if not item.startswith("/nix/store/") or not Path(item).exists():
            raise InstallError("A required system closure path is missing or invalid")
    info = command(runner, ["nix", "path-info", "--offline", "--json", "--closure-size", system], capture=True)
    try:
        data = json.loads(info)
        entries = list(data.values()) if isinstance(data, dict) else data if isinstance(data, list) else None
        if not entries or not all(isinstance(item, dict) for item in entries):
            raise ValueError
        sizes = [int(item["closureSize"]) for item in entries]
        if any(size <= 0 for size in sizes):
            raise ValueError
        size = max(sizes)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise InstallError("Could not determine system closure size") from exc
    return max(MIN_DISK, size + 11 * GIB)


def collect_disks(runner: Runner) -> list[dict[str, Any]]:
    return parse_lsblk(command(runner, ["lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
        "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL"], capture=True))


def select_disk(runner: Runner, required: int, input_fn: Callable[[str], str],
                sysroot: str = "/sys") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    disks = collect_disks(runner)
    rows = inspect_disks(disks, required, sysroot)
    eligible = []
    for disk, reasons in rows:
        if reasons:
            print(f"REJECTED {disk.get('path')} model={disk.get('model') or '?'} serial={disk.get('serial') or '?'} size={disk.get('size')} bytes — {', '.join(reasons)}")
        else:
            eligible.append(disk)
    for index, disk in enumerate(eligible, 1):
        print(f"{index}: {disk.get('path')} model={disk.get('model') or '?'} serial={disk.get('serial') or '?'} size={disk.get('size')} bytes — eligible")
    if not eligible:
        raise InstallError("No eligible target disks")
    try:
        index = int(input_fn("Select eligible disk number: "))
    except (ValueError, TypeError) as exc:
        raise InstallError("Invalid disk selection") from exc
    if index < 1 or index > len(eligible):
        raise InstallError("Invalid disk selection")
    chosen = eligible[index - 1]
    if label_conflicts(chosen, disks):
        raise InstallError("Conflicting NixOS labels on other disks")
    return chosen, disks


def valid_host(name: str) -> bool:
    return isinstance(name, str) and HOST_RE.fullmatch(name) is not None


def available_hosts(source: str) -> list[str]:
    hosts = Path(source) / "hosts"
    if hosts.is_symlink() or not hosts.is_dir():
        raise InstallError("Embedded hosts directory is unavailable or unsafe")
    result = []
    for entry in hosts.iterdir():
        if (valid_host(entry.name) and not entry.is_symlink() and entry.is_dir()
                and (entry / "configuration.nix").is_file()
                and not (entry / "configuration.nix").is_symlink()
                and (entry / "hardware-configuration.nix").is_file()
                and not (entry / "hardware-configuration.nix").is_symlink()):
            result.append(entry.name)
    return sorted(result)


def select_host(source: str, input_fn: Callable[[str], str]) -> tuple[str, str | None]:
    hosts = available_hosts(source)
    for index, name in enumerate(hosts, 1):
        print(f"{index}: {name} (existing configuration)")
    print(f"{len(hosts) + 1}: new host")
    try:
        choice = int(input_fn("Select host number: "))
    except (ValueError, TypeError) as exc:
        raise InstallError("Invalid host selection") from exc
    if choice < 1 or choice > len(hosts) + 1:
        raise InstallError("Invalid host selection")
    if choice <= len(hosts):
        return hosts[choice - 1], None
    name = input_fn("New host name: ")
    if not valid_host(name):
        raise InstallError("Invalid host name")
    host_path = Path(source) / "hosts" / name
    if host_path.exists() or host_path.is_symlink():
        raise InstallError("Host path already exists")
    role = input_fn("Role (laptop or desktop): ")
    if role not in ("laptop", "desktop"):
        raise InstallError("Role must be exactly laptop or desktop")
    return name, role


def _copy_source(source: str, dest: str) -> None:
    src = Path(source)
    if src.is_symlink() or not src.is_dir():
        raise InstallError("Embedded configuration source is unsafe")
    for base, dirs, files in os.walk(src, followlinks=False):
        for name in dirs + files:
            entry = Path(base) / name
            try:
                mode = entry.lstat().st_mode
            except OSError as exc:
                raise InstallError("Embedded configuration changed while inspecting it") from exc
            if stat.S_ISLNK(mode):
                raise InstallError("Embedded configuration contains a symlink")
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise InstallError("Embedded configuration contains a non-regular entry")
    target = Path(dest)
    target.mkdir(mode=0o700)
    for name in SOURCE_ENTRIES:
        origin = src / name
        if not origin.exists():
            continue
        if origin.is_symlink():
            raise InstallError("Embedded configuration contains a symlink")
        output = target / name
        if origin.is_dir():
            shutil.copytree(origin, output, symlinks=False, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
        elif origin.is_file():
            shutil.copy2(origin, output, follow_symlinks=False)
        else:
            raise InstallError("Embedded configuration contains a non-regular source entry")
    if not (target / "flake.nix").is_file() or not (target / "flake.lock").is_file():
        raise InstallError("Embedded configuration source is incomplete")
    os.chmod(target, 0o700)


def prepare_configuration(runner: Runner, source: str, dest: str, host: str, role: str | None) -> str:
    if not valid_host(host):
        raise InstallError("Invalid host name")
    if role not in (None, "laptop", "desktop"):
        raise InstallError("Invalid host role")
    _copy_source(source, dest)
    hosts = Path(dest) / "hosts"
    hosts.mkdir(exist_ok=True)
    hostdir = hosts / host
    if role is None:
        if hostdir.is_symlink() or not hostdir.is_dir():
            raise InstallError("Selected existing host is unavailable")
        config = hostdir / "configuration.nix"
        hardware = hostdir / "hardware-configuration.nix"
        if config.is_symlink() or hardware.is_symlink() or not config.is_file() or not hardware.is_file():
            raise InstallError("Selected existing host configuration is unsafe or incomplete")
    else:
        if hostdir.exists() or hostdir.is_symlink():
            raise InstallError("Host path already exists")
        hostdir.mkdir()
        (hostdir / "configuration.nix").write_text(
            "{ ... }: {\n  imports = [ ../../modules/" + ("laptop" if role == "laptop" else "workstation") + ".nix ./hardware-configuration.nix ];\n}\n",
            encoding="utf-8")
        hardware = hostdir / "hardware-configuration.nix"
    generated = command(runner, ["nixos-generate-config", "--no-filesystems", "--show-hardware-config"], capture=True)
    detected = hostdir / "detected-hardware.nix"
    detected.write_text(generated, encoding="utf-8")
    hardware.write_text("{ ... }: { imports = [ ./detected-hardware.nix ../../modules/installer-storage.nix ]; }\n", encoding="utf-8")
    return dest


def build_configuration(runner: Runner, source: str, host: str, outlink: str) -> str:
    if not valid_host(host):
        raise InstallError("Invalid host name")
    # Raw logging suppresses trust prompts; closed stdin makes any trust ask default to no.
    command(runner, ["nix", "build", "--log-format", "raw", "--no-write-lock-file", "--no-update-lock-file", "--out-link", outlink,
                     "--max-jobs", "1", "--cores", "2",
                     f"path:{Path(source).resolve()}#nixosConfigurations.{host}.config.system.build.toplevel"], input="")
    output = Path(outlink)
    try:
        system = str(output.resolve(strict=True))
    except OSError as exc:
        raise InstallError("Nix build did not produce its output link") from exc
    if (not system.startswith("/nix/store/")
            or not Path(system, "bin/switch-to-configuration").is_file()):
        raise InstallError("Nix build output is not a NixOS system")
    return system


def confirmations(disk: dict[str, Any], input_fn: Callable[[str], str]) -> None:
    path = disk["path"]
    print(f"ALL contents of {path} (including Windows) will be erased. {disk.get('size')} bytes, model {disk.get('model') or '?' }.")
    print("GPT: EFI 1 GiB + LUKS2/ext4 for the remainder; no disk swap; this script makes no backup.")
    if input_fn(f"Type ERASE {path}: ") != f"ERASE {path}":
        raise InstallError("Disk-erasure confirmation did not match")
    if input_fn("Type I HAVE BACKED UP WHAT I NEED: ") != "I HAVE BACKED UP WHAT I NEED":
        raise InstallError("Backup acknowledgement did not match")


def password_hash(runner: Runner, getpass_fn: Callable[[str], str] = getpass.getpass) -> str:
    first = getpass_fn("New kettroni login password: ")
    second = getpass_fn("Confirm kettroni login password: ")
    if len(first) < 12:
        first = second = None
        raise InstallError("Password must be at least 12 characters")
    if first != second:
        first = second = None
        raise InstallError("Passwords do not match")
    try:
        hashed = command(runner, ["mkpasswd", "--method=yescrypt", "--stdin"], input=first + "\n", capture=True).strip()
    finally:
        first = second = None
    if not hashed.startswith("$y$") or "\n" in hashed:
        raise InstallError("Password hashing failed")
    return hashed


def verify_recheck(runner: Runner, chosen: dict[str, Any], required: int,
                   sysroot: str = "/sys") -> dict[str, Any]:
    now = collect_disks(runner)
    match = next((disk for disk in now if disk.get("path") == chosen.get("path")), None)
    if (match is None or match.get("type") != "disk"
            or disk_fingerprint(match) != disk_fingerprint(chosen)
            or disk_state(match) != disk_state(chosen)):
        raise InstallError("Selected disk identity or layout changed; refusing to erase")
    rows = {disk.get("path"): reasons for disk, reasons in inspect_disks(now, required, sysroot)}
    if match.get("path") not in rows or rows[match.get("path")]:
        raise InstallError("Selected disk is no longer safe to erase")
    if label_conflicts(match, now):
        raise InstallError("Conflicting NixOS labels appeared on another disk")
    return match


def partition_belongs_to(partition: dict[str, Any], disk: dict[str, Any], sysroot: str = "/sys") -> bool:
    try:
        p = (Path(sysroot) / "dev/block" / str(partition["maj:min"])).resolve(strict=True)
        d = (Path(sysroot) / "dev/block" / str(disk["maj:min"])).resolve(strict=True)
        return p.parent == d
    except (OSError, KeyError, TypeError):
        return False


def partition_nodes(parent: dict[str, Any], sysroot: str = "/sys") -> tuple[str, str]:
    children = parent.get("children") or []
    if len(children) != 2 or any(node.get("type") != "part" for node in children):
        raise InstallError("Expected exactly two direct target partitions and no other children")
    labels = {node.get("partlabel"): node for node in children}
    if len(labels) != 2 or set(labels) != {"NIXOS_EFI", "NIXOS_CRYPT"}:
        raise InstallError("Expected NIXOS_EFI and NIXOS_CRYPT partitions")
    for node in children:
        if _mountpoints(node):
            raise InstallError("New target partition unexpectedly mounted")
        ok, why = _identity(node, sysroot)
        if not ok:
            raise InstallError("Partition identity invalid: " + why)
        if not partition_belongs_to(node, parent, sysroot):
            raise InstallError("Partition does not belong to selected disk")
        if not node.get("path"):
            raise InstallError("Partition path is missing")
    return labels["NIXOS_EFI"]["path"], labels["NIXOS_CRYPT"]["path"]


def snapshot_source(source: str, dest: str) -> None:
    shutil.copytree(source, dest, symlinks=False, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    for base, dirs, files in os.walk(dest):
        os.chmod(base, 0o755)
        os.chown(base, USER_UID, USER_GID)
        for name in dirs:
            path = os.path.join(base, name)
            os.chmod(path, 0o755)
            os.chown(path, USER_UID, USER_GID)
        for name in files:
            path = os.path.join(base, name)
            os.chmod(path, 0o644)
            os.chown(path, USER_UID, USER_GID)


def _git(runner: Runner, dest: str, args: list[str], *, input: str | None = None) -> None:
    command(runner, ["git", "-c", f"safe.directory={dest}", "-c", "core.hooksPath=/dev/null",
        "-c", "commit.gpgSign=false", "-C", dest, *args], input=input)


def install(runner: Runner, chosen: dict[str, Any], required: int, hashed: str,
            *, system: str, host: str, source: str, root: str = ROOT,
            sysroot: str = "/sys") -> None:
    if not valid_host(host):
        raise InstallError("Invalid host name")
    created_mounts: list[str] = []
    opened = False
    destructive = False
    try:
        preflight(runner, system=system, source=source, root=root, sysroot=sysroot)
        verify_recheck(runner, chosen, required, sysroot)
        destructive = True
        command(runner, ["parted", "--script", "--align", "optimal", chosen["path"],
            "mklabel", "gpt", "mkpart", "NIXOS_EFI", "fat32", "1MiB", "1025MiB",
            "set", "1", "esp", "on", "mkpart", "NIXOS_CRYPT", "1025MiB", "100%"])
        command(runner, ["partprobe", chosen["path"]])
        command(runner, ["udevadm", "settle"])
        refreshed = next((disk for disk in collect_disks(runner) if disk.get("path") == chosen.get("path")), None)
        if refreshed is None or disk_fingerprint(refreshed) != disk_fingerprint(chosen):
            raise InstallError("Target disk changed after partitioning")
        efi, crypt = partition_nodes(refreshed, sysroot)
        command(runner, ["cryptsetup", "luksFormat", "--type", "luks2", "--verify-passphrase", crypt])
        command(runner, ["cryptsetup", "open", crypt, MAPPER])
        opened = True
        command(runner, ["mkfs.ext4", "-L", "NIXOS_ROOT", f"/dev/mapper/{MAPPER}"])
        command(runner, ["mkfs.fat", "-F", "32", "-n", "NIXOS_EFI", efi])
        if not Path(root).exists():
            os.mkdir(root, 0o755)
        command(runner, ["mount", f"/dev/mapper/{MAPPER}", root])
        created_mounts.append(root)
        boot = os.path.join(root, "boot")
        os.mkdir(boot, 0o755)
        command(runner, ["mount", efi, boot])
        created_mounts.append(boot)
        state = os.path.join(root, "var/lib/nixos")
        os.makedirs(state, mode=0o755, exist_ok=True)
        hashpath = os.path.join(state, "kettroni-password.hash")
        fd = os.open(hashpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(hashed + "\n")
        hashed = None
        os.chmod(hashpath, 0o600)
        home = os.path.join(root, "home/kettroni")
        os.makedirs(home, mode=0o755, exist_ok=True)
        os.chmod(home, 0o750)
        os.chown(home, USER_UID, USER_GID)
        dest = os.path.join(home, "nixos")
        snapshot_source(source, dest)
        _git(runner, dest, ["init", "--initial-branch=main"])
        staged = ["flake.nix", "flake.lock", "INSTALLATION.md", "home", "hosts", "modules", "installer", "tools"]
        if Path(dest, "DESKTOP-TRIAL.md").is_file():
            staged.append("DESKTOP-TRIAL.md")
        _git(runner, dest, ["add", "--", *staged])
        _git(runner, dest, ["-c", "user.name=NixOS installer", "-c", "user.email=installer@localhost",
                            "commit", "-F", "-"], input=f"Initial {host} configuration with detected hardware.\n")
        gitdir = os.path.join(dest, ".git")
        for base, dirs, files in os.walk(gitdir):
            os.chown(base, USER_UID, USER_GID)
            for name in dirs:
                os.chown(os.path.join(base, name), USER_UID, USER_GID)
            for name in files:
                os.chown(os.path.join(base, name), USER_UID, USER_GID)
        if not Path(hashpath).is_file() or not Path(os.path.join(dest, "flake.nix")).is_file():
            raise InstallError("Installed configuration or password file is missing")
        st = os.stat(hashpath)
        if stat.S_IMODE(st.st_mode) != 0o600 or st.st_uid != 0:
            raise InstallError("Password file ownership or permissions are unsafe")
        command(runner, ["nixos-install", "--root", root, "--system", system, "--no-channel-copy", "--no-root-passwd", "--substituters", ""])
        command(runner, ["sync"])
    except KeyboardInterrupt:
        if destructive:
            print("Installation interrupted after destructive work began; the disk may already be erased.", file=sys.stderr)
        raise
    except Exception:
        if destructive:
            print("Installation failed after destructive work began; the disk may already be erased.", file=sys.stderr)
        raise
    finally:
        cleanup_failed = False
        for target in reversed(created_mounts):
            try:
                command(runner, ["umount", target])
            except Exception:
                cleanup_failed = True
                print(f"Warning: could not unmount {target}", file=sys.stderr)
        if opened and not cleanup_failed:
            try:
                command(runner, ["cryptsetup", "close", MAPPER])
            except Exception:
                cleanup_failed = True
                print("Warning: could not close installer mapper", file=sys.stderr)
        if cleanup_failed:
            raise InstallError("Cleanup failed")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["-h"], ["--help"]):
        print("Usage: install-host [--dry-run]")
        return 0
    if args not in ([], ["--dry-run"]):
        print("Usage: install-host [--dry-run]", file=sys.stderr)
        return 2
    dry = args == ["--dry-run"]
    runner = Runner()
    try:
        required = preflight(runner, system=None)
        host, role = select_host(SOURCE, input)
        chosen, _ = select_disk(runner, required, input)
        if dry:
            print(f"DRY RUN: host {host}" + (f" (new {role})" if role else " (existing)") +
                  f"; would erase {chosen['path']} and install from {SOURCE}. Disk-size requirement is provisional until the online build.")
            return 0
        print("The installer needs internet access and may take time and substantial writable Nix-store space. It replaces the selected host's hardware and storage configuration.")
        if input(f"Type BUILD {host}: ") != f"BUILD {host}":
            raise InstallError("Build confirmation did not match")
        with tempfile.TemporaryDirectory(prefix="nixos-host-install-") as temporary:
            os.chmod(temporary, 0o700)
            prepared = os.path.join(temporary, "source")
            prepare_configuration(runner, SOURCE, prepared, host, role)
            system = build_configuration(runner, prepared, host, os.path.join(temporary, "system"))
            required = preflight(runner, system=system, source=prepared)
            verify_recheck(runner, chosen, required)
            print(f"Selected host: {host}\nBuilt system: {system}")
            confirmations(chosen, input)
            hashed = password_hash(runner)
            install(runner, chosen, required, hashed, system=system, host=host, source=prepared)
        print(f"Installation of host {host} succeeded. Shut down, remove the USB media, and boot from the installed disk.")
        return 0
    except KeyboardInterrupt:
        print("Installation cancelled.", file=sys.stderr)
        return 130
    except InstallError as exc:
        print(f"Installation failed: {exc}", file=sys.stderr)
        return 1
    except Exception:
        print("Installation failed: unexpected local error.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
