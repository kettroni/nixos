# Copyright (c) 2010 Aldo Cortesi
# Copyright (c) 2010, 2014 dequis
# Copyright (c) 2012 Randall Ma
# Copyright (c) 2012-2014 Tycho Andersen
# Copyright (c) 2012 Craig Barnes
# Copyright (c) 2013 horsik
# Copyright (c) 2013 Tao Sauvage
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from libqtile import bar, hook, layout, qtile, widget
from libqtile.config import Click, Drag, Group, Key, Match, Screen, EzKey
from libqtile.lazy import lazy
from libqtile.utils import guess_terminal

mod = "mod4"
terminal = "alacritty"


def workspace_screen(qtile, name):
    if len(qtile.screens) < 2:
        return qtile.current_screen
    if name in ("1", "2"):
        return max(qtile.screens, key=lambda screen: screen.x)
    if name in ("3", "4"):
        return min(qtile.screens, key=lambda screen: screen.x)
    return qtile.current_screen


def focus_workspace(qtile, name):
    screen = workspace_screen(qtile, name)
    qtile.groups_map[name].toscreen(screen.index, toggle=False)
    qtile.focus_screen(screen.index)


def move_to_workspace(qtile, name):
    if qtile.current_window is not None:
        qtile.current_window.togroup(name, switch_group=False)
        focus_workspace(qtile, name)


def focus_or_launch_pulsemixer(qtile):
    """Focus the mixer window, or launch it with a distinctive window class."""
    for group in qtile.groups:
        for window in group.windows:
            if "qtile-pulsemixer" in (window.get_wm_class() or ()):
                if group.name in ("1", "2", "3", "4") or group.screen is None:
                    focus_workspace(qtile, group.name)
                else:
                    qtile.focus_screen(group.screen.index)
                window.minimized = False
                group.focus(window, warp=True)
                return
    qtile.spawn([
        terminal,
        "--class",
        "qtile-pulsemixer",
        "--title",
        "pulsemixer",
        "-e",
        "pulsemixer",
    ])


keys = [
    # https://docs.qtile.org/en/latest/manual/config/lazy.html

    # window functions
    EzKey("M-h", lazy.layout.next(), desc="Move window focus to other window"),
    EzKey("M-<Return>", lazy.spawn(terminal), desc="Launch terminal"),
    EzKey("M-p", lazy.function(focus_or_launch_pulsemixer), desc="Open or focus pulsemixer"),
    EzKey("M-<tab>", lazy.next_layout(), desc="Toggle between layouts"),
    EzKey("M-w", lazy.window.kill(), desc="Kill focused window"),
    EzKey("M-m", lazy.window.toggle_fullscreen(), desc="Toggle fullscreen on the focused window"),
    EzKey("M-t", lazy.window.toggle_floating(), desc="Toggle floating on the focused window"),

    # qtile
    EzKey("M-q", lazy.spawn("homerow-modifiers-toggle")),
    EzKey("M-C-r", lazy.reload_config(), desc="Reload the config"),
    EzKey("M-C-q", lazy.shutdown(), desc="Shutdown Qtile"),

    # Programs
    EzKey("M-r", lazy.spawncmd(), desc="Spawn a command using a prompt widget"),
    EzKey("M-u", lazy.spawn("emacs")),
    EzKey("M-s", lazy.spawn("alacritty -e sw"), desc="Validate and switch configuration."),
    EzKey("M-i", lazy.spawn("chromium"), desc="Open chromium"),

    # Audio
    Key([], "XF86AudioLowerVolume", lazy.spawn("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-")),
    Key([], "XF86AudioRaiseVolume", lazy.spawn("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+")),
    Key([], "XF86AudioMute", lazy.spawn("wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle")),

    # Brightness
    Key([], "XF86MonBrightnessUp", lazy.spawn("brightnessctl set +10%")),
    Key([], "XF86MonBrightnessDown", lazy.spawn("brightnessctl set 10%-")),
]

groups = [Group(i) for i in "123456789"]

for i in groups:
    keys.extend(
        [
            # Super + group number = switch to group
            Key(
                [mod],
                i.name,
                lazy.function(focus_workspace, i.name),
                desc="Switch to group {}".format(i.name),
            ),
            # Super + Shift + group number = move focused window to group
            Key(
                [mod, "shift"],
                i.name,
                lazy.function(move_to_workspace, i.name),
                desc="Move focused window to group {}".format(i.name),
            ),
        ]
    )


