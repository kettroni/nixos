{ lib, ... }:
{
  # Generic initial boot support. The installer replaces this with detected
  # non-filesystem hardware information for future rebuilds.
  boot.initrd.availableKernelModules = [ "xhci_pci" "ahci" "nvme" "usb_storage" "usbhid" "sd_mod" ];
  networking.useDHCP = lib.mkDefault true;
}
