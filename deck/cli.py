"""The nokia-deck command."""
import argparse
import http.client
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

from . import store
from .auth import signature
from .phone import Phone
from .phones import FIRST, Phones
from .server import PORT, lan_addresses

ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home()
UNIT = HOME / ".config/systemd/user/nokia-deck.service"
ENTRY = HOME / ".local/share/applications/nokia-deck.desktop"
LINK = HOME / ".local/bin/nokia-deck"

UNIT_TEXT = f"""[Unit]
Description=Nokia Deck (phone as a stream deck)
After=graphical-session.target
PartOf=graphical-session.target

[Service]
WorkingDirectory={ROOT}
ExecStart=/usr/bin/python3 -m deck.server
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target
"""
ENTRY_TEXT = f"""[Desktop Entry]
Type=Application
Name=Nokia Deck editor
Comment=Change the buttons on the phone
Exec="{ROOT}/bin/nokia-deck" edit
Icon={ROOT}/web/icon.svg
Categories=Utility;
"""


def systemctl(*args, check=True):
    return subprocess.run(["/usr/bin/systemctl", "--user", *args], check=check).returncode


def phone():
    directory = store.config_dir()
    return Phone(directory, Phones(directory), PORT)


def ask(method, path, data=None):
    """Talks to the running service, which owns the phone list."""
    body = json.dumps(data).encode() if data is not None else b""
    stamp, nonce = str(int(time.time() * 1000)), secrets.token_hex(12)
    key = Phones(store.config_dir()).get("editor")
    headers = {"X-Deck-Client": "editor", "X-Deck-Time": stamp, "X-Deck-Nonce": nonce,
               "X-Deck-Sig": signature(key, method, path, stamp, nonce, body)}
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    try:
        connection.request(method, path, body, headers)
        reply = connection.getresponse()
        answer = json.loads(reply.read())
    except OSError:
        sys.exit("The service is not running. Start it with: nokia-deck install")
    if reply.status != 200:
        sys.exit(answer.get("error", "Error"))
    return answer


def install():
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    UNIT.write_text(UNIT_TEXT)
    ENTRY.parent.mkdir(parents=True, exist_ok=True)
    ENTRY.write_text(ENTRY_TEXT)
    LINK.parent.mkdir(parents=True, exist_ok=True)
    if LINK.is_symlink():
        LINK.unlink()
    if LINK.exists():
        sys.exit(f"{LINK} exists and is not ours; nothing was started")
    LINK.symlink_to(ROOT / "bin/nokia-deck")
    systemctl("daemon-reload")
    systemctl("enable", "nokia-deck.service")
    systemctl("restart", "nokia-deck.service")
    print("Installed. The deck opens on the phone within a few seconds.")


def uninstall():
    systemctl("disable", "--now", "nokia-deck.service", check=False)
    p = phone()
    if p.connected():
        p.restore()
        print("The phone's screen setting was restored.")
    elif "stay_on_before" in p.state:
        print("Phone not connected: plug it in and run uninstall again to restore its screen setting.")
    UNIT.unlink(missing_ok=True)
    ENTRY.unlink(missing_ok=True)
    if LINK.is_symlink():
        LINK.unlink()
    systemctl("daemon-reload")
    print(f"Removed. Your buttons are still in {store.config_dir()}")


def edit(extra=""):
    key = Phones(store.config_dir()).get("editor")
    url = f"http://127.0.0.1:{PORT}/edit#k={key}{extra}"
    subprocess.run(["/usr/bin/gio", "open", url], check=True)


def pair():
    edit("&add=1")


def phones():
    for p in ask("GET", "/api/phones")["phones"]:
        print(f"{p['id']:14} {p['name']:30} {p['via'] or 'not connected'}")


def remove_phone(phone_id):
    ask("POST", "/api/phones/remove", {"phone": phone_id})
    print("Removed. That phone can no longer press anything.")


def pair_usb():
    """Pairs the app on the USB phone again, keeping its buttons."""
    p = phone()
    if not p.connected():
        sys.exit("The USB phone is not connected")
    if not p.has_app():
        sys.exit("The app is not installed on it: nokia-deck install-app")
    p.tunnel()
    p.send_pairing(ask("POST", "/api/phones/pair", {"phone": FIRST})["link"])
    print("Tap Pair on the phone.")


def build_app():
    subprocess.run([ROOT / "android/build.sh"], check=True)


def install_app():
    p = phone()
    p.choose()
    if not p.connected():
        sys.exit("The USB phone is not connected")
    print(p.adb("install", "-r", str(ROOT / "dist/nokia-deck.apk")))
    if systemctl("is-active", "--quiet", "nokia-deck.service", check=False) == 0:
        systemctl("restart", "nokia-deck.service")


def status():
    code = systemctl("is-active", "--quiet", "nokia-deck.service", check=False)
    print("Service:  ", "running" if code == 0 else "stopped")
    print("Phone USB:", "connected" if phone().connected() else "not connected")
    print("Wi-Fi:    ", ", ".join(lan_addresses()) or "no network")


def reset_pairing():
    systemctl("stop", "nokia-deck.service", check=False)
    Phones(store.config_dir()).new_keys()
    systemctl("start", "nokia-deck.service")
    print("New keys made. Every phone must be paired again; their buttons are kept.")
    print("USB phone: nokia-deck pair-usb. Others: Pair again in the editor.")


def main():
    commands = {
        "edit": (edit, "open the button editor"),
        "status": (status, "show the service and phone state"),
        "install": (install, "start the deck now and at every login"),
        "uninstall": (uninstall, "remove the service and restore the phone"),
        "pair": (pair, "show the QR codes that add a phone"),
        "phones": (phones, "list the paired phones"),
        "remove-phone": (remove_phone, "end a phone's access"),
        "pair-usb": (pair_usb, "pair the app on the USB phone again"),
        "build-app": (build_app, "build the Android app"),
        "install-app": (install_app, "install the built app on the USB phone"),
        "reset-pairing": (reset_pairing, "make new keys for every phone"),
    }
    parser = argparse.ArgumentParser(prog="nokia-deck")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (_, text) in commands.items():
        command = sub.add_parser(name, help=text)
        if name == "remove-phone":
            command.add_argument("id", help="as shown by: nokia-deck phones")
    args = parser.parse_args()
    run = commands[args.command][0]
    run(args.id) if args.command == "remove-phone" else run()


if __name__ == "__main__":
    main()