for g, k in [('1', 'j'),
             ('2', 'k'),
             ('3', 'l'),
             ('4', '<comma>')]:
    keys.extend(
        [
            EzKey("M-" + k, lazy.function(focus_workspace, g),
                  desc="Switch to group {}".format(g)),
            EzKey("M-S-" + k, lazy.function(move_to_workspace, g),
                  desc="Move focused window to group {}".format(g)),
        ])


layouts = [
    layout.Columns(border_focus_stack=["#d75f5f", "#8f3d3d"], border_width=4),
    layout.Max(),
    # Try more layouts by unleashing below layouts.
    # layout.Stack(num_stacks=2),
    # layout.Bsp(),
    # layout.Matrix(),
    # layout.MonadTall(),
    # layout.MonadWide(),
    # layout.RatioTile(),
    # layout.Tile(),
    # layout.TreeTab(),
    # layout.VerticalTile(),
    # layout.Zoomy(),
]

widget_defaults = dict(
    font="sans",
    fontsize=12,
    padding=3,
)
extension_defaults = widget_defaults.copy()


def make_screen():
    return Screen(
        wallpaper="/home/kettroni/.config/qtile/background.png",
        wallpaper_mode="stretch",
        bottom=bar.Bar(
            [
                #widget.CurrentLayout(),
                widget.GroupBox(
                    highlight_method="text", hide_unused=True,
                    disable_drag=True, use_mouse_wheel=False,
                ),
                widget.Prompt(),
                widget.WindowName(),
                #widget.Chord(
                #    chords_colors={
                #        "launch": ("#ff0000", "#ffffff"),
                #    },
                #    name_transform=lambda name: name.upper(),
                #),
                #widget.TextBox("default config", name="default"),
                #widget.TextBox("Press &lt;M-r&gt; to spawn", foreground="#d75f5f"),
                # NB Systray is incompatible with Wayland, consider using StatusNotifier instead
                # widget.StatusNotifier(),
                #widget.Systray(),
                #widget.Sep(),
                widget.Sep(),
                widget.Clock(format="%H:%M"), #widget.Clock(format="%H:%M %a %d-%m-%Y"),
                widget.Sep(),
                widget.Battery(format="{percent:2.0%}"),
            ],
            24,
        ),
    )


screens = [make_screen(), make_screen()]


@hook.subscribe.startup_complete
@hook.subscribe.screens_reconfigured
def configure_workspace_screens():
    # X must arrange outputs with the main monitor on the right; this does not activate outputs.
    if len(qtile.screens) < 2:
        for screen in qtile.screens:
            if screen.bottom is None:
                continue
            for item in screen.bottom.widgets:
                if isinstance(item, widget.GroupBox):
                    item.visible_groups = None
                    item.bar.draw()
        return

    main = workspace_screen(qtile, "1")
    secondary = workspace_screen(qtile, "3")
    if main.group is None or main.group.name not in ("1", "2"):
        qtile.groups_map["1"].toscreen(main.index, toggle=False)
    if secondary.group is None or secondary.group.name not in ("3", "4"):
        qtile.groups_map["3"].toscreen(secondary.index, toggle=False)

    for screen in qtile.screens:
        if screen.bottom is None:
            continue
        visible_groups = (
            ["1", "2", "5", "6", "7", "8", "9"] if screen is main
            else ["3", "4"] if screen is secondary
            else None
        )
        for item in screen.bottom.widgets:
            if isinstance(item, widget.GroupBox):
                item.visible_groups = visible_groups
                item.bar.draw()

# Drag floating layouts.
mouse = [
    Drag([mod], "Button1", lazy.window.set_position_floating(), start=lazy.window.get_position()),
    Drag([mod], "Button3", lazy.window.set_size_floating(), start=lazy.window.get_size()),
    Click([mod], "Button2", lazy.window.bring_to_front()),
]

dgroups_key_binder = None
dgroups_app_rules = []  # type: list
follow_mouse_focus = False
bring_front_click = False
floats_kept_above = True
cursor_warp = False
floating_layout = layout.Floating(
    float_rules=[
        # Run the utility of `xprop` to see the wm class and name of an X client.
        *layout.Floating.default_float_rules,
        Match(wm_class="confirmreset"),  # gitk
        Match(wm_class="makebranch"),  # gitk
        Match(wm_class="maketag"),  # gitk
        Match(wm_class="ssh-askpass"),  # ssh-askpass
        Match(title="branchdialog"),  # gitk
        Match(title="pinentry"),  # GPG key password entry
    ]
)
auto_fullscreen = True
focus_on_window_activation = "smart"
reconfigure_screens = True

# If things like steam games want to auto-minimize themselves when losing
# focus, should we respect this or not?
auto_minimize = True

# When using the Wayland backend, this can be used to configure input devices.
wl_input_rules = None
