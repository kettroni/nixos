import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import installer


class FakeRunner:
    def __init__(self, outputs=None, fail=None):
        self.outputs = outputs or {}
        self.fail = fail
        self.calls = []

    def run(self, argv, *, input=None, capture=False, check=True):
        call = (list(argv), input, capture, check)
        self.calls.append(call)
        if self.fail and self.fail(argv):
            raise RuntimeError("injected fake failure")
        output = self.outputs.get(tuple(argv), "")
        return SimpleNamespace(stdout=output)


def disk(path="/dev/sda", mm="8:0", size=50 * installer.GIB, **extra):
    value = {"path": path, "type": "disk", "size": size, "ro": False,
             "rm": False, "tran": "", "model": "model", "serial": "serial",
             "wwn": "wwn", "maj:min": mm, "children": []}
    value.update(extra)
    return value


def inventory(*items):
    return json.dumps({"blockdevices": list(items)})


class DiskValidationTests(unittest.TestCase):
    def test_sd_nvme_and_virtio_names_are_not_guessed(self):
        for path in ("/dev/sda", "/dev/nvme0n1", "/dev/vda"):
            with self.subTest(path=path), patch.object(installer, "_identity", return_value=(True, "")):
                self.assertEqual(installer.inspect_disks([disk(path)], installer.MIN_DISK)[0][1], [])

    def test_read_only_disk_rejected(self):
        with patch.object(installer, "_identity", return_value=(True, "")):
            self.assertIn("read-only", installer.inspect_disks([disk(ro=True)], 1)[0][1])

    def test_removable_disk_rejected(self):
        with patch.object(installer, "_identity", return_value=(True, "")):
            self.assertIn("removable", installer.inspect_disks([disk(rm=True)], 1)[0][1])

    def test_usb_transport_rejected(self):
        with patch.object(installer, "_identity", return_value=(True, "")):
            self.assertIn("USB transport", installer.inspect_disks([disk(tran="usb")], 1)[0][1])

    def test_undersized_disk_rejected(self):
        with patch.object(installer, "_identity", return_value=(True, "")):
            self.assertIn("too small", installer.inspect_disks([disk(size=1)], 2)[0][1])

    def test_descendant_mount_and_swap_reject(self):
        target = disk(children=[{"type": "part", "mountpoints": ["[SWAP]"], "maj:min": "8:1", "path": "/dev/sda1"}])
        with patch.object(installer, "_identity", return_value=(True, "")):
            self.assertIn("mounted filesystem or active swap", installer.inspect_disks([target], 1)[0][1])

    def test_descendant_read_only_and_missing_sysfs_reject(self):
        child = {"type": "part", "path": "/dev/sda1", "maj:min": "8:1", "ro": True}
        target = disk(children=[child])
        with patch.object(installer, "_identity", side_effect=[(True, ""), (False, "missing sysfs")]):
            reasons = installer.inspect_disks([target], 1)[0][1]
        self.assertIn("read-only descendant", reasons)
        self.assertIn("missing sysfs", reasons)

    def test_identity_runs_on_disk_and_every_descendant(self):
        target = disk(children=[{"type": "part"}, {"type": "part", "children": [{"type": "crypt"}]}])
        with patch.object(installer, "_identity", return_value=(True, "")) as identity:
            installer.inspect_disks([target], 1)
        self.assertEqual(identity.call_count, 4)

    def test_identity_non_block_rejected(self):
        node = {"path": "/dev/fake", "maj:min": "8:0"}
        fake = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_rdev=0)
        with tempfile.TemporaryDirectory() as td:
            resolved = Path(td)
            (resolved / "holders").mkdir()
            real_stat = installer.os.stat
            def stat_side_effect(path, *args, **kwargs):
                if str(path) == "/dev/fake":
                    return fake
                return real_stat(path, *args, **kwargs)
            with patch.object(Path, "resolve", return_value=resolved), patch.object(installer.os, "stat", side_effect=stat_side_effect):
                self.assertEqual(installer._identity(node)[0], False)
                self.assertEqual(installer._identity(node)[1], "not a block device")

    def test_identity_holder_rejected(self):
        node = {"path": "/dev/fake", "maj:min": "8:0"}
        fake = SimpleNamespace(st_mode=stat.S_IFBLK | 0o600, st_rdev=os.makedev(8, 0))
        with tempfile.TemporaryDirectory() as td:
            resolved = Path(td)
            (resolved / "holders").mkdir()
            (resolved / "holders" / "dm-0").touch()
            with patch.object(Path, "resolve", return_value=resolved), patch.object(installer.os, "stat", return_value=fake):
                self.assertIn("holder", installer._identity(node)[1])

    def test_identity_missing_sysfs_rejected(self):
        node = {"path": "/dev/fake", "maj:min": "8:0"}
        with patch.object(Path, "resolve", side_effect=FileNotFoundError):
            self.assertFalse(installer._identity(node)[0])

    def test_collection_requests_tree(self):
        runner = FakeRunner({("lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
            "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL"): inventory(disk())})
        installer.collect_disks(runner)
        self.assertIn("--tree", runner.calls[0][0])

    def test_label_conflicts_on_other_disk(self):
        chosen = disk()
        other = disk("/dev/sdb", "8:16", children=[{"partlabel": "NIXOS_EFI"}])
        self.assertTrue(installer.label_conflicts(chosen, [chosen, other]))

    def test_same_disk_labels_allowed(self):
        chosen = disk(children=[{"partlabel": "NIXOS_EFI"}])
        self.assertEqual(installer.label_conflicts(chosen, [chosen]), [])

    def test_selection_rejects_zero_negative_and_out_of_range(self):
        target = disk()
        raw = inventory(target)
        runner = FakeRunner({("lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
            "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL"): raw})
        for answer in ("0", "-1", "2"):
            with self.subTest(answer=answer), patch.object(installer, "_identity", return_value=(True, "")), self.assertRaises(installer.InstallError):
                installer.select_disk(runner, 1, lambda _prompt, a=answer: a)

    def test_verify_recheck_requires_disk_row_and_empty_reasons(self):
        chosen = disk()
        runner = FakeRunner({("lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
            "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL"): inventory(chosen)})
        with patch.object(installer, "_identity", return_value=(True, "")):
            self.assertEqual(installer.verify_recheck(runner, chosen, 1), chosen)
        not_disk = dict(chosen, type="part")
        runner.outputs[next(iter(runner.outputs))] = inventory(not_disk)
        with patch.object(installer, "_identity", return_value=(True, "")), self.assertRaises(installer.InstallError):
            installer.verify_recheck(runner, not_disk, 1)

    def test_verify_recheck_detects_disk_size_serial_majmin_and_path(self):
        original = disk()
        for change in ({"size": original["size"] + 1}, {"serial": "different"}, {"maj:min": "8:1"}, {"path": "/dev/sdb"}):
            changed = dict(original, **change)
            runner = FakeRunner({("lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
                "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL"): inventory(changed)})
            with self.subTest(change=change), patch.object(installer, "_identity", return_value=(True, "")), self.assertRaises(installer.InstallError):
                installer.verify_recheck(runner, original, 1)

    def test_verify_recheck_detects_descendant_identity_change(self):
        original = disk(children=[{"path": "/dev/sda1", "type": "part", "size": 10, "maj:min": "8:1"}])
        changed = disk(children=[{"path": "/dev/sda1", "type": "part", "size": 11, "maj:min": "8:1"}])
        runner = FakeRunner({("lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
            "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL"): inventory(changed)})
        with patch.object(installer, "_identity", return_value=(True, "")), self.assertRaises(installer.InstallError):
            installer.verify_recheck(runner, original, 1)

    def test_verify_recheck_detects_new_mount(self):
        original = disk(children=[{"path": "/dev/sda1", "type": "part", "size": 10, "maj:min": "8:1"}])
        changed = disk(children=[{"path": "/dev/sda1", "type": "part", "size": 10, "maj:min": "8:1", "mountpoints": ["/busy"]}])
        runner = FakeRunner({("lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
            "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL"): inventory(changed)})
        with patch.object(installer, "_identity", return_value=(True, "")), self.assertRaises(installer.InstallError):
            installer.verify_recheck(runner, original, 1)


