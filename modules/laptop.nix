{ lib, ... }:

{
  imports = [ ./workstation.nix ];
  workstation.laptop = true;
  services.libinput.enable = true;
}
