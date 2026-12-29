{ config, lib, pkgs, ... }:
let
  service = "kmonad-myKMonadOutput.service";
  pathUnit = "kmonad-myKMonadOutput.path";
  toggle = pkgs.writeShellApplication {
    name = "homerow-modifiers-toggle";
    runtimeInputs = [ pkgs.coreutils pkgs.libnotify pkgs.systemd pkgs.util-linux ];
    text = ''
      notify() {
        notify-send --app-name='Home-row modifiers' --expire-time=3000 'Home-row modifiers' "$1" || printf '%s\n' "$1" >&2
      }

      if [ "$#" -ne 0 ]; then
        printf '%s\n' 'This command accepts no arguments.' >&2
        exit 2
      fi

      # Serialize repeated hotkey presses for this user.
      exec 9>"''${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/homerow-modifiers-toggle.lock"
      flock -n 9 || exit 0

      if systemctl is-active --quiet "${service}" || systemctl is-active --quiet "${pathUnit}"; then
        action=stop
      else
        action=start
      fi

      # The path unit can restart KMonad, so control it with the service.
      if ! /run/wrappers/bin/sudo -n ${pkgs.systemd}/bin/systemctl "$action" "${pathUnit}" "${service}"; then
        notify 'Toggle failed; check the KMonad service status.'
        exit 1
      fi

      if [ "$action" = start ]; then
        if ! systemctl is-active --quiet "${service}"; then
          notify 'KMonad did not start; check that the keyboard is connected.'
          exit 1
        fi
        notify 'ON — home-row modifiers enabled.'
      else
        notify 'OFF — gaming mode (normal keyboard input).'
      fi
    '';
  };
in {
  config = lib.mkIf (config.services.kmonad.enable && builtins.hasAttr "myKMonadOutput" config.services.kmonad.keyboards) {
    environment.systemPackages = [ toggle ];
    # Permit only these two exact systemctl actions as root, without a password.
    security.sudo.extraRules = [
      {
        users = [ "kettroni" ];
        runAs = "root";
        commands = map (action: {
          command = "${pkgs.systemd}/bin/systemctl ${action} ${pathUnit} ${service}";
          options = [ "NOPASSWD" ];
        }) [ "start" "stop" ];
      }
    ];
  };
}