class PartitionTests(unittest.TestCase):
    def parent(self, name="sda"):
        prefix = "/dev/" + name
        p1 = prefix + ("p1" if name.startswith("nvme") else "1")
        p2 = prefix + ("p2" if name.startswith("nvme") else "2")
        return {"path": prefix, "maj:min": "8:0", "children": [
            {"path": p1, "type": "part", "partlabel": "NIXOS_EFI", "maj:min": "8:1"},
            {"path": p2, "type": "part", "partlabel": "NIXOS_CRYPT", "maj:min": "8:2"}]}

    def test_labeled_sd_partition_lookup(self):
        parent = self.parent("sda")
        with patch.object(installer, "_identity", return_value=(True, "")), patch.object(installer, "partition_belongs_to", return_value=True):
            self.assertEqual(installer.partition_nodes(parent), ("/dev/sda1", "/dev/sda2"))

    def test_labeled_nvme_partition_lookup(self):
        parent = self.parent("nvme0n1")
        with patch.object(installer, "_identity", return_value=(True, "")), patch.object(installer, "partition_belongs_to", return_value=True):
            self.assertEqual(installer.partition_nodes(parent), ("/dev/nvme0n1p1", "/dev/nvme0n1p2"))

    def test_partition_belongs_to_resolved_sysfs_parent(self):
        parent = self.parent()
        def resolve(path, strict=False):
            return Path("/sys/devices/pci/block/sda/sda1" if str(path).endswith("8:1") else "/sys/devices/pci/block/sda")
        with patch.object(Path, "resolve", autospec=True, side_effect=resolve):
            self.assertTrue(installer.partition_belongs_to(parent["children"][0], parent))

    def test_partition_belongs_to_rejects_other_resolved_parent(self):
        parent = self.parent()
        def resolve(path, strict=False):
            return Path("/sys/devices/pci/block/sdb/sdb1" if str(path).endswith("8:1") else "/sys/devices/pci/block/sda")
        with patch.object(Path, "resolve", autospec=True, side_effect=resolve):
            self.assertFalse(installer.partition_belongs_to(parent["children"][0], parent))

    def test_wrong_sysfs_parent_rejected(self):
        parent = self.parent()
        with patch.object(installer, "_identity", return_value=(True, "")), patch.object(installer, "partition_belongs_to", return_value=False), self.assertRaises(installer.InstallError):
            installer.partition_nodes(parent)

    def test_mounted_partition_rejected(self):
        parent = self.parent()
        parent["children"][0]["mountpoints"] = ["/mounted"]
        with patch.object(installer, "_identity", return_value=(True, "")), patch.object(installer, "partition_belongs_to", return_value=True), self.assertRaises(installer.InstallError):
            installer.partition_nodes(parent)

    def test_extra_or_nonpartition_child_rejected(self):
        parent = self.parent()
        parent["children"].append({"type": "dm", "path": "/dev/dm-0"})
        with self.assertRaises(installer.InstallError):
            installer.partition_nodes(parent)

    def test_missing_partition_label_rejected(self):
        parent = self.parent()
        parent["children"][1]["partlabel"] = "WRONG"
        with self.assertRaises(installer.InstallError):
            installer.partition_nodes(parent)


