{ pkgs, ... }:
{
  name = "arki-server";

  nodes.machine = { ... }: {
    imports = [ ../../modules/household ];
    household.server.enable = true;
    household.mobile.enable = true;
    household.mobile.tunnel.enable = true;
    services.openssh.enable = true;
    services.openssh.openFirewall = false;
    systemd.services.arki-mobile.unitConfig.ConditionPathExists = "/run/secrets/arki-mobile";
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

    machine.succeed("install -d -m 700 /run/secrets && printf '%048d' 0 | tr 0 Z > /run/secrets/arki-mobile && chmod 600 /run/secrets/arki-mobile")
    machine.start_job("systemctl start arki-mobile.service")
    machine.wait_for_unit("arki-mobile.service", timeout=30)
    machine.wait_until_succeeds("ss -ltn | grep -E '127\\.0\\.0\\.1:8765|\\[::1\\]:8765'", timeout=20)
    listeners = machine.succeed("ss -ltn")
    assert "0.0.0.0:8765" not in listeners and "[::]:8765" not in listeners

    machine.wait_for_unit("sshd.service")
    machine.succeed("install -d -m 755 /run/arki-keys && ssh-keygen -q -t ed25519 -N \"\" -f /run/phone && install -m 644 /run/phone.pub /run/arki-keys/phone")
    machine.succeed("echo 127.0.0.1 $(cat /etc/ssh/ssh_host_ed25519_key.pub) > /run/pinned")
    ssh = ("ssh -F /dev/null -i /run/phone -o IdentitiesOnly=yes -o BatchMode=yes "
           "-o StrictHostKeyChecking=yes -o UserKnownHostsFile=/run/pinned "
           "-o ExitOnForwardFailure=yes -o ConnectTimeout=5 ")
    target = " arki-tunnel@127.0.0.1"
    forward = ssh + "-fNM -S /run/control -L 127.0.0.1:18765:127.0.0.1:8765" + target
    machine.succeed(forward)
    machine.fail(ssh + target + " true")
    machine.fail(ssh + "-W 127.0.0.1:22" + target)
    machine.fail("timeout 8 " + ssh + "-N -R 127.0.0.1:18766:127.0.0.1:8765" + target + "; test $? -ne 255")

    token = "Z" * 48
    endpoint = "http://127.0.0.1:18765/v1/mobile"

    def mobile(request, authorization=token):
        payload = shlex.quote(json.dumps(request))
        auth = "" if authorization is None else f"-H {shlex.quote('Authorization: Bearer ' + authorization)}"
        status = machine.succeed(
            "${pkgs.curl}/bin/curl -sS -o /tmp/mobile-response -w '%{http_code}' "
            f"-H 'Content-Type: application/json' {auth} --data {payload} {endpoint}"
        ).strip()
        response = machine.succeed("cat /tmp/mobile-response")
        return int(status), json.loads(response)

    assert mobile({"op": "list"}, None)[0] == 401
    assert mobile({"op": "list"}, "Y" * 48)[0] == 401
    status, result = mobile({"op": "list"})
    assert status == 200 and result["items"] == []
    assert mobile({"op": "capture", "title": "Milk", "id": "a" * 32}) == (200, {"status": "ok"})
    assert mobile({"op": "capture", "title": "Milk", "id": "a" * 32}) == (200, {"status": "ok"})
    status, result = mobile({"op": "list"})
    assert status == 200 and [item["title"] for item in result["items"]] == ["Milk"]
    for request in ({"op": "summary"}, {"op": "widget"}, {"op": "search", "query": "Fictional"}):
        status, result = mobile(request)
        assert status == 200 and "fictional task canary" not in json.dumps(result).lower()
        assert "/var/lib/household/inbox.org" not in json.dumps(result)
    assert mobile({"op": "read", "file": "inbox.org"})[0] == 400
    output = machine.succeed(
        "echo '{\"op\":\"read\",\"file\":\"inbox.org\"}' | "
        "${pkgs.util-linux}/bin/runuser -u arki-mobile -- "
        "${pkgs.socat}/bin/socat - UNIX-CONNECT:/run/arki-mobile/rpc"
    )
    assert json.loads(output) == {"status": "invalid"}
    machine.fail("echo '{\"op\":\"read\",\"file\":\"inbox.org\"}' | ${pkgs.util-linux}/bin/runuser -u arki-mobile -- arki-rpc")
    machine.fail("${pkgs.util-linux}/bin/runuser -u arki-mobile -- cat /var/lib/household/inbox.org")
    machine.fail("journalctl -u arki-mobile.service --no-pager | grep -F ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ")

    machine.succeed("printf '%048d' 0 | tr 0 X > /run/secrets/arki-mobile && systemctl restart arki-mobile.service")
    machine.wait_until_succeeds("ss -ltn | grep -F 127.0.0.1:8765", timeout=20)
    assert mobile({"op": "list"})[0] == 401
    assert mobile({"op": "list"}, "X" * 48)[0] == 200
    machine.succeed("rm /run/arki-keys/phone")
    machine.succeed(ssh + "-S /run/control -O exit" + target)
    machine.wait_until_succeeds("! ss -ltn | grep -F 127.0.0.1:18765", timeout=20)
    machine.fail(forward)
  '';
}
