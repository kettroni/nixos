import builtins
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


class ConfirmSwitchTests(unittest.TestCase):
    @staticmethod
    def make_stream():
        stream = mock.MagicMock()
        stream.__enter__.return_value = stream
        stream.__exit__.return_value = False
        return stream

    def run_confirmation(self, line):
        tty_in = self.make_stream()
        tty_in.readline.return_value = line
        tty_out = self.make_stream()
        open_mock = mock.Mock(side_effect=[tty_in, tty_out])
        with mock.patch.object(server, "open", open_mock, create=True):
            server.confirm_switch("personal-laptop")
        return open_mock, tty_in, tty_out

    def test_exact_line_accepted_and_prompt_flushed(self):
        opened, tty_in, tty_out = self.run_confirmation("switch personal-laptop\n")
        self.assertEqual(opened.call_args_list, [
            mock.call("/dev/tty", "r"), mock.call("/dev/tty", "w")
        ])
        tty_in.readline.assert_called_once_with()
        self.assertEqual(
            "".join(call.args[0] for call in tty_out.write.call_args_list),
            "Type exactly 'switch personal-laptop' to authorize activation:\n",
        )
        tty_out.flush.assert_called_once_with()

    def test_crlf_accepted(self):
        self.run_confirmation("switch personal-laptop\r\n")

    def test_wrong_host_leading_trailing_spaces_and_eof_rejected(self):
        for line in ("switch other-host\n", " switch personal-laptop\n",
                     "switch personal-laptop \n", ""):
            with self.subTest(line=line):
                tty_in = self.make_stream()
                tty_in.readline.return_value = line
                open_mock = mock.Mock(side_effect=[tty_in, self.make_stream()])
                with mock.patch.object(server, "open", open_mock, create=True):
                    with self.assertRaisesRegex(server.ControllerError, "confirmation did not match"):
                        server.confirm_switch("personal-laptop")
                self.assertEqual(open_mock.call_args_list, [
                    mock.call("/dev/tty", "r"), mock.call("/dev/tty", "w")
                ])

    def test_first_open_failure_does_not_open_output(self):
        open_mock = mock.Mock(side_effect=OSError("input open failed"))
        with mock.patch.object(server, "open", open_mock, create=True):
            with self.assertRaisesRegex(server.ControllerError, "cannot open /dev/tty for confirmation"):
                server.confirm_switch("personal-laptop")
        open_mock.assert_called_once_with("/dev/tty", "r")

    def test_second_open_failure_closes_first_handle(self):
        tty_in = self.make_stream()
        open_mock = mock.Mock(side_effect=[tty_in, OSError("output open failed")])
        with mock.patch.object(server, "open", open_mock, create=True):
            with self.assertRaisesRegex(server.ControllerError, "cannot open /dev/tty for confirmation"):
                server.confirm_switch("personal-laptop")
        self.assertEqual(open_mock.call_args_list, [
            mock.call("/dev/tty", "r"), mock.call("/dev/tty", "w")
        ])
        tty_in.__exit__.assert_called_once()

    def test_input_read_failure_closes_both_handles(self):
        tty_in = self.make_stream()
        tty_in.readline.side_effect = OSError("read failed")
        tty_out = self.make_stream()
        open_mock = mock.Mock(side_effect=[tty_in, tty_out])
        with mock.patch.object(server, "open", open_mock, create=True):
            with self.assertRaisesRegex(server.ControllerError, "cannot open /dev/tty for confirmation"):
                server.confirm_switch("personal-laptop")
        tty_in.__exit__.assert_called_once()
        tty_out.__exit__.assert_called_once()

    @unittest.skipUnless(hasattr(os, "openpty"), "os.openpty unavailable")
    def test_real_nonseekable_pty_accepts_confirmation(self):
        master, slave = os.openpty()
        try:
            slave_path = os.ttyname(slave)
            os.write(master, b"switch personal-laptop\n")
            real_open = builtins.open
            opened_modes = []

            def pty_open(path, mode):
                self.assertEqual(path, "/dev/tty")
                opened_modes.append(mode)
                return real_open(slave_path, mode)

            with mock.patch.object(server, "open", pty_open, create=True):
                server.confirm_switch("personal-laptop")
            self.assertEqual(opened_modes, ["r", "w"])
        finally:
            os.close(master)
            os.close(slave)


