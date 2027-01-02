{ lib, pkgs, inputs, ... }:

{
  imports = [
    ../../modules/base.nix
    ./hardware-configuration.nix
  ];

  household = {
    client.enable = true;
    server.enable = true;
    server.clientUsers = [ "kettroni" ];
  };

  # SSH authorized key sourced from personal-desktop.
  users.users.kettroni.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKrlZY0sABnWWqM3CXFCDhLFIudLSjGUYGEmefCJmLAs"
  ];

  console.useXkbConfig = true;

  services = {
    # Enable touchpad support (enabled default in most desktopManager).
    libinput.enable = true;
    udisks2.enable = true;

    xserver = {
      enable = true;
      windowManager.qtile = {
        enable = true;
      };
    };

    kmonad = {
      enable = true;
      keyboards = {
        myKMonadOutput = {
          device = "/dev/input/by-path/platform-i8042-serio-0-event-kbd";
          config = builtins.readFile ../../home/keyboard/config.kbd;
        };
      };
    };
  };

  system.stateVersion = "24.05"; # Did you read the comment?
}
