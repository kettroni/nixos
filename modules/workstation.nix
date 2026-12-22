{ config, lib, pkgs, ... }:

{
  imports = [ ./base.nix ];

  options.workstation.laptop = lib.mkEnableOption "laptop workstation profile";

  config = {
    nixpkgs.hostPlatform = "x86_64-linux";
    hardware.enableAllHardware = true;
    console.useXkbConfig = true;
    services.xserver.enable = true;
    services.xserver.xkb.layout = "fi";
    services.xserver.windowManager.qtile.enable = true;
    services.xserver.displayManager.lightdm.enable = true;
    services.displayManager.defaultSession = "qtile";
    services.displayManager.autoLogin.enable = lib.mkForce false;
    services.openssh.enable = lib.mkForce false;
    zramSwap.enable = true;

    users.mutableUsers = false;
    users.users.kettroni.uid = 1000;
    users.users.kettroni.hashedPasswordFile = "/var/lib/nixos/kettroni-password.hash";
    users.users.root.hashedPassword = "!";
    users.users.root.initialHashedPassword = lib.mkForce null;

    home-manager.users.kettroni.services.picom.backend = lib.mkForce "xrender";

    system.stateVersion = "24.05";
  };
}
