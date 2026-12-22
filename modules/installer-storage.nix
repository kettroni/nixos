{ lib, ... }:

{
  boot.initrd.luks.devices = lib.mkForce {
    cryptroot.device = "/dev/disk/by-partlabel/NIXOS_CRYPT";
  };
  fileSystems = lib.mkForce {
    "/" = { device = "/dev/disk/by-label/NIXOS_ROOT"; fsType = "ext4"; };
    "/boot" = {
      device = "/dev/disk/by-partlabel/NIXOS_EFI";
      fsType = "vfat";
      options = [ "fmask=0077" "dmask=0077" ];
    };
  };
  swapDevices = lib.mkForce [ ];
  boot.supportedFilesystems = [ "ext4" ];
  boot.loader.efi.canTouchEfiVariables = lib.mkForce false;
  boot.loader.systemd-boot.enable = lib.mkForce true;

  services.displayManager.autoLogin.enable = lib.mkForce false;
  services.openssh.enable = lib.mkForce false;
  users.mutableUsers = lib.mkForce false;
  users.users.kettroni.uid = lib.mkForce 1000;
  users.users.kettroni.hashedPasswordFile = lib.mkForce "/var/lib/nixos/kettroni-password.hash";
  users.users.kettroni.initialHashedPassword = lib.mkForce null;
  users.users.root.hashedPassword = lib.mkForce "!";
  users.users.root.initialHashedPassword = lib.mkForce null;
}
