{
  description = "Nixos config flake";

  nixConfig = {
    # Use 'extra-substituters' to ADD to the default caches (like cache.nixos.org)
    extra-substituters = [
      "https://nix-community.cachix.org"
    ];

    # Use 'extra-trusted-public-keys' to ADD to the public key
    extra-trusted-public-keys = [
      "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
    ];
  };

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";

    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    emacs-overlay = {
      url = "github:nix-community/emacs-overlay";
    };

    kmonad = {
      type = "git";
      url = "https://github.com/kmonad/kmonad";
      dir = "nix";
      submodules = true;
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, kmonad, ... }@inputs:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      lib = nixpkgs.lib;
      nixosConfigMcp = pkgs.callPackage ./tools/nixos-mcp { };
      hostNames = lib.filterAttrs
        (hostName: kind:
          kind == "directory"
          && builtins.match "[a-z]([a-z0-9-]{0,61}[a-z0-9])?" hostName != null
          && (let entries = builtins.readDir (./hosts + "/${hostName}");
              in builtins.hasAttr "configuration.nix" entries
                && entries."configuration.nix" == "regular"))
        (builtins.readDir ./hosts);
      hostConfigurations = builtins.mapAttrs
        (hostName: _: lib.nixosSystem {
          specialArgs = { inherit inputs hostName; };
          modules = [
            (./hosts + "/${hostName}/configuration.nix")
            inputs.home-manager.nixosModules.default
            kmonad.nixosModules.default
            ./modules/host-identity.nix
          ];
        })
        hostNames;
      configSource = builtins.path {
        path = ./.;
        name = "nixos-config-source";
        filter = path: type:
          let
            rel = if toString path == toString ./. then "" else lib.removePrefix (toString ./. + "/") (toString path);
            basename = lib.last (lib.splitString "/" rel);
            sourceTree = lib.hasPrefix "home/" rel || lib.hasPrefix "hosts/" rel
              || lib.hasPrefix "modules/" rel || lib.hasPrefix "installer/" rel
              || lib.hasPrefix "tools/nixos-mcp/" rel || lib.hasPrefix "tools/desktop-installer/" rel;
            allowedFile = builtins.elem rel [ "flake.nix" "flake.lock" "DESKTOP-TRIAL.md" "INSTALLATION.md" ]
              || sourceTree && builtins.any (suffix: lib.hasSuffix suffix basename) [ ".nix" ".el" ".py" ".png" ".kbd" ];
            allowedDir = type == "directory" && !lib.hasPrefix "." basename
              && !(builtins.elem basename [ "__pycache__" ".git" ])
              && (rel == "" || rel == "home" || rel == "hosts" || rel == "modules" || rel == "installer"
                || lib.hasPrefix "home/" rel || lib.hasPrefix "hosts/" rel
                || lib.hasPrefix "modules/" rel || lib.hasPrefix "installer/" rel
                || rel == "tools" || rel == "tools/nixos-mcp" || lib.hasPrefix "tools/nixos-mcp/" rel
                || rel == "tools/desktop-installer" || lib.hasPrefix "tools/desktop-installer/" rel);
          in
            type != "symlink" && !lib.hasPrefix "." basename
            && (allowedFile || allowedDir)
            && !(lib.hasSuffix ".pyc" basename || lib.hasPrefix "result" basename);
      };
      hostInstaller = pkgs.callPackage ./tools/desktop-installer { inherit configSource; nix = pkgs.nixVersions.latest; };
      baseIso = lib.nixosSystem {
        specialArgs = { inherit inputs hostInstaller; hostName = "nixos-installer"; installerPackage = hostInstaller; };
        modules = [ ./installer/iso.nix inputs.home-manager.nixosModules.default ];
      };
      minimalIso = lib.nixosSystem {
        specialArgs = { installerPackage = hostInstaller; };
        modules = [ ./installer/minimal-iso.nix ];
      };
    in {
      nixosConfigurations = hostConfigurations // {
        # Temporary test activation only; never use the normal household tree.
        arki-trial = hostConfigurations.personal-laptop.extendModules {
          modules = [ ({ lib, ... }: {
            networking.hostName = lib.mkForce "personal-laptop";
            household.stateRoot = "/var/lib/household-a22-trial";
            household.mobile.enable = true;
            household.mobile.tunnel.enable = true;
            systemd.services.arki.serviceConfig.InaccessiblePaths = lib.mkAfter [ "-/var/lib/household" ];
            systemd.services.arki-mobile.unitConfig.ConditionPathExists = [
              "/run/secrets/arki-mobile"
              "/run/arki-keys/phone"
            ];
          }) ];
        };
      };

      packages.${system} = {
        nixos-config-mcp = nixosConfigMcp;
        host-installer = hostInstaller;
        base-iso = baseIso.config.system.build.isoImage;
        minimal-iso = minimalIso.config.system.build.isoImage;
      };
      apps.${system}.nixos-config-mcp = {
        type = "app";
        program = "${nixosConfigMcp}/bin/nixos-config-mcp";
        meta.description = nixosConfigMcp.meta.description;
      };
      checks.${system} = {
        arki-server = pkgs.testers.runNixOSTest (import ./household/tests/server.nix);
        nixos-config-mcp = nixosConfigMcp;
        host-installer = hostInstaller;
        minimal-iso-settings = assert lib.all (entry: entry.assertion) minimalIso.config.assertions;
          assert !minimalIso.config.services.xserver.enable;
          assert !minimalIso.config.services.openssh.enable;
          assert minimalIso.config.users.users.root.hashedPassword == "!";
          assert minimalIso.config.users.users.nixos.hashedPassword == "!";
          assert !(minimalIso.config ? home-manager);
          assert minimalIso.config.services.getty.autologinUser == "kettroni";
          assert minimalIso.config.security.sudo.wheelNeedsPassword == false;
          assert minimalIso.config.networking.networkmanager.enable;
          assert lib.elem "size=90%" minimalIso.config.fileSystems."/nix/.rw-store".options;
          assert minimalIso.config.fileSystems."/nix/.rw-store".neededForBoot;
          assert minimalIso.config.isoImage.makeEfiBootable && minimalIso.config.isoImage.makeUsbBootable;
          pkgs.runCommand "minimal-iso-settings" { } "touch $out";
      };
    };
}
