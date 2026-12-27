"""The HTTP service that the phone page and the laptop editor talk to."""
import hashlib
import json
import logging
import signal
import socket
import subprocess
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import actions, store
from .auth import Verifier
from .phones import Pairing, PairingError, Phones

PORT = 8770
WEB = Path(__file__).resolve().parent.parent / "web"
APK = WEB.parent / "dist" / "nokia-deck.apk"
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json",
}
STATIC = {"/": "deck.html", "/edit": "edit.html"}
STATIC.update({"/" + p.name: p.name for p in WEB.glob("*") if p.suffix in MIME})
# Changes when the page files change, which makes an open deck reload itself.
BUILD = hashlib.sha256(
    b"".join(p.read_bytes() for p in sorted(WEB.glob("*")) if p.suffix in MIME)
).hexdigest()[:12]
CSP = (
    "default-src 'self'; img-src 'self' blob:; connect-src 'self' http:; "
    "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
)
VIRTUAL = ("lo", "docker", "br-", "veth", "virbr", "tun", "tap")
log = logging.getLogger("nokia-deck")


def qr_svg(text):
    """The text goes through stdin, so a pairing secret is not in the process list."""
    command = ["/usr/bin/qrencode", "-t", "SVG", "-m", "2", "-o", "-"]
    try:
        return subprocess.run(
            command, input=text.encode(), capture_output=True, timeout=5, check=True
        ).stdout.decode()
    except (OSError, subprocess.SubprocessError) as error:
        raise actions.ActionError("qrencode is needed to show the QR code") from error


