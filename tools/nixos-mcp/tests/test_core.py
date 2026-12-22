import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core


class RepoFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        (self.root / "flake.nix").write_text("hello\n")
        (self.root / "flake.lock").write_text(json.dumps({
            "root": "main", "nodes": {"main": {"inputs": {"nixpkgs": {}}}}
        }))
        (self.root / "hosts").mkdir()
        (self.root / "hosts" / "laptop.nix").write_text("alpha\nbeta\n")
        self.git("init")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.git("add", ".")
        self.git("commit", "-m", "initial")
        self.c = core.Controller(self.root, "laptop", runner=self.runner)

    def tearDown(self):
        self.c.close()
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True, text=True, check=True,
        )

    def runner(self, args, **kwargs):
        if args[0] == "git":
            return subprocess.run(args, **kwargs)
        raise AssertionError(f"unexpected non-git command: {args!r}")

    def wait(self, job_id, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = self.c.job_status(job_id)
            if result["status"] != "running":
                return result
            time.sleep(0.01)
        self.fail("worker timeout")


class RepositoryTests(RepoFixture):
    def test_root_host_paths_and_ignored(self):
        with self.assertRaises(core.ControllerError):
            core.Controller(self.root / "hosts", "laptop", runner=self.runner)
        for host in ("server", "personal-laptop", "personal-desktop", "work-laptop", "acme-laptop"):
            with self.subTest(host=host):
                controller = core.Controller(self.root, host, runner=self.runner)
                controller.close()
        for host in ("x;id", "../laptop", "Uppercase", "bad-", "", "a" * 64, None, 123):
            with self.subTest(host=host), self.assertRaises(core.ControllerError):
                core.Controller(self.root, host, runner=self.runner)
        for path in ("../x", "/etc/passwd", "hosts//laptop.nix", "./hosts/laptop.nix", ".git/config"):
            with self.subTest(path=path), self.assertRaises(core.ControllerError):
                self.c.config_read(path)
        (self.root / ".gitignore").write_text("ignored\n")
        (self.root / "ignored").write_text("secret")
        with self.assertRaises(core.ControllerError):
            self.c.config_read("ignored")
        (self.root / "hosts" / "link").symlink_to("laptop.nix")
        with self.assertRaises(core.ControllerError):
            self.c.config_read("hosts/link")
        (self.root / "hosts" / "ancestor").symlink_to(self.root / "hosts", target_is_directory=True)
        with self.assertRaises(core.ControllerError):
            self.c.config_read("hosts/ancestor/laptop.nix")

    def test_list_read_search_limits(self):
        self.assertIn("hosts/laptop.nix", self.c.config_list()["files"])
        result = self.c.config_read("hosts/laptop.nix", 0, 1)
        self.assertEqual(result["lines"], ["alpha"])
        self.assertTrue(result["has_more"])
        self.assertEqual(self.c.config_read("hosts/laptop.nix", 1, 1)["lines"], ["beta"])
        self.assertEqual(self.c.config_search("beta")["results"][0]["line"], 2)
        with self.assertRaises(core.ControllerError):
            self.c.config_read("hosts/laptop.nix", 0, 2001)
        (self.root / "hosts" / "big").write_bytes(b"x" * (core.MAX_FILE + 1))
        with self.assertRaises(core.ControllerError):
            self.c.config_read("hosts/big")
        (self.root / "hosts" / "longline").write_text("x" * (core.MAX_READ_TEXT + 1))
        with self.assertRaises(core.ControllerError):
            self.c.config_read("hosts/longline")

    def test_edit_create_receipt_invalidation_and_allowlist(self):
        self.c.receipts["r"] = {"x": 1}
        path = self.root / "hosts" / "laptop.nix"
        os.chmod(path, 0o751)
        self.c.config_edit("hosts/laptop.nix", "alpha", "changed")
        self.assertEqual(path.read_text(), "changed\nbeta\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o751)
        self.assertFalse(self.c.receipts)
        for original in ("", "missing"):
            with self.subTest(original=original), self.assertRaises(core.ControllerError):
                self.c.config_edit("hosts/laptop.nix", original, "z")
        (self.root / "hosts" / "duplicate.nix").write_text("dup dup")
        with self.assertRaises(core.ControllerError):
            self.c.config_edit("hosts/duplicate.nix", "dup", "x")
        self.c.config_create("hosts/new.nix", "x")
        self.assertEqual((self.root / "hosts/new.nix").read_text(), "x")
        with self.assertRaises(core.ControllerError):
            self.c.config_create("hosts/new.nix", "y")
        for path in ("tools/x", ".eca/x", "modulesx/file.nix", "installerx/file.nix"):
            with self.subTest(path=path), self.assertRaises(core.ControllerError):
                self.c.config_create(path, "x")
        for directory in ("modules", "installer"):
            created = f"{directory}/new.nix"
            self.c.config_create(created, "alpha\n")
            self.c.config_edit(created, "alpha", "beta")
            self.assertEqual((self.root / created).read_text(), "beta\n")

    def test_edit_rejects_non_utf8(self):
        path = self.root / "hosts" / "binary.nix"
        path.write_bytes(b"\xff invalid")
        with self.assertRaises(core.ControllerError):
            self.c.config_edit("hosts/binary.nix", "invalid", "safe")

    def test_create_rejects_ignored_file(self):
        (self.root / ".gitignore").write_text("hosts/ignored.nix\n")
        with self.assertRaises(core.ControllerError):
            self.c.config_create("hosts/ignored.nix", "ignored")
        self.assertFalse((self.root / "hosts/ignored.nix").exists())

    def test_create_invalidates_receipt(self):
        self.c.receipts["receipt"] = {"x": 1}
        self.c.config_create("hosts/new.nix", "content")
        self.assertFalse(self.c.receipts)

    def test_snapshot_copies_untracked_and_omits_deleted_indexed(self):
        (self.root / "untracked.txt").write_text("included")
        (self.root / "hosts" / "laptop.nix").unlink()
        destination = self.c.temp / "snapshot-copy"
        self.c._snapshot(destination)
        self.assertEqual((destination / "untracked.txt").read_text(), "included")
        self.assertFalse((destination / "hosts" / "laptop.nix").exists())

    def test_snapshot_rejects_symlink_and_fingerprint_tracks_mode(self):
        target = self.root / "hosts" / "target"
        target.write_text("target")
        link = self.root / "hosts" / "symlink"
        link.symlink_to(target.name)
        with self.assertRaises(core.ControllerError):
            self.c._capture()
        link.unlink()
        before = self.c._fingerprint()
        os.chmod(target, 0o700)
        self.assertNotEqual(before, self.c._fingerprint())

    def test_snapshot_fingerprint_tracks_content_and_names(self):
        before = self.c._fingerprint()
        path = self.root / "hosts" / "laptop.nix"
        path.write_text("different\n")
        changed_content = self.c._fingerprint()
        self.assertNotEqual(before, changed_content)
        (self.root / "hosts" / "new-name").write_text("different\n")
        self.assertNotEqual(changed_content, self.c._fingerprint())

    def test_snapshot_aba_is_rejected(self):
        values = iter(("A", "B", "A"))
        with mock.patch.object(
            self.c, "_capture",
            side_effect=lambda dest=None, expected_total=core.MAX_SNAPSHOT: next(values),
        ):
            with self.assertRaises(core.ControllerError):
                self.c._snapshot(self.c.temp / "aba-snapshot")

    def test_update_validates_names_deduplicates_and_uses_argv(self):
        for inputs in ([], ["--evil"], ["unknown"]):
            with self.subTest(inputs=inputs), self.assertRaises(core.ControllerError):
                self.c.config_update(inputs)
        commands = []

        def run(args, **kwargs):
            if args[0] == "git":
                return subprocess.run(args, **kwargs)
            commands.append((list(args), kwargs))
            return subprocess.CompletedProcess(args, 0, "updated", "")

        self.c.runner = run
        self.c.receipts["old"] = {"x": 1}
        result = self.wait(self.c.config_update(["nixpkgs", "nixpkgs"])["job_id"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"]["updated"], ["nixpkgs"])
        self.assertEqual(commands[0][0][-1], "nixpkgs")
        self.assertEqual(commands[0][0].count("nixpkgs"), 1)
        self.assertFalse(self.c.receipts)

    def test_update_failure_invalidates_receipts(self):
        self.c.receipts["old"] = {"x": 1}

        def run(args, **kwargs):
            if args[0] == "git":
                return subprocess.run(args, **kwargs)
            return subprocess.CompletedProcess(args, 2, "", "update failed")

        self.c.runner = run
        result = self.wait(self.c.config_update(["nixpkgs"])["job_id"])
        self.assertEqual(result["status"], "failed")
        self.assertFalse(self.c.receipts)

    def test_logs_incremental_and_eof(self):
        log_path = self.c.temp / "manual"
        log_path.touch()
        job = {"id": "log", "log_path": log_path}
        self.c.jobs["x"] = {
            "kind": "x", "status": "succeeded", "result": None,
            "error": None, "log_path": log_path,
        }
        self.c._append_log(job, "abc")
        first = self.c.job_status("x", 0, 2)
        second = self.c.job_status("x", first["next_offset"], 10)
        self.assertEqual(first["log"], "ab")
        self.assertTrue(first["has_more"])
        self.assertEqual(second["log"], "c")
        self.assertFalse(second["has_more"])
        self.assertEqual(self.c.job_status("x", 3, 10)["next_offset"], 3)


class FlowTests(RepoFixture):
    STORE = "/nix/store/" + "0" * 32 + "-nixos-system-test"
    HELPER = "/nix/store/" + "0" * 32 + "-mcp/activate"

    def nix_runner(self, response=None, fail_check=False, fail_build=False, during_build=None, commands=None):
        commands = commands if commands is not None else []

        def run(args, **kwargs):
            if args[0] == "git":
                return subprocess.run(args, **kwargs)
            commands.append((list(args), kwargs))
            if args[:3] == ["nix", "flake", "check"] and fail_check:
                return subprocess.CompletedProcess(args, 1, "", "bad check")
            if args[:2] == ["nix", "build"]:
                if during_build:
                    during_build()
                if fail_build:
                    return subprocess.CompletedProcess(args, 1, "", "bad build")
                output = response if response is not None else json.dumps([{"outputs": {"out": self.STORE}}])
                return subprocess.CompletedProcess(args, 0, output, "")
            return subprocess.CompletedProcess(args, 0, "ok", "")

        return run, commands

    def synthetic_store_mocks(self, stack):
        realpath = os.path.realpath
        isdir = os.path.isdir
        access = os.access

        def realpath_selective(path, *args, **kwargs):
            if os.fspath(path) == self.STORE:
                return self.STORE
            return realpath(path, *args, **kwargs)

        def isdir_selective(path):
            if os.fspath(path) == self.STORE:
                return True
            return isdir(path)

        def access_selective(path, mode, *args, **kwargs):
            if os.fspath(path) == self.STORE + "/bin/switch-to-configuration":
                return True
            return access(path, mode, *args, **kwargs)

        stack.enter_context(mock.patch("core.os.path.realpath", side_effect=realpath_selective))
        stack.enter_context(mock.patch("core.os.path.isdir", side_effect=isdir_selective))
        stack.enter_context(mock.patch("core.os.access", side_effect=access_selective))

    def validate_with(self, response=None, fail_check=False, fail_build=False, during_build=None):
        runner, commands = self.nix_runner(response, fail_check, fail_build, during_build)
        self.c.runner = runner
        with ExitStack() as stack:
            self.synthetic_store_mocks(stack)
            started = self.c.config_validate()
            result = self.wait(started["job_id"])
        return result, commands

    def test_validate_success_command_contract_and_receipt(self):
        result, commands = self.validate_with()
        self.assertEqual(result["status"], "succeeded")
        receipt = result["result"]
        self.assertEqual(receipt["system"], self.STORE)
        self.assertEqual(receipt["host"], "laptop")
        self.assertIn(receipt["validation_id"], self.c.receipts)
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[0][0][2:5], ["check", "--no-update-lock-file", "--no-write-lock-file"])
        self.assertEqual(commands[1][0][2:4], ["--no-update-lock-file", "--no-write-lock-file"])
        self.assertTrue(commands[0][0][-1].startswith("path:"))
        self.assertEqual(commands[0][0][-1].split("#")[0], commands[1][0][-1].split("#")[0])
        self.assertIn("nixosConfigurations.laptop.config.system.build.toplevel", commands[1][0][-1])

    def test_validate_check_failure_prevents_build(self):
        result, commands = self.validate_with(fail_check=True)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(commands), 1)
        self.assertFalse(self.c.receipts)

    def test_validate_build_failure_and_bad_json_results(self):
        result, _ = self.validate_with(fail_build=True)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(self.c.receipts)
        for output in ("oops", "[]", "[{},{}]", '[{"outputs":{}}]',
                       '[{"outputs":{"out":"/tmp/no"}}]'):
            with self.subTest(output=output):
                result, _ = self.validate_with(response=output)
                self.assertEqual(result["status"], "failed")
                self.assertFalse(self.c.receipts)

    def test_validate_external_change_during_build_denies_receipt(self):
        def change_source():
            (self.root / "hosts/laptop.nix").write_text("external\n")

        result, _ = self.validate_with(during_build=change_source)
        self.assertEqual(result["status"], "failed")
        self.assertIn("source changed", result["error"])
        self.assertFalse(self.c.receipts)

    def switch_mocks(self, stack):
        original_realpath = os.path.realpath
        original_isfile = os.path.isfile
        original_access = os.access
        original_path_is_file = Path.is_file

        def path_is_file_selective(path):
            if os.fspath(path) == self.HELPER:
                return True
            return original_path_is_file(path)

        def realpath_selective(path, *args, **kwargs):
            if os.fspath(path) == self.HELPER:
                return self.HELPER
            return original_realpath(path, *args, **kwargs)

        def isfile_selective(path):
            if os.fspath(path) in (self.HELPER, "/run/wrappers/bin/pkexec"):
                return True
            return original_isfile(path)

        def access_selective(path, mode, *args, **kwargs):
            if os.fspath(path) in (self.HELPER, "/run/wrappers/bin/pkexec"):
                return True
            return original_access(path, mode, *args, **kwargs)

        stack.enter_context(mock.patch("core.os.path.realpath", side_effect=realpath_selective))
        stack.enter_context(mock.patch.object(Path, "is_file", autospec=True, side_effect=path_is_file_selective))
        stack.enter_context(mock.patch("core.os.path.isfile", side_effect=isfile_selective))
        stack.enter_context(mock.patch("core.os.access", side_effect=access_selective))

    def test_switch_exact_receipt_path_and_single_use(self):
        receipt = {
            "validation_id": "v", "host": "laptop", "source_digest": self.c._fingerprint(),
            "system": self.STORE, "out_link": "unused",
        }
        self.c.receipts["v"] = receipt
        self.c.helper = self.HELPER
        calls = []

        def run(args, **kwargs):
            if args[0] == "git":
                return subprocess.run(args, **kwargs)
            calls.append((args, kwargs))
            return subprocess.CompletedProcess(args, 0, "", "")

        self.c.runner = run
        with ExitStack() as stack:
            self.switch_mocks(stack)
            started = self.c.config_switch("v")
            result = self.wait(started["job_id"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(calls[0][0], ["/run/wrappers/bin/pkexec", self.HELPER, self.STORE])
        self.assertIsNone(calls[0][1]["timeout"])
        self.assertNotIn("v", self.c.receipts)
        with self.assertRaises(core.ControllerError):
            self.c.config_switch("v")

    def test_switch_rejects_unknown_stale_and_host_receipt(self):
        with self.assertRaises(core.ControllerError):
            self.c.config_switch("missing")
        digest = self.c._fingerprint()
        self.c.receipts["old"] = {"host": "laptop", "source_digest": "bad", "system": self.STORE}
        with self.assertRaises(core.ControllerError):
            self.c.config_switch("old")
        self.c.receipts["host"] = {"host": "desktop", "source_digest": digest, "system": self.STORE}
        with self.assertRaises(core.ControllerError):
            self.c.config_switch("host")
        self.c.receipts["changed"] = {"host": "laptop", "source_digest": digest, "system": self.STORE}
        (self.root / "flake.nix").write_text("changed")
        with self.assertRaises(core.ControllerError):
            self.c.config_switch("changed")

    def test_switch_failed_pkexec_consumes_receipt_and_logs_failure(self):
        self.c.receipts["v"] = {
            "host": "laptop", "source_digest": self.c._fingerprint(), "system": self.STORE,
        }
        self.c.helper = self.HELPER

        def run(args, **kwargs):
            if args[0] == "git":
                return subprocess.run(args, **kwargs)
            return subprocess.CompletedProcess(args, 3, "", "authorization denied")

        self.c.runner = run
        with ExitStack() as stack:
            self.switch_mocks(stack)
            result = self.wait(self.c.config_switch("v")["job_id"])
        self.assertEqual(result["status"], "failed")
        self.assertNotIn("v", self.c.receipts)
        self.assertIn("exit 3", result["error"])
        self.assertIn("command failed", result["log"])

    def test_runlog_benign_subprocess_streams_fail_timeout(self):
        self.c.runner = subprocess.run
        self.c._custom_runner = False
        log_path = self.c.temp / "runlog"
        log_path.touch()
        job = {"id": "r", "log_path": log_path}
        text = self.c._runlog(
            job,
            [sys.executable, "-c", 'import sys;print("out");print("err",file=sys.stderr)'],
            self.root,
            timeout=10,
        )
        self.assertEqual(text.strip(), "out")
        self.assertIn("out", log_path.read_text())
        self.assertIn("err", log_path.read_text())
        with self.assertRaises(core.ControllerError):
            self.c._runlog(job, [sys.executable, "-c", 'import sys;print("bad");sys.exit(4)'], self.root, timeout=10)
        with self.assertRaises(core.ControllerError):
            self.c._runlog(job, [sys.executable, "-c", "import time;time.sleep(2)"], self.root, timeout=0.05)

    def test_live_stderr_log_polling_during_benign_process(self):
        self.c.runner = subprocess.run
        self.c._custom_runner = False
        started = threading.Event()
        release = threading.Event()
        script = (
            "import sys,time; print('ready',file=sys.stderr,flush=True); "
            "time.sleep(0.15); print('stdout-marker',flush=True)"
        )
        log_path = self.c.temp / "live-log"
        log_path.touch()
        job = {"id": "live", "log_path": log_path}

        def run_job():
            started.set()
            self.c._runlog(job, [sys.executable, "-c", script], self.root, timeout=5)
            release.set()

        worker = threading.Thread(target=run_job)
        worker.start()
        self.assertTrue(started.wait(1))
        deadline = time.monotonic() + 2
        observed = ""
        while time.monotonic() < deadline and "ready" not in observed:
            observed = log_path.read_text()
            time.sleep(0.005)
        self.assertIn("ready", observed)
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertIn("stdout-marker", log_path.read_text())

    def test_event_blocked_worker_rejects_mutations_and_close_waits(self):
        entered = threading.Event()
        release = threading.Event()

        def blocked(_job):
            entered.set()
            release.wait(5)
            return "done"

        self.c._start("blocked", blocked)
        self.assertTrue(entered.wait(2))
        original = (self.root / "hosts/laptop.nix").read_bytes()
        receipts = {"keep": {"sentinel": 1}}
        self.c.receipts.update(receipts)
        actions = [
            lambda: self.c.config_edit("hosts/laptop.nix", "alpha", "x"),
            lambda: self.c.config_create("hosts/new.nix", "x"),
            lambda: self.c.config_update(["nixpkgs"]),
            lambda: self.c.config_validate(),
            lambda: self.c.config_switch("keep"),
        ]
        for action in actions:
            with self.subTest(action=action), self.assertRaises(core.ControllerError):
                action()
        self.assertEqual((self.root / "hosts/laptop.nix").read_bytes(), original)
        self.assertFalse((self.root / "hosts/new.nix").exists())
        self.assertEqual(self.c.receipts, receipts)
        private_temp = self.c.temp
        closer = threading.Thread(target=self.c.close)
        closer.start()
        time.sleep(0.05)
        self.assertTrue(closer.is_alive())
        self.assertTrue(private_temp.exists())
        release.set()
        closer.join(2)
        self.assertFalse(closer.is_alive())
        self.assertFalse(private_temp.exists())


if __name__ == "__main__":
    unittest.main()
