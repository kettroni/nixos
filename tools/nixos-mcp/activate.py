#!/usr/bin/env python3
"""Root-only activation helper for a previously validated NixOS system."""
import fcntl
import os
import re
import stat
import subprocess
import sys

STORE_RE = re.compile(r"/nix/store/[0123456789abcdfghijklmnpqrsvwxyz]{32}-nixos-system-[^/]+\Z")
NIX_ENV = "/run/current-system/sw/bin/nix-env"
LOCK = "/run/lock/nixos-config-mcp-switch.lock"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if os.geteuid() != 0:
        print("activation helper must run as root", file=sys.stderr)
        return 1
    if len(argv) != 1 or not STORE_RE.fullmatch(argv[0]):
        print("expected exactly one valid NixOS system store path", file=sys.stderr)
        return 2

    store = argv[0]
    try:
        if os.path.realpath(store) != store or not os.path.isdir(store):
            raise ValueError("store path must be a real directory")
        switch = store + "/bin/switch-to-configuration"
        if not os.path.isfile(switch) or not os.access(switch, os.X_OK):
            raise ValueError("switch-to-configuration is not executable")
        if not os.path.isfile(NIX_ENV) or not os.access(NIX_ENV, os.X_OK):
            raise ValueError("required system command unavailable: " + NIX_ENV)
        fd = os.open(
            LOCK,
            os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0:
            raise ValueError("activation lock must be a root-owned regular file")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, ValueError) as exc:
        if "fd" in locals():
            os.close(fd)
        print(str(exc), file=sys.stderr)
        return 1

    env = {"PATH": "/run/current-system/sw/bin", "HOME": "/root", "LANG": "C.UTF-8"}
    profile_changed = False
    try:
        proc = subprocess.run(
            [NIX_ENV, "--profile", "/nix/var/nix/profiles/system", "--set", store],
            env=env,
            check=False,
        )
        if proc.returncode:
            print("system profile update failed; activation was not attempted", file=sys.stderr)
            return proc.returncode
        profile_changed = True
        proc = subprocess.run([switch, "switch"], env=env, check=False)
        if proc.returncode:
            print("system profile changed, but activation failed; no rollback was attempted", file=sys.stderr)
            return proc.returncode
        return 0
    except OSError as exc:
        prefix = "system profile changed; " if profile_changed else ""
        print(prefix + "activation failed: " + str(exc), file=sys.stderr)
        return 1
    finally:
        os.close(fd)


if __name__ == "__main__":
    raise SystemExit(main())
