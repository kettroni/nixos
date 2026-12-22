{ lib, pkgs, modulesPath, installerPackage, ... }:
let
  installerInfo = pkgs.writeShellScriptBin "installer-info" ''
    printf '%s\n' \
      'This is a temporary NixOS installer. It contains no personal files or credentials.' \
      'sudo install-host --dry-run provides a read-only installation preview.' \
      'sudo install-host offers a guided whole-drive replacement after confirmation.' \
      'Guide: /etc/installation.md' \
      'Press Enter to close.'
    read -r answer
  '';
in
{
  imports = [
    ../modules/workstation.nix
    (modulesPath + "/installer/cd-dvd/installation-cd-base.nix")
  ];

  networking.hostName = lib.mkForce "nixos-installer";
  boot.initrd.availableKernelModules = [ "xhci_pci" "ahci" "nvme" "usb_storage" "usbhid" "sd_mod" ];
  networking.useDHCP = lib.mkDefault true;
  boot.loader.systemd-boot.enable = lib.mkForce false;
  boot.loader.efi.canTouchEfiVariables = lib.mkForce false;
  services.udisks2.enable = lib.mkForce false;
  services.getty.autologinUser = lib.mkForce "kettroni";
  services.getty.helpLine = lib.mkForce ''
    NixOS installer: local autologin is kettroni; sudo is passwordless here only.
    Root and nixos logins are locked; SSH is disabled.
    Preview: sudo install-host --dry-run.
    Install: sudo install-host (erases the explicitly selected drive after confirmations).
    Guide: /etc/installation.md.
    No personal home data is included.
  '';

  services.displayManager.autoLogin.enable = lib.mkOverride 40 true;
  services.openssh.enable = lib.mkOverride 40 false;
  users.mutableUsers = lib.mkOverride 40 true;
  users.users.kettroni.uid = lib.mkOverride 40 1000;
  users.users.kettroni.hashedPasswordFile = lib.mkOverride 40 null;
  users.users.kettroni.initialHashedPassword = lib.mkOverride 40 "";
  users.users.root.hashedPassword = lib.mkOverride 40 "!";
  users.users.root.initialHashedPassword = lib.mkOverride 40 null;
  users.users.nixos.initialHashedPassword = lib.mkForce null;
  users.users.nixos.hashedPassword = lib.mkForce "!";

  home-manager.users.kettroni = {
    programs.bash.shellAliases.sw = lib.mkForce "installer-info";
    programs.bash.shellAliases.en = lib.mkForce "vim /etc/installation.md";
    home.file.qtile_config.source = lib.mkForce (pkgs.writeText "qtile-installer-config.py" (
      builtins.replaceStrings
        [ "nixos-config-mcp --root /home/kettroni/nixos --host laptop switch"
          "Validate and switch laptop configuration"
          "widget.Battery(format=\"{percent:2.0%}\")," ]
        [ "installer-info" "About the NixOS installer" "" ]
        (builtins.readFile ../home/qtile/config.py)
    ));
  };

  environment.etc."nixos-install-media".text = "nixos installation media\n";
  environment.etc."installation.md".source = ../INSTALLATION.md;
  environment.systemPackages = [ installerPackage installerInfo ];
  isoImage.storeContents = [ installerPackage ];
  isoImage.squashfsCompression = "zstd -Xcompression-level 3";
  system.installer.channel.enable = false;
}