def lan_addresses():
    """IPv4 addresses the phone could reach over Wi-Fi."""
    try:
        out = subprocess.run(
            ["/usr/sbin/ip", "-j", "-4", "addr"], capture_output=True, timeout=3, check=True
        ).stdout
        links = json.loads(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    return [
        a["local"]
        for link in links
        if not link.get("ifname", "lo").startswith(VIRTUAL)
        for a in link.get("addr_info", [])
        if a.get("local")
    ]


class Deck:
    """Everything the request handler needs."""

    def __init__(self, phones, apps, perform=actions.perform, addresses=lan_addresses):
        self.phones, self.apps, self.verifier = phones, apps, Verifier(phones)
        self.pairing = Pairing(phones)
        self.perform, self._addresses = perform, addresses
        self.lock = threading.Lock()
        self.presses = OrderedDict()
        self.last_seen = {}  # phone id -> ("usb" / "wifi", monotonic time)
        self._cached = (float("-inf"), [])

    def addresses(self):
        when, value = self._cached
        if time.monotonic() - when > 5:
            value = self._addresses()
            self._cached = (time.monotonic(), value)
        return value

    def seen(self, phone_id):
        via, when = self.last_seen.get(phone_id, ("", float("-inf")))
        return via if time.monotonic() - when < 6 else ""

    def press(self, phone_id, button_id, press_id):
        with self.lock:  # a retry over the other connection must not press twice
            if press_id in self.presses:
                return
            self.presses[press_id] = True
            while len(self.presses) > 200:
                self.presses.popitem(last=False)
        button = self.phones.store(phone_id).find(button_id)
        if not button:
            raise actions.ActionError("This button no longer exists")
        started = time.monotonic()
        self.perform(button, self.apps)
        log.info(
            "pressed %s %s in %d ms",
            button["type"],
            button["target"] if button["type"] != "url" else "(website)",
            (time.monotonic() - started) * 1000,
        )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    disable_nagle_algorithm = True
    MAX_BODY = 512_000

    def log_message(self, *args):
        pass

    @property
    def deck(self):
        return self.server.deck

    def local_origins(self):
        port = self.server.server_address[1]
        return {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}

    def reply(self, code, body=b"", kind="application/json", extra=()):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        origin = self.headers.get("Origin")
        if origin in self.local_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """Refuse other websites, and DNS names pointed at this machine."""
        port = self.server.server_address[1]
        hosts = {"localhost", "127.0.0.1", *self.deck.addresses()}
        if self.headers.get("Host") not in {f"{h}:{port}" for h in hosts}:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in self.local_origins()

    def handle_request(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= self.MAX_BODY or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return self.reply(413, {"error": "too large"})
        body = self.rfile.read(length)
        if not self.allowed():
            return self.reply(403, {"error": "forbidden"})
        path = urlsplit(self.path).path
        if self.command == "OPTIONS":
            return self.reply(204, extra=(
                ("Access-Control-Allow-Methods", "GET, POST, PUT"),
                ("Access-Control-Allow-Headers",
                 "content-type, x-deck-client, x-deck-time, x-deck-nonce, x-deck-sig"),
                ("Access-Control-Allow-Private-Network", "true"),
                ("Access-Control-Max-Age", "600"),
            ))
        if not path.startswith("/api/"):
            return self.static(path)
        if (self.command, path) == ("POST", "/api/pair"):
            return self.pair(body)
        header = lambda name: self.headers.get("X-Deck-" + name, "")  # noqa: E731
        client = header("Client")
        problem = self.deck.verifier.check(
            client, self.command, self.path, header("Time"), header("Nonce"), header("Sig"), body
        )
        if problem:
            return self.reply(401, {"error": problem, "now": int(time.time() * 1000)})
        if client != "editor":
            via = "usb" if self.client_address[0] == "127.0.0.1" else "wifi"
            self.deck.last_seen[client] = (via, time.monotonic())
        try:
            if client == "editor" and self.editor_api(path, body):
                return
            self.api(path, client, body)
        except (store.LayoutError, actions.ActionError, PairingError) as error:
            self.reply(422, {"error": str(error)})
        except store.Conflict:
            self.reply(409, {"error": "The layout changed on the other device"})
        except (ValueError, KeyError, TypeError, AttributeError):
            self.reply(400, {"error": "bad request"})

    do_GET = do_POST = do_PUT = do_OPTIONS = handle_request

    def pair(self, body):
        """Not signed: a new phone has no key yet, it proves it saw the QR code."""
        try:
            data = json.loads(body)
            reply = self.deck.pairing.finish(
                *(str(data[k]) for k in ("code", "nonce", "name", "proof"))
            )
        except PairingError as error:
            return self.reply(403, {"error": str(error)})
        except (ValueError, KeyError, TypeError):
            return self.reply(400, {"error": "bad request"})
        log.info("paired a phone")
        self.reply(200, {**reply, "laptop": socket.gethostname()})

    def static(self, path):
        if self.command == "GET" and path == "/nokia-deck.apk" and APK.exists():
            return self.reply(200, APK.read_bytes(), "application/vnd.android.package-archive", (
                ("Content-Disposition", 'attachment; filename="nokia-deck.apk"'),
            ))
        name = STATIC.get(path)
        if self.command != "GET" or not name:
            return self.reply(404, {"error": "not found"})
        file = WEB / name
        self.reply(200, file.read_bytes(), MIME[file.suffix], (
            ("Content-Security-Policy", CSP), ("Referrer-Policy", "no-referrer"),
        ))

    def editor_api(self, path, body):
        """What only the laptop may do. False when the route is not one of these."""
        deck, phones, route = self.deck, self.deck.phones, (self.command, path)
        port = self.server.server_address[1]
        if route == ("GET", "/api/phones"):
            self.reply(200, {"phones": [{**p, "via": deck.seen(p["id"])} for p in phones.list()]})
        elif route == ("GET", "/api/pair"):
            query = parse_qs(urlsplit(self.path).query)
            self.reply(200, deck.pairing.status(query["code"][0]))
        elif self.command == "POST" and path.startswith("/api/phones/"):
            data = json.loads(body)
            what = path.rsplit("/", 1)[1]
            if what == "pair":
                addresses = deck.addresses()
                # The laptop's own hotspot is the address a new phone can most likely reach.
                addresses = sorted(addresses, key=lambda a: not a.startswith("10.42."))
                code = deck.pairing.start(addresses, port, data.get("phone"))
                install = f"http://{addresses[0]}:{port}/nokia-deck.apk" if addresses else ""
                self.reply(200, {
                    **code, "qr": qr_svg(code["link"]), "install": install if APK.exists() else "",
                    "installQr": qr_svg(install) if install and APK.exists() else "",
                })
                return True
            if what == "rename":
                phones.rename(data["phone"], data["name"])
            elif what == "remove":
                phones.remove(data["phone"])
            elif what == "copy":
                phones.copy(data["from"], data["phone"])
            else:
                return False
            self.reply(200, {"ok": True})
        else:
            return False
        return True

    def api(self, path, client, body):
        deck, route = self.deck, (self.command, path)
        data = json.loads(body) if self.command in ("PUT", "POST") else None
        phone = client
        if client == "editor":  # the editor says which phone it means
            query = parse_qs(urlsplit(self.path).query)
            phone = query.get("phone", [None])[0]
        if route == ("GET", "/api/state"):
            port = self.server.server_address[1]
            self.reply(200, {
                "rev": deck.phones.store(phone).get()["rev"],
                "build": BUILD,
                "addresses": [f"http://{a}:{port}" for a in deck.addresses()],
            })
        elif route == ("GET", "/api/layout"):
            self.reply(200, deck.phones.store(phone).get())
        elif route == ("GET", "/api/apps"):
            self.reply(200, {"apps": deck.apps.list()})
        elif self.command == "GET" and path.startswith("/api/icon/"):
            icon = deck.apps.icon(unquote(path[len("/api/icon/"):]))
            if icon:
                self.reply(200, icon[1], icon[0])
            else:
                self.reply(404, {"error": "no icon"})
        elif route == ("PUT", "/api/layout"):
            rev = deck.phones.store(phone).save(data, data["rev"], from_phone=client != "editor")
            self.reply(200, {"rev": rev})
        elif route == ("POST", "/api/press"):
            deck.press(phone, str(data["id"]), str(data["press"]))
            self.reply(200, {"ok": True})
        else:
            self.reply(404, {"error": "not found"})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, deck):
        self.deck = deck
        super().__init__(address, Handler)

    def handle_error(self, request, client_address):
        log.debug("connection from %s dropped", client_address, exc_info=True)


def main():
    from .apps import Apps
    from .phone import Phone

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    directory = store.config_dir()
    apps = Apps()
    phones = Phones(directory, [a["id"] for a in apps.list()])
    deck = Deck(phones, apps)
    server = Server(("0.0.0.0", PORT), deck)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=Phone(directory, phones, PORT, deck).watch,
                     args=(stop,), daemon=True).start()
    log.info("listening on port %d (%s)", PORT, socket.gethostname())
    stop.wait()
    server.shutdown()


if __name__ == "__main__":
    main()
