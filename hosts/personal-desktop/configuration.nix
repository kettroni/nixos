{
  imports = [
    ../../modules/workstation.nix
    ../../modules/installer-storage.nix
    ./hardware-configuration.nix
  ];

  services.kmonad = {
    enable = true;
    keyboards.myKMonadOutput = {
      # The service's --input overrides the laptop device in the shared config.
      device = "/dev/input/by-id/usb-Razer_Razer_BlackWidow_Chroma_V2-event-kbd";
      config = builtins.readFile ../../home/keyboard/config.kbd;
    };
  };
}
