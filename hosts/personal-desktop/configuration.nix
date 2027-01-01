{ lib, pkgs, ... }:
{
  imports = [
    ../../modules/workstation.nix
    ../../modules/installer-storage.nix
    ./hardware-configuration.nix
  ];

  household.client.enable = true;

  # Equal mkForce priority merges these mountpoints with installer-storage's root and /boot entries.
  fileSystems = lib.mkForce {
    "/mnt/ssd" = {
      device = "/dev/disk/by-id/ata-Samsung_SSD_850_EVO_250GB_S2R6NXAH235790E-part1";
      fsType = "ext4";
      options = [ "nofail" "x-systemd.device-timeout=10s" ];
    };
    "/mnt/hdd" = {
      device = "/dev/disk/by-id/ata-ST1000DM003-1SB10C_Z9A17EWH-part1";
      fsType = "ext4";
      options = [ "nofail" "x-systemd.device-timeout=10s" ];
    };
  };

  # Only allow the NVIDIA driver, its settings utility, Steam, and Discord to be unfree.
  nixpkgs.config.allowUnfreePredicate = pkg:
    builtins.elem (lib.getName pkg) [ "nvidia-x11" "nvidia-settings" "steam" "steam-unwrapped" "steam-run" "discord" ];

  programs.steam.enable = true;

  environment.systemPackages = [ pkgs.discord ];

  # Use the NVIDIA driver for the desktop GPU, including DisplayPort detection.
  services.xserver.videoDrivers = [ "nvidia" ];
  hardware.graphics.enable = true;
  hardware.nvidia = {
    open = true;
    modesetting.enable = true;
    nvidiaSettings = true;
  };

  services.openssh = {
    # Priority 40 overrides the mkForce 50 disables in workstation and installer profiles.
    enable = lib.mkOverride 40 true;
    # Password authentication is initial LAN troubleshooting access.
    openFirewall = true;
    settings = {
      AllowUsers = [ "kettroni" ];
      PermitRootLogin = "no";
      PasswordAuthentication = true;
      KbdInteractiveAuthentication = false;
    };
  };

  services.kmonad = {
    enable = true;
    keyboards.myKMonadOutput = {
      # The service's --input overrides the laptop device in the shared config.
      device = "/dev/input/by-id/usb-Razer_Razer_BlackWidow_Chroma_V2-event-kbd";
      config = builtins.readFile ../../home/keyboard/config.kbd;
    };
  };
}