class PreflightTests(unittest.TestCase):
    def setup_preflight(self, closure="/nix/store/system\n", info=None):
        if info is None:
            info = json.dumps({"/nix/store/system": {"closureSize": 100}})
        runner = FakeRunner({("nix-store", "--query", "--requisites", "/nix/store/system"): closure,
            ("nix", "path-info", "--offline", "--json", "--closure-size", "/nix/store/system"): info})
        marker_stat = SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_uid=0)
        patches = [patch.object(installer.os, "geteuid", return_value=0), patch.object(installer.os, "stat", return_value=marker_stat),
            patch.object(Path, "is_dir", return_value=True), patch.object(Path, "is_file", return_value=True),
            patch.object(Path, "exists", autospec=True, side_effect=lambda path: str(path).startswith("/nix/store/")), patch.object(Path, "is_symlink", return_value=False)]
        return runner, patches

    def test_preflight_valid_dict_closure_size(self):
        runner, patches = self.setup_preflight()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
            self.assertEqual(installer.preflight(runner, system="/nix/store/system", source="/src", root="/mnt", marker="/marker", sysroot="/sys", stdin_tty=True, stdout_tty=True), installer.MIN_DISK)

    def test_preflight_valid_list_closure_size(self):
        runner, patches = self.setup_preflight(info='[{"closureSize": 50000000000}]')
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
            self.assertEqual(installer.preflight(runner, system="/nix/store/system", source="/src", marker="/marker", sysroot="/sys", stdin_tty=True, stdout_tty=True), 50000000000 + 11 * installer.GIB)

    def test_preflight_missing_marker_rejected(self):
        runner, patches = self.setup_preflight()
        with patches[0], patch.object(installer.os, "stat", side_effect=FileNotFoundError), patches[2], patches[3], patches[4], patches[5], self.assertRaises(installer.InstallError):
            installer.preflight(runner, system="/nix/store/system", source="/src", marker="/missing", stdin_tty=True, stdout_tty=True)

    def test_preflight_non_uefi_rejected(self):
        runner, patches = self.setup_preflight()
        with patches[0], patches[1], patch.object(Path, "is_dir", return_value=False), patches[3], patches[4], patches[5], self.assertRaises(installer.InstallError):
            installer.preflight(runner, system="/nix/store/system", source="/src", marker="/marker", stdin_tty=True, stdout_tty=True)

    def test_preflight_dangling_mnt_symlink_rejected(self):
        runner, patches = self.setup_preflight()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(Path, "is_symlink", autospec=True, side_effect=lambda p: str(p) == "/mnt"), patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=stat.S_IFLNK, st_uid=0)), self.assertRaises(installer.InstallError):
            installer.preflight(runner, system="/nix/store/system", source="/src", root="/mnt", marker="/marker", stdin_tty=True, stdout_tty=True)

    def test_preflight_busy_mapper_rejected(self):
        runner, patches = self.setup_preflight()
        with patches[0], patches[1], patches[2], patches[3], patch.object(Path, "exists", autospec=True, side_effect=lambda p: str(p) == "/dev/mapper/cryptroot"), patches[5], self.assertRaises(installer.InstallError):
            installer.preflight(runner, system="/nix/store/system", source="/src", marker="/marker", stdin_tty=True, stdout_tty=True)

    def test_preflight_empty_closure_rejected(self):
        runner, patches = self.setup_preflight(closure="")
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], self.assertRaises(installer.InstallError):
            installer.preflight(runner, system="/nix/store/system", source="/src", marker="/marker", stdin_tty=True, stdout_tty=True)

    def test_preflight_invalid_closure_path_rejected(self):
        runner, patches = self.setup_preflight(closure="/tmp/not-store\n")
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], self.assertRaises(installer.InstallError):
            installer.preflight(runner, system="/nix/store/system", source="/src", marker="/marker", stdin_tty=True, stdout_tty=True)


