{ lib, ... }:

{
  imports = [ ./server.nix ./networking.nix ];

  options.household = {
    client.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Enable the household client integration.";
    };
    server.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Enable the household server integration.";
    };
    stateRoot = lib.mkOption {
      type = lib.types.addCheck lib.types.str (lib.hasPrefix "/");
      default = "/var/lib/household";
      description = "Absolute path to the household state root.";
    };
    endpoint = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Optional household server endpoint.";
    };
    defaultOwner = lib.mkOption {
      type = lib.types.str;
      default = "";
      description = "Default household owner.";
    };
  };
}
