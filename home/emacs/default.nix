{ pkgs, inputs, ... }: let
  cfg-path = ".config/emacs/";
in {

  nixpkgs.overlays = [ (import inputs.emacs-overlay) ];

  home.packages = [
    pkgs.nerd-fonts.symbols-only
    (pkgs.emacsWithPackagesFromUsePackage {
      config = ./init.el;
      defaultInitFile = true;
      alwaysEnsure = true;
      package = pkgs.emacs-git;
      override = self: super: {
        # Update the ECA client without updating Emacs or the overlay lock.
        eca = super.eca.overrideAttrs (_: {
          version = "0.0.1"; # Version declared by upstream eca.el.
          commit = "b012dac67d0fb09667e488a6a3399041953742e5";
          src = pkgs.fetchFromGitHub {
            owner = "editor-code-assistant";
            repo = "eca-emacs";
            rev = "b012dac67d0fb09667e488a6a3399041953742e5";
            hash = "sha256-5xw8gDN9VVVZ0+EeiLVoZNnifAEDdT1414J3rnkNqwo=";
          };
        });
      };
    })
    pkgs.fd
    pkgs.unzip
  ];

  home.file = {
    "${cfg-path}init.el" = {
      source = ./init.el;
    };
    "${cfg-path}elisp" = {
      source = ./elisp;
      recursive = true;
    };
    "${cfg-path}themes" = {
      source = ./themes;
      recursive = true;
    };
  };
}
