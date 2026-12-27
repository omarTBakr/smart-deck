"""Installed applications and their icons."""
import os
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GioUnix", "2.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GioUnix, GLib, Gtk  # noqa: E402

TYPES = {".svg": "image/svg+xml", ".png": "image/png"}


class Apps:
    """GTK objects are not thread safe, so every call holds one lock."""

    TTL = 30

    def __init__(self):
        self.lock = threading.Lock()
        self.theme = Gtk.IconTheme.new()  # needs no display
        self.theme.set_theme_name("Adwaita")
        dirs = [GLib.get_user_data_dir(), *GLib.get_system_data_dirs()]
        self.theme.set_search_path(
            [os.path.join(d, "icons") for d in dirs] + [os.path.join(d, "pixmaps") for d in dirs]
        )
        self.cache, self.when, self.icons = [], 0.0, {}

    def list(self):
        with self.lock:
            if not self.cache or time.monotonic() - self.when > self.TTL:
                found = {
                    a.get_id(): a.get_display_name()
                    for a in Gio.AppInfo.get_all()
                    if a.should_show() and a.get_id()
                }
                self.cache = [
                    {"id": i, "name": n}
                    for i, n in sorted(found.items(), key=lambda x: x[1].casefold())
                ]
                self.when = time.monotonic()
                self.icons.clear()
            return self.cache

    def info(self, desktop_id):
        with self.lock:
            try:
                app = GioUnix.DesktopAppInfo.new(desktop_id)
            except TypeError:  # PyGObject raises this when the id is unknown
                return None
            if app is None:
                return None
            return {
                "terminal": app.get_boolean("Terminal"),
                "command": app.get_commandline() or "",
            }

    def icon(self, desktop_id):
        """(content type, bytes) or None."""
        with self.lock:
            if desktop_id not in self.icons:
                self.icons[desktop_id] = self._load(desktop_id)
            return self.icons[desktop_id]

    def _load(self, desktop_id):
        try:
            app = GioUnix.DesktopAppInfo.new(desktop_id)
        except TypeError:
            return None
        gicon = app.get_icon() if app else None
        if gicon is None:
            return None
        if isinstance(gicon, Gio.FileIcon):
            path = gicon.get_file().get_path()
        else:
            found = self.theme.lookup_by_gicon(gicon, 192, 1, Gtk.TextDirection.NONE, 0)
            file = found.get_file()
            path = file.get_path() if file else None
        if not path or not os.path.isfile(path):
            return None
        kind = TYPES.get(Path(path).suffix.lower())
        try:
            if kind and os.path.getsize(path) < 300_000:
                return kind, Path(path).read_bytes()
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(path, 192, 192)
            ok, data = pixbuf.save_to_bufferv("png", [], [])
            return ("image/png", bytes(data)) if ok else None
        except (GLib.Error, OSError):
            return None