class MainSwitchSafetyTests(unittest.TestCase):
    HOST = "personal-laptop"
    RECEIPT = {
        "host": HOST,
        "system": "x86_64-linux",
        "source_digest": "digest",
        "validation_id": "receipt-validation-id",
    }

    def make_controller(self):
        controller = mock.MagicMock()
        controller.__enter__.return_value = controller
        controller.__exit__.return_value = False
        controller.config_validate.return_value = {"job_id": "validate-job"}
        controller.config_diff.return_value = "no changes"
        controller.config_switch.return_value = {"job_id": "switch-job"}
        return controller

    def invoke_main(self, controller, job_results, confirmation=None):
        wait = mock.Mock(side_effect=job_results)
        stderr = io.StringIO()
        stdout = io.StringIO()
        with mock.patch.object(server, "Controller", return_value=controller), \
             mock.patch.object(server, "wait_job", wait), \
             mock.patch.object(server, "confirm_switch", confirmation), \
             mock.patch("sys.stderr", stderr), mock.patch("sys.stdout", stdout):
            result = server.main(["--root", "/unused", "--host", self.HOST, "switch"])
        return result, wait, stderr.getvalue(), stdout.getvalue()

    def test_validation_failure_never_confirms_or_switches(self):
        controller = self.make_controller()
        confirm = mock.Mock()
        result, _, stderr, _ = self.invoke_main(
            controller, [{"status": "failed", "error": "validation failed"}], confirm
        )
        self.assertEqual(result, 1)
        confirm.assert_not_called()
        controller.config_switch.assert_not_called()
        self.assertNotIn("Activation completed.", stderr)

    def test_confirmation_failure_never_switches(self):
        controller = self.make_controller()
        confirm = mock.Mock(side_effect=server.ControllerError("confirmation did not match"))
        result, _, stderr, _ = self.invoke_main(
            controller, [{"status": "succeeded", "result": self.RECEIPT}], confirm
        )
        self.assertEqual(result, 1)
        confirm.assert_called_once_with(self.HOST)
        controller.config_switch.assert_not_called()
        self.assertNotIn("Activation completed.", stderr)

    def test_exact_confirmation_switches_receipt_once_after_validation(self):
        controller = self.make_controller()
        events = []
        controller.config_validate.side_effect = lambda: (
            events.append("validate") or {"job_id": "validate-job"}
        )
        controller.config_switch.side_effect = lambda receipt_id: (
            events.append("switch") or {"job_id": "switch-job"}
        )
        confirm = mock.Mock(side_effect=lambda host: events.append("confirm"))
        result, wait, stderr, _ = self.invoke_main(
            controller,
            [
                {"status": "succeeded", "result": self.RECEIPT},
                {"status": "succeeded", "result": {"job_id": "switch-job"}},
            ],
            confirm,
        )
        self.assertEqual(result, 0)
        confirm.assert_called_once_with(self.HOST)
        controller.config_validate.assert_called_once_with()
        controller.config_switch.assert_called_once_with("receipt-validation-id")
        self.assertEqual(wait.call_args_list, [
            mock.call(controller, "validate-job"), mock.call(controller, "switch-job")
        ])
        self.assertIn("Activation completed.", stderr)
        self.assertEqual(events, ["validate", "confirm", "switch"])

    def test_switch_failure_returns_one_without_activation_success_message(self):
        controller = self.make_controller()
        confirm = mock.Mock()
        result, _, stderr, _ = self.invoke_main(
            controller,
            [
                {"status": "succeeded", "result": self.RECEIPT},
                {"status": "failed", "error": "switch failed"},
            ],
            confirm,
        )
        self.assertEqual(result, 1)
        confirm.assert_called_once_with(self.HOST)
        controller.config_switch.assert_called_once_with("receipt-validation-id")
        self.assertNotIn("Activation completed.", stderr)
        self.assertIn("nixos-mcp: switch failed", stderr)


if __name__ == "__main__":
    unittest.main()
