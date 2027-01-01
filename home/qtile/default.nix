{ pkgs, ... }:

{
  systemd.user.services.polkit-gnome-authentication-agent = {
    Unit = {
      Description = "graphical Polkit authentication agent";
      PartOf = [ "graphical-session.target" ];
      After = [ "graphical-session-pre.target" ];
    };
    Service = {
      ExecStart = "${pkgs.polkit_gnome}/libexec/polkit-gnome-authentication-agent-1";
      Restart = "on-failure";
      RestartSec = 3;
    };
    Install.WantedBy = [ "graphical-session.target" ];
  };

  # Notifications provide feedback for the home-row modifier toggle.
  services.dunst.enable = true;

  home.file = {
    bg = {
      source = ./background.png;
      target = ".config/qtile/background.png";
    };
    qtile_config = {
      source = ./config.py;
      target = ".config/qtile/config.py";
    };
  };
}
