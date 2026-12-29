{ lib, ... }:
{
  imports = [
    ../../modules/workstation.nix
    ../../modules/installer-storage.nix
    ./hardware-configuration.nix
  ];

  # Only allow the NVIDIA driver and its settings utility to be unfree.
  nixpkgs.config.allowUnfreePredicate = pkg:
    builtins.elem (lib.getName pkg) [ "nvidia-x11" "nvidia-settings" ];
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
