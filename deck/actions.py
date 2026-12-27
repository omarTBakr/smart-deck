"""What a button does on the laptop."""
import os
import re
import subprocess

from gi.repository import Gio, GLib

# A scope of its own keeps an opened app alive when the deck service restarts.
SCOPE = ["/usr/bin/systemd-run", "--user", "--scope", "--collect", "--quiet", "--"]
SINK = "@DEFAULT_AUDIO_SINK@"
MPRIS = "org.mpris.MediaPlayer2."
MEDIA_METHODS = {"play-pause": "PlayPause", "next": "Next", "previous": "Previous"}


class ActionError(Exception):
    """The action failed; the message is safe to show on the phone."""


def app_command(desktop_id, info):
    if info["terminal"]:
        command = re.sub(r"\s*%[a-zA-Z]", "", info["command"]).strip()
        return [*SCOPE, "/usr/bin/ptyxis", "--new-window", "-x", command]
    return [*SCOPE, "/usr/bin/gtk-launch", desktop_id]


def open_command(target):
    return [*SCOPE, "/usr/bin/gio", "open", target]


def volume_command(what):
    if what == "mute":
        return ["/usr/bin/wpctl", "set-mute", SINK, "toggle"]
    step = "5%+" if what == "up" else "5%-"
    return ["/usr/bin/wpctl", "set-volume", "-l", "1.0", SINK, step]


def run(command, wait=4):
    """Launchers exit at once; one still running after `wait` has its app open."""
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=os.path.expanduser("~"),
        start_new_session=True,
    )
    try:
        code = process.wait(wait)
    except subprocess.TimeoutExpired:
        return
    if code:
        raise ActionError("The laptop could not open it")


def choose_player(states):
    """states: [(bus name, status)]. Prefer what is playing, then what is paused."""
    order = {"Playing": 0, "Paused": 1}
    return min(states, key=lambda s: order.get(s[1], 2))[0] if states else None


def media(what):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def call(name, path, iface, method, args=None):
        return bus.call_sync(name, path, iface, method, args, None, 0, 1000, None).unpack()

    try:
        names = call(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames"
        )[0]
        states = []
        for name in (n for n in names if n.startswith(MPRIS)):
            try:
                args = GLib.Variant("(ss)", (MPRIS + "Player", "PlaybackStatus"))
                status = call(
                    name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get", args
                )[0]
            except GLib.Error:
                continue
            states.append((name, status))
        player = choose_player(states)
        if not player:
            raise ActionError("Nothing is playing")
        call(player, "/org/mpris/MediaPlayer2", MPRIS + "Player", MEDIA_METHODS[what])
    except GLib.Error as error:
        raise ActionError("The player did not respond") from error


def perform(button, apps):
    kind, target = button["type"], button["target"]
    if kind == "app":
        info = apps.info(target)
        if info is None:
            raise ActionError("This app is not installed")
        run(app_command(target, info))
    elif kind == "url":
        run(open_command(target))
    elif kind == "path":
        if not os.path.exists(target):
            raise ActionError("This file or folder no longer exists")
        run(open_command(target))
    elif kind == "volume":
        run(volume_command(target))
    elif kind == "media":
        media(target)
