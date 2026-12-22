{ config, lib, pkgs, hostName, ... }:

let
  switchCommand = "nixos-config-mcp --root /home/kettroni/nixos --host ${hostName} switch";
  isLaptop = config.workstation.laptop or true;
  qtileSource = builtins.replaceStrings
    [ "nixos-config-mcp --root /home/kettroni/nixos --host laptop switch"
      "Validate and switch laptop configuration"
      "widget.Battery(format=\"{percent:2.0%}\")," ]
    [ switchCommand
      "Validate and switch ${hostName} configuration"
      (if isLaptop then "widget.Battery(format=\"{percent:2.0%}\")," else "") ]
    (builtins.readFile ../home/qtile/config.py);
in
{
  networking.hostName = lib.mkForce hostName;

  home-manager.users.kettroni = {
    programs.bash.shellAliases.sw = lib.mkForce switchCommand;
    programs.bash.shellAliases.en = lib.mkForce "vim /home/kettroni/nixos/hosts/${hostName}/configuration.nix";
    home.file.qtile_config.source = lib.mkForce (pkgs.writeText "qtile-${hostName}-config.py" qtileSource);
  };
}