class MainAndCredentialTests(unittest.TestCase):
    def test_password_exact_confirmation_and_hash_not_argv(self):
        runner = FakeRunner({("mkpasswd", "--method=yescrypt", "--stdin"): "$y$hash\n"})
        answer = iter(["long-password-123", "long-password-123"])
        self.assertEqual(installer.password_hash(runner, lambda _: next(answer)), "$y$hash")
        self.assertNotIn("long-password-123", runner.calls[0][0])
        self.assertEqual(runner.calls[0][1], "long-password-123\n")

    def test_password_short_and_mismatch_rejected(self):
        for values in (("short", "short"), ("long-password-123", "different-password")):
            answer = iter(values)
            with self.subTest(values=values), self.assertRaises(installer.InstallError):
                installer.password_hash(FakeRunner(), lambda _: next(answer))

    def test_dry_run_calls_no_confirmation_password_or_install(self):
        chosen = disk()
        with patch.object(installer, "preflight", return_value=installer.MIN_DISK) as preflight, patch.object(installer, "select_host", return_value=("desktop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "prepare_configuration") as prepare, patch.object(installer, "build_configuration") as build, patch.object(installer, "confirmations") as confirm, patch.object(installer, "password_hash") as gethash, patch.object(installer, "install") as install, patch.object(installer, "Runner", return_value=FakeRunner()):
            self.assertEqual(installer.main(["--dry-run"]), 0)
        self.assertEqual(preflight.call_args.kwargs, {"system": None})
        prepare.assert_not_called(); build.assert_not_called(); confirm.assert_not_called(); gethash.assert_not_called(); install.assert_not_called()

    def test_build_confirmation_abort_skips_build_password_and_install(self):
        chosen = disk()
        answers = iter(["1", "1", "no"])
        with patch.object(installer, "preflight", return_value=1), patch.object(installer, "select_host", return_value=("desktop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "prepare_configuration") as prepare, patch.object(installer, "build_configuration") as build, patch.object(installer, "password_hash") as gethash, patch.object(installer, "install") as install, patch.object(installer, "Runner", return_value=FakeRunner()), patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            self.assertEqual(installer.main([]), 1)
        prepare.assert_not_called(); build.assert_not_called(); gethash.assert_not_called(); install.assert_not_called()

    def test_install_failure_never_prints_success(self):
        chosen = disk()
        answers = iter(["BUILD desktop", "ERASE /dev/sda", "I HAVE BACKED UP WHAT I NEED"])
        with patch.object(installer, "preflight", side_effect=[1, 1]), patch.object(installer, "select_host", return_value=("desktop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "verify_recheck"), patch.object(installer, "prepare_configuration"), patch.object(installer, "build_configuration", return_value="/nix/store/system"), patch.object(installer, "confirmations"), patch.object(installer, "password_hash", return_value="$y$hash"), patch.object(installer, "install", side_effect=installer.InstallError("failed")), patch.object(installer, "Runner", return_value=FakeRunner()), patch("builtins.input", side_effect=lambda _prompt: next(answers)), patch("builtins.print") as output:
            self.assertEqual(installer.main([]), 1)
        self.assertFalse(any("Installation of host desktop succeeded" in str(call) for call in output.call_args_list))

    def test_main_passes_selected_host_and_built_system(self):
        chosen = disk()
        answers = iter(["BUILD laptop", "ERASE /dev/sda", "I HAVE BACKED UP WHAT I NEED"])
        with patch.object(installer, "preflight", side_effect=[installer.MIN_DISK, installer.MIN_DISK]), patch.object(installer, "select_host", return_value=("laptop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "verify_recheck"), patch.object(installer, "prepare_configuration") as prepare, patch.object(installer, "build_configuration", return_value="/nix/store/built-system") as build, patch.object(installer, "password_hash", return_value="$y$hash"), patch.object(installer, "install") as install, patch.object(installer, "Runner", return_value=FakeRunner()), patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            self.assertEqual(installer.main([]), 0)
        self.assertEqual(prepare.call_args.args[1:4], (installer.SOURCE, prepare.call_args.args[2], "laptop"))
        self.assertEqual(build.call_args.args[2], "laptop")
        self.assertEqual(install.call_args.kwargs["host"], "laptop")
        self.assertEqual(install.call_args.kwargs["system"], "/nix/store/built-system")

    def test_build_failure_stops_before_confirmation_password_or_install(self):
        chosen = disk(); runner = FakeRunner(); answers = iter(["BUILD laptop"])
        with patch.object(installer, "preflight", return_value=installer.MIN_DISK), patch.object(installer, "select_host", return_value=("laptop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "prepare_configuration") as prepare, patch.object(installer, "build_configuration", side_effect=installer.InstallError("build failed")) as build, patch.object(installer, "confirmations") as confirm, patch.object(installer, "password_hash") as gethash, patch.object(installer, "install") as install, patch.object(installer, "Runner", return_value=runner), patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            self.assertEqual(installer.main([]), 1)
        prepare.assert_called_once(); build.assert_called_once()
        confirm.assert_not_called(); gethash.assert_not_called(); install.assert_not_called()
        self.assertFalse(any(call[0][0] in {"parted", "cryptsetup", "mkfs.ext4", "mkfs.fat"} for call in runner.calls))

    def test_postbuild_size_failure_stops_before_confirmation_password_or_install(self):
        chosen = disk(); runner = FakeRunner(); answers = iter(["BUILD laptop"])
        with patch.object(installer, "preflight", side_effect=[installer.MIN_DISK, installer.InstallError("closure size")]), patch.object(installer, "select_host", return_value=("laptop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "prepare_configuration"), patch.object(installer, "build_configuration", return_value="/nix/store/built-system"), patch.object(installer, "verify_recheck") as recheck, patch.object(installer, "confirmations") as confirm, patch.object(installer, "password_hash") as gethash, patch.object(installer, "install") as install, patch.object(installer, "Runner", return_value=runner), patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            self.assertEqual(installer.main([]), 1)
        recheck.assert_not_called(); confirm.assert_not_called(); gethash.assert_not_called(); install.assert_not_called()
        self.assertFalse(any(call[0][0] in {"parted", "cryptsetup", "mkfs.ext4", "mkfs.fat"} for call in runner.calls))

    def test_postbuild_recheck_failure_stops_before_confirmation_password_or_install(self):
        chosen = disk(); runner = FakeRunner(); answers = iter(["BUILD laptop"])
        with patch.object(installer, "preflight", side_effect=[installer.MIN_DISK, installer.MIN_DISK]), patch.object(installer, "select_host", return_value=("laptop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "prepare_configuration"), patch.object(installer, "build_configuration", return_value="/nix/store/built-system"), patch.object(installer, "verify_recheck", side_effect=installer.InstallError("disk changed")), patch.object(installer, "confirmations") as confirm, patch.object(installer, "password_hash") as gethash, patch.object(installer, "install") as install, patch.object(installer, "Runner", return_value=runner), patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            self.assertEqual(installer.main([]), 1)
        confirm.assert_not_called(); gethash.assert_not_called(); install.assert_not_called()
        self.assertFalse(any(call[0][0] in {"parted", "cryptsetup", "mkfs.ext4", "mkfs.fat"} for call in runner.calls))

    def test_bad_erase_confirmation_after_build_skips_password_and_install(self):
        chosen = disk(); runner = FakeRunner(); answers = iter(["BUILD laptop", "not the erase confirmation"])
        with patch.object(installer, "preflight", side_effect=[installer.MIN_DISK, installer.MIN_DISK]), patch.object(installer, "select_host", return_value=("laptop", None)), patch.object(installer, "select_disk", return_value=(chosen, [chosen])), patch.object(installer, "verify_recheck"), patch.object(installer, "prepare_configuration"), patch.object(installer, "build_configuration", return_value="/nix/store/built-system"), patch.object(installer, "password_hash") as gethash, patch.object(installer, "install") as install, patch.object(installer, "Runner", return_value=runner), patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            self.assertEqual(installer.main([]), 1)
        gethash.assert_not_called(); install.assert_not_called()
        self.assertFalse(any(call[0][0] in {"parted", "cryptsetup", "mkfs.ext4", "mkfs.fat"} for call in runner.calls))

    def test_successful_main_event_order(self):
        chosen = disk(); events = []; answers = iter(["BUILD laptop", "ERASE /dev/sda", "I HAVE BACKED UP WHAT I NEED"])
        def preflight(_runner, *, system=None, source=installer.SOURCE):
            events.append(("preflight", system, source)); return installer.MIN_DISK
        def prepare(_runner, source, dest, host, role):
            events.append(("prepare", host, role)); return dest
        def build(_runner, source, host, outlink):
            events.append(("build", host)); return "/nix/store/built-system"
        def check(_runner, selected, required): events.append(("recheck", selected["path"]))
        def confirm(selected, _input): events.append(("confirm", selected["path"]))
        def passwd(_runner): events.append(("password",)); return "$y$hash"
        def install_call(_runner, selected, required, hashed, **kwargs): events.append(("install", kwargs["host"], kwargs["system"]))
        with patch.object(installer, "preflight", side_effect=preflight), patch.object(installer, "select_host", side_effect=lambda *_: (events.append(("host", "laptop")) or ("laptop", None))), patch.object(installer, "select_disk", side_effect=lambda *_: (events.append(("disk", "/dev/sda")) or (chosen, [chosen]))), patch.object(installer, "prepare_configuration", side_effect=prepare), patch.object(installer, "build_configuration", side_effect=build), patch.object(installer, "verify_recheck", side_effect=check), patch.object(installer, "confirmations", side_effect=confirm), patch.object(installer, "password_hash", side_effect=passwd), patch.object(installer, "install", side_effect=install_call), patch.object(installer, "Runner", return_value=FakeRunner()), patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            self.assertEqual(installer.main([]), 0)
        self.assertEqual([event[0] for event in events], ["preflight", "host", "disk", "prepare", "build", "preflight", "recheck", "confirm", "password", "install"])
        self.assertEqual(events[-1], ("install", "laptop", "/nix/store/built-system"))


class HostSelectionAndBuildTests(unittest.TestCase):
    def source(self, root):
        (root / "hosts/laptop").mkdir(parents=True)
        (root / "hosts/laptop/configuration.nix").write_text("laptop config")
        (root / "hosts/laptop/hardware-configuration.nix").write_text("old hw")
        (root / "modules").mkdir()
        (root / "modules/laptop.nix").write_text("laptop module")
        (root / "modules/workstation.nix").write_text("workstation module")
        (root / "modules/installer-storage.nix").write_text("storage")
        (root / "installer").mkdir()
        (root / "installer/iso.nix").write_text("{ ... }: { }\n")
        (root / "flake.nix").write_text("flake")
        (root / "flake.lock").write_text("lock")

    def test_existing_host_listing_and_selection(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); self.source(root)
            self.assertEqual(installer.available_hosts(str(root)), ["laptop"])
            self.assertEqual(installer.select_host(str(root), lambda _: "1"), ("laptop", None))
            prepared = Path(td) / "prepared"
            installer.prepare_configuration(FakeRunner({("nixos-generate-config", "--no-filesystems", "--show-hardware-config"): "new detected hardware"}), str(root), str(prepared), "laptop", None)
            self.assertEqual((root / "hosts/laptop/hardware-configuration.nix").read_text(), "old hw")
            self.assertIn("detected-hardware.nix", (prepared / "hosts/laptop/hardware-configuration.nix").read_text())

    def test_new_host_role_config_and_hardware_override(self):
        for role, module in (("laptop", "laptop"), ("desktop", "workstation")):
            with self.subTest(role=role), tempfile.TemporaryDirectory() as td:
                root = Path(td) / "source"; root.mkdir(); self.source(root)
                original_lock = (root / "flake.lock").read_text()
                dest = str(Path(td) / "prepared")
                runner = FakeRunner({("nixos-generate-config", "--no-filesystems", "--show-hardware-config"): "{ generated = true; }"})
                installer.prepare_configuration(runner, str(root), dest, "new-host", role)
                hostdir = Path(dest) / "hosts/new-host"
                self.assertIn(f"../../modules/{module}.nix ./hardware-configuration.nix", (hostdir / "configuration.nix").read_text())
                self.assertEqual((hostdir / "detected-hardware.nix").read_text(), "{ generated = true; }")
                self.assertTrue((Path(dest) / "installer/iso.nix").is_file())
                self.assertTrue((Path(dest) / "modules" / f"{module}.nix").is_file())
                self.assertTrue((Path(dest) / "modules/installer-storage.nix").is_file())
                self.assertEqual((hostdir / "hardware-configuration.nix").read_text(), "{ ... }: { imports = [ ./detected-hardware.nix ../../modules/installer-storage.nix ]; }\n")
                self.assertEqual((root / "flake.lock").read_text(), original_lock)
                self.assertEqual(runner.calls[0][0], ["nixos-generate-config", "--no-filesystems", "--show-hardware-config"])

    def test_invalid_new_names_and_existing_collision(self):
        bad = ("../x", "/tmp/x", "Upper", "x;id", "a-", "a" * 64, "a_b")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); self.source(root)
            for name in bad:
                with self.subTest(name=name), self.assertRaises(installer.InstallError):
                    installer.select_host(str(root), lambda prompt, n=name: "2" if prompt.startswith("Select") else n)
            (root / "hosts/existing-unconfigured").mkdir()
            answers = iter(["2", "existing-unconfigured"])
            with self.assertRaises(installer.InstallError):
                installer.select_host(str(root), lambda _: next(answers))

    def test_source_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "source"; root.mkdir(); self.source(root)
            (root / "hosts/laptop/unsafe").symlink_to("configuration.nix")
            with self.assertRaises(installer.InstallError):
                installer.prepare_configuration(FakeRunner(), str(root), str(Path(td) / "prepared"), "laptop", None)

    def test_source_nonregular_fifo_rejected_without_opening_it(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "source"; root.mkdir(); self.source(root)
            os.mkfifo(root / "hosts/laptop/pipe")
            with self.assertRaises(installer.InstallError):
                installer.prepare_configuration(FakeRunner(), str(root), str(Path(td) / "prepared"), "laptop", None)

    def test_available_hosts_skips_unsafe_and_incomplete_entries(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); self.source(root)
            hosts = root / "hosts"
            (hosts / "alias").symlink_to("laptop", target_is_directory=True)
            (hosts / "broken").mkdir()
            (hosts / "broken/configuration.nix").write_text("config")
            (hosts / "broken/hardware-configuration.nix").symlink_to("../laptop/hardware-configuration.nix")
            (hosts / "INVALID").mkdir()
            self.assertEqual(installer.available_hosts(str(root)), ["laptop"])

    def test_select_host_rejects_bad_number_and_role(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); self.source(root)
            for choice in ("0", "3"):
                with self.subTest(choice=choice), self.assertRaises(installer.InstallError):
                    installer.select_host(str(root), lambda _prompt, answer=choice: answer)
            answers = iter(["2", "new-host", "Laptop"])
            with self.assertRaises(installer.InstallError):
                installer.select_host(str(root), lambda _prompt: next(answers))

    def test_build_uses_safe_online_command_and_requires_output(self):
        with tempfile.TemporaryDirectory() as td:
            runner = FakeRunner()
            with self.assertRaises(installer.InstallError):
                installer.build_configuration(runner, td, "laptop", str(Path(td) / "system"))
            argv = runner.calls[0][0]
            self.assertEqual(argv, ["nix", "build", "--log-format", "raw", "--no-write-lock-file", "--no-update-lock-file",
                "--out-link", str(Path(td) / "system"), "--max-jobs", "1", "--cores", "2",
                f"path:{Path(td).resolve()}#nixosConfigurations.laptop.config.system.build.toplevel"])
            self.assertEqual(runner.calls[0][1], "")
            self.assertFalse(any("accept-flake-config" in arg for arg in argv))


class InstallTransactionTests(unittest.TestCase):
    def fixture(self, root, source):
        root.mkdir()
        (source / "hosts/desktop").mkdir(parents=True)
        (source / "home").mkdir()
        (source / "tools").mkdir()
        (source / "modules").mkdir()
        (source / "installer").mkdir()
        for name in ("flake.nix", "flake.lock", "INSTALLATION.md", "DESKTOP-TRIAL.md"):
            (source / name).write_text(name)
        (source / "modules/installer-storage.nix").write_text("storage module")
        (source / "installer/iso.nix").write_text("iso module")
        (source / "hosts/desktop/configuration.nix").write_text("existing config")
        (source / "hosts/desktop/hardware-configuration.nix").write_text("old hardware")
        return disk(children=[
            {"path": "/dev/sda1", "type": "part", "partlabel": "NIXOS_EFI", "maj:min": "8:1"},
            {"path": "/dev/sda2", "type": "part", "partlabel": "NIXOS_CRYPT", "maj:min": "8:2"}])

    def run_install(self, failure=None):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root, source = base / "target", base / "config"
        chosen = self.fixture(root, source)
        lsblk = ("lsblk", "--json", "--tree", "--bytes", "--paths", "--output",
            "PATH,TYPE,SIZE,RO,RM,TRAN,MODEL,SERIAL,WWN,MAJ:MIN,MOUNTPOINTS,FSTYPE,LABEL,PARTLABEL")
        refreshed = dict(chosen)
        outputs = {lsblk: inventory(refreshed)}
        def fail(argv):
            if argv[0] == "git" and "add" in argv:
                dest = argv[argv.index("-C") + 1]
                separator = argv.index("--", argv.index("add"))
                staged = argv[separator + 1:]
                self.assertEqual(staged, ["flake.nix", "flake.lock", "INSTALLATION.md", "home", "hosts", "modules", "installer", "tools", "DESKTOP-TRIAL.md"])
                self.assertTrue(all((Path(dest) / name).exists() for name in staged))
                self.assertNotIn("nix", staged)
            if failure == "parted": return argv[0] == "parted"
            if failure == "open": return argv[:2] == ["cryptsetup", "open"]
            if failure == "mount2": return argv[0] == "mount" and argv[-1].endswith("/boot")
            if failure == "nixos-install": return argv[0] == "nixos-install"
            if failure == "umount": return argv[0] == "umount"
            if failure == "interrupt": return argv[0] == "nixos-install"
            return False
        def runner_fail(argv):
            if failure == "interrupt" and argv[0] == "nixos-install": raise KeyboardInterrupt
            return fail(argv)
        runner = FakeRunner(outputs, runner_fail)
        ownership = patch.object(installer.os, "chown")
        self.last_chown = ownership.start()
        self.addCleanup(ownership.stop)
        real_stat = installer.os.stat
        def fake_stat(path, *args, **kwargs):
            if str(path).endswith("kettroni-password.hash"):
                return SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=0)
            return real_stat(path, *args, **kwargs)
        stpatch = patch.object(installer.os, "stat", side_effect=fake_stat)
        stpatch.start(); self.addCleanup(stpatch.stop)
        pre = patch.object(installer, "preflight", return_value=installer.MIN_DISK)
        recheck = patch.object(installer, "verify_recheck", return_value=chosen)
        ident = patch.object(installer, "_identity", return_value=(True, ""))
        belongs = patch.object(installer, "partition_belongs_to", return_value=True)
        for p in (pre, recheck, ident, belongs): p.start(); self.addCleanup(p.stop)
        return runner, chosen, root, source

    def test_successful_mocked_transaction_uses_only_selected_nodes_and_offline_install(self):
        runner, chosen, root, source = self.run_install()
        installer.install(runner, chosen, installer.MIN_DISK, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        calls = [c[0] for c in runner.calls]
        self.assertIn(["mkfs.ext4", "-L", "NIXOS_ROOT", "/dev/mapper/cryptroot"], calls)
        self.assertIn(["mkfs.fat", "-F", "32", "-n", "NIXOS_EFI", "/dev/sda1"], calls)
        self.assertIn(["cryptsetup", "luksFormat", "--type", "luks2", "--verify-passphrase", "/dev/sda2"], calls)
        install_argv = ["nixos-install", "--root", str(root), "--system", "/nix/store/system", "--no-channel-copy", "--no-root-passwd", "--substituters", ""]
        self.assertIn(install_argv, calls)
        self.assertEqual(install_argv[-1], "")
        self.assertFalse(any(argv[0] == "nix" and "copy" in argv for argv in calls))
        forbidden = {"--no-check-sigs", "require-sigs=false", "trusted-public-keys", "secret-key-files", "signing-key"}
        self.assertFalse(any(any(any(option in arg for option in forbidden) for arg in argv) for argv in calls))
        self.assertEqual([c for c in calls if c[0] == "umount"], [["umount", str(root / "boot")], ["umount", str(root)]])
        self.assertIn(["cryptsetup", "close", "cryptroot"], calls)
        hashpath = root / "var/lib/nixos/kettroni-password.hash"
        self.assertEqual(stat.S_IMODE(hashpath.stat().st_mode), 0o600)
        self.assertEqual((root / "home/kettroni/nixos/hosts/desktop/hardware-configuration.nix").read_text(), "old hardware")
        self.assertFalse(any(argv[0] == "nixos-generate-config" for argv in calls))
        self.assertEqual(stat.S_IMODE((root / "home/kettroni").stat().st_mode), 0o750)
        self.last_chown.assert_any_call(str(root / "home/kettroni"), installer.USER_UID, installer.USER_GID)
        self.assertEqual(stat.S_IMODE((root / "home/kettroni/nixos/flake.nix").stat().st_mode), 0o644)
        self.assertTrue((root / "home/kettroni/nixos/flake.nix").exists())
        self.assertFalse((root / "home/kettroni/nixos/.git").exists())
        gitcalls = [call for call in runner.calls if call[0][0] == "git"]
        self.assertEqual(len(gitcalls), 3)
        self.assertIn("--initial-branch=main", gitcalls[0][0])
        self.assertIn("modules", gitcalls[1][0])
        self.assertIn("Initial desktop configuration with detected hardware", gitcalls[2][1])
        self.assertNotIn("$y$hash", gitcalls[2][1])

    def test_recheck_failure_occurs_before_parted(self):
        runner, chosen, root, source = self.run_install()
        with patch.object(installer, "verify_recheck", side_effect=installer.InstallError("changed")), self.assertRaises(installer.InstallError):
            installer.install(runner, chosen, 1, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        self.assertFalse(any(call[0][0] == "parted" for call in runner.calls))

    def test_parted_failure_does_not_close_foreign_mapper_or_unmount(self):
        runner, chosen, root, source = self.run_install("parted")
        with self.assertRaises(RuntimeError): installer.install(runner, chosen, 1, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        calls = [c[0] for c in runner.calls]
        self.assertFalse(any(c[:2] == ["cryptsetup", "close"] for c in calls))
        self.assertFalse(any(c[0] == "umount" for c in calls))

    def test_open_failure_does_not_close_foreign_mapper(self):
        runner, chosen, root, source = self.run_install("open")
        with self.assertRaises(RuntimeError): installer.install(runner, chosen, 1, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        self.assertFalse(any(c[0][:2] == ["cryptsetup", "close"] for c in runner.calls))

    def test_second_mount_failure_unmounts_only_first_mount_then_closes_owned_mapper(self):
        runner, chosen, root, source = self.run_install("mount2")
        with self.assertRaises(RuntimeError): installer.install(runner, chosen, 1, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        calls = [c[0] for c in runner.calls]
        self.assertEqual([c for c in calls if c[0] == "umount"], [["umount", str(root)]])
        self.assertIn(["cryptsetup", "close", "cryptroot"], calls)

    def test_nixos_install_failure_cleans_mounts_and_mapper(self):
        runner, chosen, root, source = self.run_install("nixos-install")
        with self.assertRaises(RuntimeError): installer.install(runner, chosen, 1, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        calls = [c[0] for c in runner.calls]
        self.assertEqual([c for c in calls if c[0] == "umount"], [["umount", str(root / "boot")], ["umount", str(root)]])
        self.assertIn(["cryptsetup", "close", "cryptroot"], calls)

    def test_keyboard_interrupt_cleans_owned_resources(self):
        runner, chosen, root, source = self.run_install("interrupt")
        with self.assertRaises(KeyboardInterrupt): installer.install(runner, chosen, 1, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        calls = [c[0] for c in runner.calls]
        self.assertEqual([c for c in calls if c[0] == "umount"], [["umount", str(root / "boot")], ["umount", str(root)]])
        self.assertIn(["cryptsetup", "close", "cryptroot"], calls)

    def test_umount_failure_prevents_mapper_close(self):
        runner, chosen, root, source = self.run_install("umount")
        with self.assertRaises(installer.InstallError): installer.install(runner, chosen, 1, "$y$hash", system="/nix/store/system", host="desktop", source=str(source), root=str(root))
        calls = [c[0] for c in runner.calls]
        self.assertFalse(any(c[:2] == ["cryptsetup", "close"] for c in calls))


if __name__ == "__main__":
    unittest.main()
