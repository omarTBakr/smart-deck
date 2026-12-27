"""Finds the phone over adb, builds the USB tunnel and opens the deck on it."""
import http.client
import json
import logging
import shlex
import subprocess
import time
import urllib.request
from pathlib import Path

from .phones import FIRST
from .store import write_atomic

ADB = "/usr/bin/adb"
CHROME = "com.android.chrome"
APP = "dev.nokiadeck.app"
log = logging.getLogger("nokia-deck")


class Phone:
    def __init__(self, directory, phones, port, deck=None):
        self.state_file = Path(directory) / "phone.json"
        self.phones, self.port, self.deck = phones, port, deck
        self.state = {"serial": ""}  # no USB phone chosen yet
        if self.state_file.exists():
            self.state.update(json.loads(self.state_file.read_text()))

    def adb(self, *args):
        result = subprocess.run(
            [ADB, "-s", self.state["serial"], *args], capture_output=True, text=True, timeout=60 if args[0] == "install" else 10
        )
        if result.returncode:
            raise OSError((result.stderr or result.stdout).strip()[:200])
        return result.stdout.strip()

    def choose(self):
        """Makes the only phone on USB the deck's USB phone, unless one is set already."""
        if self.state["serial"]:
            return
        out = subprocess.run([ADB, "devices"], capture_output=True, text=True, timeout=10).stdout
        found = [line.split()[0] for line in out.splitlines() if line.endswith("\tdevice")]
        if len(found) == 1:
            self.state["serial"] = found[0]
            write_atomic(self.state_file, json.dumps(self.state))

    def connected(self):
        if not self.state["serial"]:
            return False
        try:
            return self.adb("get-state") == "device"
        except (OSError, subprocess.SubprocessError):
            return False

    def tunnel(self):
        rule = f"tcp:{self.port}"
        if f"{rule} {rule}" not in self.adb("reverse", "--list"):
            self.adb("reverse", rule, rule)

    def keep_awake(self):
        if "stay_on_before" not in self.state:
            before = self.adb("shell", "settings get global stay_on_while_plugged_in")
            self.state["stay_on_before"] = before if before.isdigit() else "0"
            write_atomic(self.state_file, json.dumps(self.state))
        self.adb("shell", "svc power stayon usb")

    def restore(self):
        """Undo everything done to the phone."""
        if "stay_on_before" in self.state:
            value = int(self.state["stay_on_before"])
            self.adb("shell", f"settings put global stay_on_while_plugged_in {value}")
            del self.state["stay_on_before"]
            write_atomic(self.state_file, json.dumps(self.state))
        rule = f"tcp:{self.port}"
        if f"{rule} {rule}" in self.adb("reverse", "--list"):
            self.adb("reverse", "--remove", rule)

    def close_old_tabs(self):
        """Chrome opens a new tab each time, so close only the deck's own old ones."""
        local = self.adb("forward", "tcp:0", "localabstract:chrome_devtools_remote")
        try:
            base = f"http://127.0.0.1:{int(local)}/json"
            with urllib.request.urlopen(base, timeout=3) as reply:
                tabs = json.load(reply)
            for tab in tabs:
                if tab.get("type") == "page" and tab["url"].startswith(
                    f"http://localhost:{self.port}/"
                ):
                    urllib.request.urlopen(f"{base}/close/{tab['id']}", timeout=3).close()
        except (OSError, ValueError, http.client.HTTPException):
            pass  # Chrome is not running yet
        finally:
            self.adb("forward", "--remove", f"tcp:{int(local)}")

    def has_app(self):
        return f"package:{APP}\n" in self.adb("shell", "pm list packages " + APP) + "\n"

    def send_pairing(self, link):
        """Hands a pairing link to the app over USB; the app asks before it pairs."""
        self.adb("shell", f"am start -a android.intent.action.VIEW -p {APP} -d {shlex.quote(link)}")

    def open_deck(self):
        self.adb("shell", "input keyevent KEYCODE_WAKEUP")
        app = self.has_app()
        # Same as a swipe: with a PIN set, Android still asks for it.
        self.adb("shell", "wm dismiss-keyguard")
        if app:
            self.adb("shell", f"am start -n {APP}/.MainActivity")
            return
        self.close_old_tabs()
        url = f"http://localhost:{self.port}/#k={self.phones.get(FIRST)}"
        self.adb("shell", "am start -a android.intent.action.VIEW -p " + CHROME
                 + " -d " + shlex.quote(url))

    def page_is_live(self):
        return bool(self.deck) and self.deck.seen(FIRST) == "usb"

    def watch(self, stop):
        ready, checked = False, 0.0
        while not stop.is_set():
            try:
                if not self.connected():
                    if ready:
                        log.info("phone unplugged")
                    ready = False
                elif not ready:
                    self.tunnel()
                    self.keep_awake()
                    stop.wait(4)  # an already open page reconnects by itself
                    if self.phones.get(FIRST) and not self.page_is_live():
                        self.open_deck()
                    ready, checked = True, time.monotonic()
                    log.info("phone connected over USB")
                elif time.monotonic() - checked > 15:
                    self.tunnel()
                    checked = time.monotonic()
            except (OSError, subprocess.SubprocessError) as error:
                log.warning("phone: %s", error)
                ready = False
            stop.wait(3)
