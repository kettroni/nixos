{ config, lib, pkgs, ... }:

let
  cfg = config.household.mobile;
  validTokenFile =
    lib.hasPrefix "/" cfg.tokenFile
    && !(lib.hasPrefix "/nix/store/" cfg.tokenFile)
    && !(lib.hasInfix ":" cfg.tokenFile)
    && !(lib.hasInfix "\n" cfg.tokenFile);
in
{
  options.household.mobile = {
    enable = lib.mkEnableOption "loopback-only Arki mobile gateway";
    tunnel.enable = lib.mkEnableOption "restricted arki-tunnel SSH account (requires separately provisioned authorized keys)";
    tokenFile = lib.mkOption {
      type = lib.types.str;
      default = "/run/secrets/arki-mobile";
      description = "Runtime-only absolute token pathname outside the Nix store.";
    };
    port = lib.mkOption {
      type = lib.types.port;
      default = 8765;
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.household.server.enable;
        message = "household.mobile requires household.server.enable.";
      }
      {
        assertion = !cfg.tunnel.enable || config.services.openssh.enable;
        message = "SSH required for Arki tunnel.";
      }
      {
        assertion = validTokenFile;
        message = "household.mobile.tokenFile must be absolute, outside /nix/store, and contain no colon or newline.";
      }
      {
        assertion = cfg.port >= 1024;
        message = "household.mobile.port must be at least 1024.";
      }
      {
        assertion = !(builtins.elem cfg.port config.networking.firewall.allowedTCPPorts);
        message = "household.mobile.port must not be opened in networking.firewall.allowedTCPPorts.";
      }
    ];

    users.groups.arki-tunnel = lib.mkIf cfg.tunnel.enable { };
    users.users.arki-tunnel = lib.mkIf cfg.tunnel.enable {
      isSystemUser = true;
      group = "arki-tunnel";
    };
    services.openssh.extraConfig = lib.mkIf cfg.tunnel.enable (lib.mkAfter ''
      Match User arki-tunnel
      AuthenticationMethods publickey
      AuthorizedKeysFile /run/arki-keys/phone
      MaxSessions 0
      AllowTcpForwarding local
      PermitOpen 127.0.0.1:${toString cfg.port}
      AllowStreamLocalForwarding no
      AllowAgentForwarding no
      PermitTTY no
      PermitTunnel no
      X11Forwarding no
      Match all
    '');

    users.groups.arki-mobile = { };
    users.users.arki-mobile = {
      isSystemUser = true;
      group = "arki-mobile";
    };

    systemd.tmpfiles.rules = [ "d /run/arki-mobile 2750 arki arki-mobile -" ];
    systemd.services.arki.environment.ARKI_MOBILE_SOCKET = "/run/arki-mobile/rpc";
    systemd.services.arki.serviceConfig.ReadWritePaths = lib.mkAfter [ "/run/arki-mobile" ];

    systemd.services.arki-mobile = {
      after = [ "arki.service" ];
      wants = [ "arki.service" ];
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        User = "arki-mobile";
        Group = "arki-mobile";
        LoadCredential = "token:${cfg.tokenFile}";
        ExecStart = "${pkgs.python3}/bin/python3 -I ${./mobile.py} ${toString cfg.port}";
        UMask = "0077";
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" ];
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
        InaccessiblePaths = [ "-/run/arki-client" "-/run/arki" "-${config.household.stateRoot}" ];
        CapabilityBoundingSet = "";
        Restart = "on-failure";
        RestartSec = "5s";
      };
    };
  };
}
