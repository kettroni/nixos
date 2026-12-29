{ config, lib, pkgs, modulesPath, installerPackage, ... }:

{
  imports = [
    (modulesPath + "/installer/cd-dvd/installation-cd-minimal.nix")
  ];

  nixpkgs.hostPlatform = "x86_64-linux";
  nix.package = pkgs.nixVersions.latest;
  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    max-jobs = 1;
    cores = 2;
    trusted-users = lib.mkForce [ "root" ];
  };

  networking.hostName = lib.mkForce "nixos-installer";
  networking.networkmanager.enable = true;
  networking.wireless.enable = lib.mkForce false;
  networking.useDHCP = lib.mkDefault true;

  console.keyMap = "fi";
  i18n.defaultLocale = "en_US.UTF-8";

  boot.initrd.availableKernelModules = [
    "xhci_pci"
    "ahci"
    "nvme"
    "usb_storage"
    "usbhid"
    "sd_mod"
  ];
  boot.loader.systemd-boot.enable = lib.mkForce false;
  boot.loader.efi.canTouchEfiVariables = lib.mkForce false;

  services.xserver.enable = lib.mkForce false;
  services.openssh.enable = lib.mkForce false;
  services.udisks2.enable = lib.mkForce false;
  services.getty.autologinUser = lib.mkForce "kettroni";
  services.getty.helpLine = lib.mkForce ''
    Command-line NixOS installer. Local console autologin: kettroni.
    Sudo is passwordless for this local live session only; root and nixos logins are locked.
    Finnish keyboard layout is active. Connect to the network with: nmtui
    Preview without preparing or writing a disk: sudo install-host --dry-run
    Guided whole-drive installation (erases the explicitly selected drive after confirmations): sudo install-host
    Read the guide: less /etc/installation.md
    The installed target is a full desktop system; this live installer is command-line only.
    The pre-erase target build needs network access and substantial available RAM.
    No personal files or credentials are included.
  '';

  users.mutableUsers = lib.mkForce true;
  users.users.kettroni = {
    isNormalUser = true;
    uid = 1000;
    extraGroups = [ "wheel" "networkmanager" ];
    initialHashedPassword = "";
  };
  users.users.root.hashedPassword = lib.mkForce "!";
  users.users.root.initialHashedPassword = lib.mkForce null;
  users.users.nixos.hashedPassword = lib.mkForce "!";
  users.users.nixos.initialHashedPassword = lib.mkForce null;

  security.sudo.enable = true;
  security.sudo.wheelNeedsPassword = lib.mkForce false;

  zramSwap.enable = true;

  # This is a RAM-backed upper bound, not reserved or supplied RAM; the
  # pre-erase target build still needs actual available memory.
  # Override the whole image filesystem map while preserving every other ISO mount;
  # the upstream outer override discards nested filesystem assignments.
  fileSystems = lib.mkForce (config.lib.isoFileSystems // {
    "/nix/.rw-store" = {
      fsType = "tmpfs";
      options = [ "mode=0755" "size=90%" ];
      neededForBoot = true;
    };
  });

  documentation.enable = lib.mkForce false;
  documentation.doc.enable = lib.mkForce false;
  documentation.man.enable = lib.mkForce false;
  documentation.info.enable = lib.mkForce false;
  documentation.nixos.enable = lib.mkForce false;

  environment.systemPackages = [ installerPackage pkgs.less ];
  environment.etc."nixos-install-media".text = "nixos installation media\n";
  environment.etc."installation.md".source = ../INSTALLATION.md;

  isoImage.edition = lib.mkForce "config-cli";
  isoImage.storeContents = [ installerPackage ];
  isoImage.squashfsCompression = "xz -Xdict-size 100%";

  system.installer.channel.enable = false;
  system.stateVersion = "24.05";
}
