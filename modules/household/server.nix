{ config, lib, pkgs, ... }:

let
  cfg = config.household;
  api = pkgs.fetchFromGitHub {
    owner = "colonelpanic8";
    repo = "org-agenda-api";
    rev = "53bffd293c471ebe386424ae8a345b11df09306e";
    hash = "sha256-y//2EeADAaf+Ccpc6u/nJ9tP8B+Sf+qBPkB7g+0cUj4=";
  };
  emacs = (pkgs.emacsPackagesFor pkgs.emacs-nox).emacsWithPackages (ep: [ ep.simple-httpd ]);
  safeStateRoot = builtins.match "/var/lib/household(-[a-zA-Z0-9_-]+)?" cfg.stateRoot != null;
in
{
  options.household.server.clientUsers = lib.mkOption {
    type = lib.types.listOf lib.types.str;
    default = [ ];
    description = "Trusted local accounts allowed to edit shared Org files through the Arki socket.";
  };

  config = lib.mkIf cfg.server.enable {
    assertions = [
      {
        assertion = safeStateRoot;
        message = "household.stateRoot must match /var/lib/household(-[a-zA-Z0-9_-]+)?.";
      }
    ];

    users.groups.arki = { };
    users.groups.arki-clients.members = cfg.server.clientUsers;
    users.users.arki = {
      isSystemUser = true;
      group = "arki";
      home = "/run/arki";
      createHome = false;
      shell = "/run/current-system/sw/bin/nologin";
    };

    systemd.tmpfiles.rules = lib.optionals safeStateRoot [
      "d ${cfg.stateRoot} 0700 arki arki -"
      "d /run/arki-client 2750 arki arki-clients -"
    ];

    environment.systemPackages = [
      (pkgs.writeShellScriptBin "arki-rpc" ''
        exec ${pkgs.socat}/bin/socat -t15 -T20 STDIO UNIX-CONNECT:/run/arki-client/rpc
      '')
    ];

    systemd.services.arki = {
      wantedBy = [ "multi-user.target" ];
      environment = {
        ARKI_ROOT = cfg.stateRoot;
        ARKI_SOCKET = "/run/arki-client/rpc";
      };
      serviceConfig = {
        Type = "simple";
        User = "arki";
        Group = "arki";
        WorkingDirectory = cfg.stateRoot;
        RuntimeDirectory = "arki";
        RuntimeDirectoryMode = "0700";
        UMask = "0077";
        ExecStart = "${emacs}/bin/emacs --fg-daemon=/run/arki/server -Q -L ${../../household/lisp} -L ${api} -l ${./server.el}";
        Restart = "on-failure";
        RestartSec = "3s";
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateDevices = true;
        PrivateNetwork = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        RestrictAddressFamilies = [ "AF_UNIX" ];
        ReadWritePaths = [ cfg.stateRoot "/run/arki-client" ];
        CapabilityBoundingSet = "";
      };
    };
  };
}
