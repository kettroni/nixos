{ pkgs, ... }:
{
  name = "arki-server";

  nodes.machine = { ... }: {
    imports = [ ../../modules/household ];
    household.server.enable = true;
    household.server.clientUsers = [ "tester" ];
    users.users.tester.isNormalUser = true;
    environment.systemPackages = [ pkgs.emacs-nox pkgs.gnugrep pkgs.tmux ];
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("arki.service", timeout=60)

    runuser = "${pkgs.util-linux}/bin/runuser -u arki --"
    client = "emacsclient -s /run/arki/server --eval"
    check_features = (
        f"{runuser} {client} \"(and (featurep 'arki-server) (featurep 'org-agenda-api))\" | grep -x t"
    )
    machine.wait_until_succeeds(check_features, timeout=30)

    import json
    import shlex

    def rpc(request, user="tester"):
        line = shlex.quote(json.dumps(request))
        output = machine.succeed(
            f"echo {line} | ${pkgs.util-linux}/bin/runuser -u {user} -- arki-rpc"
        )
        return json.loads(output)

    machine.succeed("test \"$(stat -c '%a:%U' /var/lib/household)\" = 700:arki")
    machine.fail(
        "${pkgs.util-linux}/bin/runuser -u tester -- "
        "emacsclient -s /run/arki/server --eval \"(featurep 'arki-server)\""
    )
    original_id = "abcdefghijklmnop"
    original_text = "* Fictional task canary\n"
    original_request = {
        "op": "append", "file": "inbox.org", "base": "missing",
        "id": original_id, "text": original_text,
    }
    assert rpc(original_request)["status"] == "ok"
    conflict = dict(original_request, id="qrstuvwxyzABCDEF")
    assert rpc(conflict)["status"] == "conflict"
    machine.fail(
        "echo '{}' | ${pkgs.util-linux}/bin/runuser -u nobody -- arki-rpc"
    )
    machine.succeed("${pkgs.util-linux}/bin/runuser -u arki -- sh -c 'printf %s fictional-task-canary > /var/lib/household/canary'")
    machine.fail("${pkgs.util-linux}/bin/runuser -u tester -- cat /var/lib/household/canary")
    machine.fail("${pkgs.util-linux}/bin/runuser -u nobody -- cat /var/lib/household/canary")
    machine.fail(
        "${pkgs.util-linux}/bin/runuser -u nobody -- "
        "emacsclient -s /run/arki/server --eval \"(featurep 'arki-server)\""
    )

    pid = machine.succeed("systemctl show --property=MainPID --value arki.service").strip()
    assert pid.isdigit() and int(pid) > 0
    for _ in range(2):
        machine.succeed("tmux new-session -d -s editor 'emacs -Q -nw -f server-start'")
        machine.wait_until_succeeds("emacsclient --eval '(display-graphic-p)' | grep -x nil", timeout=30)
        if _ == 0:
            machine.succeed("emacsclient --eval '(kill-emacs)' || true")
            machine.wait_until_succeeds("! tmux has-session -t editor", timeout=15)
        machine.succeed("systemctl is-active --quiet arki.service")
        current_pid = machine.succeed("systemctl show --property=MainPID --value arki.service").strip()
        assert current_pid == pid, f"arki.service PID changed: {pid} -> {current_pid}"

    machine.succeed("systemctl kill --kill-whom=main --signal=SIGKILL arki.service")
    machine.wait_until_succeeds(
        f"test \"$(systemctl show --property=MainPID --value arki.service)\" != {pid} "
        "&& systemctl is-active --quiet arki.service",
        timeout=30,
    )
    machine.wait_until_succeeds(check_features, timeout=30)
    replay = rpc(original_request)
    assert replay["status"] == "ok" and replay.get("replay") is True
    read_inbox = rpc({"op": "read", "file": "inbox.org"})
    assert read_inbox["text"] == original_text
    assert rpc({"op": "read", "file": "preferences.org"})["status"] == "invalid"
    machine.succeed("emacsclient --eval '(+ 1 1)' | grep -x 2")
    machine.succeed(
        f"""{runuser} {client} '(with-temp-buffer (insert-file-contents "/var/lib/household/canary") (equal (buffer-string) "fictional-task-canary"))' | grep -x t"""
    )
    machine.fail("journalctl -u arki.service --no-pager | grep -F fictional-task-canary")
  '';
}
