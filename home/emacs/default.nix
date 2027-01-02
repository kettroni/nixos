{ pkgs, inputs, lib, osConfig, ... }: let
  cfg-path = ".config/emacs/";
  elisp-string = value: if value == null then "nil" else builtins.toJSON value;
in {

  nixpkgs.overlays = [ (import inputs.emacs-overlay) ];

  home.packages = [
    pkgs.nerd-fonts.symbols-only
    (pkgs.emacsWithPackagesFromUsePackage {
      config = ./init.el;
      defaultInitFile = false;
      alwaysEnsure = true;
      package = pkgs.emacs-git;
      extraEmacsPackages = ep: [ ep.elisp-dev-mcp ep.mcp-server-lib ];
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
    "${cfg-path}elisp-snapshot.el" = {
      source = ../../tools/elisp-mcp/snapshot.el;
    };
    "${cfg-path}elisp" = {
      source = ./elisp;
      recursive = true;
    };
    "${cfg-path}themes" = {
      source = ./themes;
      recursive = true;
    };
  } // lib.optionalAttrs osConfig.household.client.enable {
    "${cfg-path}arki" = {
      source = ../../household/lisp;
      recursive = true;
    };
    "${cfg-path}arki-config.el".text = ''
      ;;; arki-config.el --- Generated Arki settings -*- lexical-binding: t; -*-
      (setq arki-root ${elisp-string osConfig.household.stateRoot}
            arki-endpoint ${elisp-string osConfig.household.endpoint}
            arki-default-owner ${elisp-string osConfig.household.defaultOwner})
      (add-to-list 'load-path (expand-file-name "arki" user-emacs-directory))
      (require 'arki-agenda)
      (require 'arki-remote)
    '';
  };
}
