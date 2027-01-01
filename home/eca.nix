{ config, lib, osConfig, pkgs, ... }:
let
  settings = import ./eca-settings.nix;
  controller = pkgs.callPackage ../tools/nixos-mcp { };
  elispLauncher = pkgs.callPackage ../tools/elisp-mcp { };
  launcher = pkgs.writeShellScriptBin "nixos-config-eca-mcp" ''
    exec ${controller}/bin/nixos-config-mcp \
      --root ${lib.escapeShellArg (config.home.homeDirectory + "/nixos")} \
      --host ${lib.escapeShellArg osConfig.networking.hostName} \
      serve
  '';
in
{
  # Credentials and authentication remain local; they are not managed or stored here.
  xdg.configFile."eca/config.json".text = builtins.toJSON (settings // {
    mcpServers = (settings.mcpServers or {}) // {
      elisp = {
        command = "${elispLauncher}/bin/eca-elisp-mcp";
        args = [ ];
      };
    } // lib.optionalAttrs (osConfig.networking.hostName == "personal-laptop") {
      # This optional MCP uses a laptop-only checkout outside this repository.
      "eca-slynk" = {
        command = "nix";
        args = [
          "develop"
          "."
          "--command"
          "nix"
          "run"
          "/home/kettroni/projects/common-lisp/eca-slynk-mcp"
          "--"
        ];
      };
    };
  });

  home.packages = [ launcher elispLauncher ];
}
