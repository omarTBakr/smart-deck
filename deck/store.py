"""A layout file: validation and atomic saves."""
import json
import os
import re
import secrets
import tempfile
import threading
from pathlib import Path

SLOTS = 15  # 3 columns x 5 rows
MAX_PAGES = 10
MEDIA = ("play-pause", "next", "previous")
VOLUME = ("up", "down", "mute")
TYPES = ("app", "url", "path", "media", "volume")
DESKTOP_ID = re.compile(r"[\w][\w .+@-]*\.desktop")
BUTTON_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


class LayoutError(ValueError):
    """The layout is not valid; the message is safe to show."""


class Conflict(Exception):
    """Somebody else saved first."""


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "nokia-deck"


def _text(value, name, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise LayoutError(f"{name} must be text of at most {limit} characters")
    return value


def clean_button(raw):
    if not isinstance(raw, dict):
        raise LayoutError("a button must be an object")
    kind, target = raw.get("type"), _text(raw.get("target", ""), "target", 2000)
    if kind not in TYPES:
        raise LayoutError("unknown button type")
    if any(ord(c) < 32 for c in target):
        raise LayoutError("target contains control characters")
    if kind == "app" and not DESKTOP_ID.fullmatch(target):
        raise LayoutError("not a valid application id")
    if kind == "url" and not re.match(r"https?://[^\s/]+", target, re.I):
        raise LayoutError("a website must start with http:// or https://")
    if kind == "path" and not target.startswith("/"):
        raise LayoutError("a file or folder needs its full path, starting with /")
    if kind == "media" and target not in MEDIA:
        raise LayoutError("unknown media action")
    if kind == "volume" and target not in VOLUME:
        raise LayoutError("unknown volume action")
    button_id = raw.get("id") or secrets.token_urlsafe(9)
    if not isinstance(button_id, str) or not BUTTON_ID.fullmatch(button_id):
        raise LayoutError("bad button id")
    color = raw.get("color") or ""
    if color and not (isinstance(color, str) and COLOR.fullmatch(color)):
        raise LayoutError("bad colour")
    return {
        "id": button_id,
        "type": kind,
        "target": target,
        "label": _text(raw.get("label", ""), "label", 40),
        "color": color,
        # "" = default, "app:<desktop id>" = that app's icon, else an emoji
        "icon": _text(raw.get("icon", ""), "icon", 200),
    }


def clean_layout(raw):
    pages = raw.get("pages") if isinstance(raw, dict) else None
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
        raise LayoutError(f"a layout needs 1 to {MAX_PAGES} pages")
    seen, out = set(), []
    for page in pages:
        slots = page.get("buttons") if isinstance(page, dict) else None
        if not isinstance(slots, list) or len(slots) > SLOTS:
            raise LayoutError(f"a page holds at most {SLOTS} buttons")
        buttons = [clean_button(b) if b else None for b in slots]
        for b in filter(None, buttons):
            if b["id"] in seen:
                raise LayoutError("two buttons share an id")
            seen.add(b["id"])
        buttons += [None] * (SLOTS - len(buttons))
        out.append({"name": _text(page.get("name", ""), "page name", 40), "buttons": buttons})
    return {"pages": out}


def buttons_of(layout):
    return [b for p in layout["pages"] for b in p["buttons"] if b]


def check_phone_edit(old, new):
    """The phone may add apps and controls, but not new websites or paths."""
    known = {(b["type"], b["target"]) for b in buttons_of(old)}
    for b in buttons_of(new):
        if b["type"] in ("url", "path") and (b["type"], b["target"]) not in known:
            raise LayoutError("websites and folders are added on the laptop")


def default_layout(installed):
    wanted = [
        (["org.mozilla.firefox.desktop"], "Firefox"),
        (["com.microsoft.VSCode.desktop", "code.desktop"], "VS Code"),
        (["com.mitchellh.ghostty.desktop", "org.gnome.Ptyxis.desktop"], "Terminal"),
        (["org.gnome.Nautilus.desktop"], "Files"),
        (["com.obsproject.Studio.desktop"], "OBS"),
        (["com.discordapp.Discord.desktop"], "Discord"),
        (["md.obsidian.Obsidian.desktop"], "Obsidian"),
        (["com.anthropic.Claude.desktop"], "Claude"),
    ]
    buttons = []
    for ids, label in wanted:
        found = next((i for i in ids if i in installed), None)
        if found:
            buttons.append({"type": "app", "target": found, "label": label})
    buttons += [None] * (9 - len(buttons))
    buttons += [
        {"type": "media", "target": "previous", "label": "Previous"},
        {"type": "media", "target": "play-pause", "label": "Play / Pause"},
        {"type": "media", "target": "next", "label": "Next"},
        {"type": "volume", "target": "down", "label": "Vol -"},
        {"type": "volume", "target": "mute", "label": "Mute"},
        {"type": "volume", "target": "up", "label": "Vol +"},
    ]
    return clean_layout({"pages": [{"name": "Main", "buttons": buttons}]})


def write_atomic(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


class Store:
    def __init__(self, directory, installed=()):
        self.dir = Path(directory)
        self.path = self.dir / "layout.json"
        self.lock = threading.Lock()
        if self.path.exists():
            data = json.loads(self.path.read_text())
            self.layout, self.rev = clean_layout(data), int(data.get("rev", 1))
        else:
            self.layout, self.rev = default_layout(set(installed)), 1
            self._write()

    def _write(self):
        write_atomic(self.path, json.dumps({"rev": self.rev, **self.layout}, indent=2))

    def get(self):
        with self.lock:
            return {"rev": self.rev, **self.layout}

    def save(self, raw, base_rev, from_phone=False):
        new = clean_layout(raw)
        with self.lock:
            if base_rev != self.rev:
                raise Conflict()
            if from_phone:
                check_phone_edit(self.layout, new)
            if self.path.exists():
                write_atomic(self.dir / "layout.backup.json", self.path.read_text())
            self.layout, self.rev = new, self.rev + 1
            self._write()
            return self.rev

    def find(self, button_id):
        with self.lock:
            return next((b for b in buttons_of(self.layout) if b["id"] == button_id), None)
