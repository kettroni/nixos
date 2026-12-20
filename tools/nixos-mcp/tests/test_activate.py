import importlib.util
import io
import stat
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock


SPEC = importlib.util.spec_from_file_location(
    "activate_under_test", Path(__file__).resolve().parents[1] / "activate.py"
)
activate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(activate)


class ActivateTests(unittest.TestCase):
    STORE = "/nix/store/" + "a" * 32 + "-nixos-system-test"

    class FakeStat:
        st_mode = stat.S_IFREG | 0o600
        st_uid = 0

    def common_mocks(self, stack, store=None):
        store = store or self.STORE
        switch = store + "/bin/switch-to-configuration"
        original_realpath = activate.os.path.realpath
        original_isdir = activate.os.path.isdir
        original_isfile = activate.os.path.isfile
        original_access = activate.os.access

        def realpath_selective(path, *args, **kwargs):
            if path == store:
                return store
            return original_realpath(path, *args, **kwargs)

        def isdir_selective(path):
            if path == store:
                return True
            return original_isdir(path)

        def isfile_selective(path):
            if path in (switch, activate.NIX_ENV):
                return True
            return original_isfile(path)

        def access_selective(path, mode, *args, **kwargs):
            if path in (switch, activate.NIX_ENV):
                return True
            return original_access(path, mode, *args, **kwargs)

        stack.enter_context(mock.patch.object(activate.os, "geteuid", return_value=0))
        stack.enter_context(mock.patch.object(activate.os.path, "realpath", side_effect=realpath_selective))
        stack.enter_context(mock.patch.object(activate.os.path, "isdir", side_effect=isdir_selective))
        stack.enter_context(mock.patch.object(activate.os.path, "isfile", side_effect=isfile_selective))
        stack.enter_context(mock.patch.object(activate.os, "access", side_effect=access_selective))
        stack.enter_context(mock.patch.object(activate.os, "open", return_value=12))
        stack.enter_context(mock.patch.object(activate.os, "fstat", return_value=self.FakeStat()))
        stack.enter_context(mock.patch.object(activate.os, "close"))
        return switch

    def test_requires_root_and_one_valid_system_argument(self):
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(activate.os, "geteuid", return_value=1000))
            stderr = stack.enter_context(mock.patch("sys.stderr", new_callable=io.StringIO))
            self.assertEqual(activate.main([self.STORE]), 1)
            self.assertIn("root", stderr.getvalue())
        with mock.patch.object(activate.os, "geteuid", return_value=0):
            for args in ([], ["x", "y"], ["/nix/store/" + "z" * 32 + "-nixos-system-x"]):
                with self.subTest(args=args):
                    self.assertNotEqual(activate.main(args), 0)

    def test_rejects_realpath_alias(self):
        with ExitStack() as stack:
            self.common_mocks(stack)
            stack.enter_context(mock.patch.object(activate.os.path, "realpath", return_value="/some/alias"))
            stderr = stack.enter_context(mock.patch("sys.stderr", new_callable=io.StringIO))
            self.assertEqual(activate.main([self.STORE]), 1)
            self.assertIn("real directory", stderr.getvalue())

    def test_success_uses_exact_argv_and_environment(self):
        calls = []

        def run(*args, **kwargs):
            calls.append((args, kwargs))
            return type("Process", (), {"returncode": 0})()

        with ExitStack() as stack:
            switch = self.common_mocks(stack)
            stack.enter_context(mock.patch.object(activate.fcntl, "flock"))
            stack.enter_context(mock.patch.object(activate.subprocess, "run", side_effect=run))
            self.assertEqual(activate.main([self.STORE]), 0)
        environment = {"PATH": "/run/current-system/sw/bin", "HOME": "/root", "LANG": "C.UTF-8"}
        self.assertEqual(calls[0][0][0], [activate.NIX_ENV, "--profile", "/nix/var/nix/profiles/system", "--set", self.STORE])
        self.assertEqual(calls[1][0][0], [switch, "switch"])
        self.assertEqual(calls[0][1], {"env": environment, "check": False})
        self.assertEqual(calls[1][1], {"env": environment, "check": False})

    def test_failed_profile_run_does_not_attempt_activation(self):
        calls = []

        def run(*args, **kwargs):
            calls.append((args, kwargs))
            return type("Process", (), {"returncode": 7})()

        with ExitStack() as stack:
            self.common_mocks(stack)
            stack.enter_context(mock.patch.object(activate.fcntl, "flock"))
            stack.enter_context(mock.patch.object(activate.subprocess, "run", side_effect=run))
            stderr = stack.enter_context(mock.patch("sys.stderr", new_callable=io.StringIO))
            self.assertEqual(activate.main([self.STORE]), 7)
        self.assertEqual(len(calls), 1)
        self.assertIn("activation was not attempted", stderr.getvalue())

    def test_lock_busy_prevents_profile_and_activation(self):
        with ExitStack() as stack:
            self.common_mocks(stack)
            stack.enter_context(mock.patch.object(activate.fcntl, "flock", side_effect=BlockingIOError("locked")))
            run = stack.enter_context(mock.patch.object(activate.subprocess, "run"))
            stderr = stack.enter_context(mock.patch("sys.stderr", new_callable=io.StringIO))
            self.assertEqual(activate.main([self.STORE]), 1)
        run.assert_not_called()
        self.assertIn("locked", stderr.getvalue())

    def test_activation_failure_reports_profile_partial_state(self):
        results = [type("Process", (), {"returncode": 0})(), type("Process", (), {"returncode": 9})()]

        with ExitStack() as stack:
            self.common_mocks(stack)
            stack.enter_context(mock.patch.object(activate.fcntl, "flock"))
            stack.enter_context(mock.patch.object(activate.subprocess, "run", side_effect=results))
            stderr = stack.enter_context(mock.patch("sys.stderr", new_callable=io.StringIO))
            self.assertEqual(activate.main([self.STORE]), 9)
        self.assertIn("profile changed, but activation failed", stderr.getvalue())
        self.assertIn("no rollback", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
