"""The paired phones, their keys and layouts, and the pairing of new ones."""
import hashlib
import hmac
import json
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

from .store import LayoutError, Store, write_atomic

FIRST = "phone"  # the phone the deck was first made for; it is also reached over USB
CODE_SECONDS = 120
MAX_PHONES = 20


class PairingError(Exception):
    """Pairing was refused; the message is safe to show."""


def mac(secret, *parts):
    return hmac.new(secret, "\n".join(parts).encode(), hashlib.sha256).hexdigest()


def clean_name(name):
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name)).strip()[:40]
    return name or "Phone"


class Phones:
    """Saved in phones.json. `get` gives the verifier a client's key."""

    def __init__(self, directory, installed=()):
        self.dir = Path(directory)
        self.path = self.dir / "phones.json"
        self.installed = installed
        self.lock = threading.RLock()
        self.stores = {}
        if self.path.exists():
            self.data = json.loads(self.path.read_text())
        else:
            self.data = self._migrate()
            self._save()

    def _migrate(self):
        """Take over the single phone of the first version; its files stay in place."""
        old = self.dir / "keys.json"
        keys = json.loads(old.read_text()) if old.exists() else {}
        layout, target = self.dir / "layout.json", self._layout_dir(FIRST) / "layout.json"
        if layout.exists() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(layout, target)
        return {
            "editor": keys.get("editor") or secrets.token_hex(32),
            "phones": [
                {"id": FIRST, "name": "First phone", "key": keys.get("phone") or secrets.token_hex(32)}
            ],
        }

    def _layout_dir(self, phone_id):
        return self.dir / "layouts" / phone_id

    def _save(self):
        write_atomic(self.path, json.dumps(self.data, indent=2))

    def _find(self, phone_id):
        return next((p for p in self.data["phones"] if p["id"] == phone_id), None)

    def get(self, client):
        with self.lock:
            if client == "editor":
                return self.data["editor"]
            phone = self._find(client)
            return phone and phone["key"]

    def list(self):
        with self.lock:
            return [{"id": p["id"], "name": p["name"]} for p in self.data["phones"]]

    def need(self, phone_id):
        phone = self._find(phone_id)
        if not phone:
            raise LayoutError("This phone is no longer paired")
        return phone

    def store(self, phone_id):
        with self.lock:
            self.need(phone_id)
            if phone_id not in self.stores:
                self.stores[phone_id] = Store(self._layout_dir(phone_id), self.installed)
            return self.stores[phone_id]

    def add(self, name, key):
        with self.lock:
            if len(self.data["phones"]) >= MAX_PHONES:
                raise PairingError("Too many phones are paired")
            phone_id = "p" + secrets.token_hex(6)
            first = self.data["phones"][0]["id"] if self.data["phones"] else None
            self.data["phones"].append({"id": phone_id, "name": clean_name(name), "key": key})
            if first:
                self.copy(first, phone_id)
            self._save()
            return phone_id

    def set_key(self, phone_id, key):
        with self.lock:
            self.need(phone_id)["key"] = key
            self._save()

    def rename(self, phone_id, name):
        with self.lock:
            self.need(phone_id)["name"] = clean_name(name)
            self._save()

    def remove(self, phone_id):
        """Access ends at once. The layout file stays, in case this was a mistake."""
        with self.lock:
            self.data["phones"].remove(self.need(phone_id))
            self.stores.pop(phone_id, None)
            self._save()

    def copy(self, source, target):
        with self.lock:
            layout, into = self.store(source).get(), self.store(target)
            return into.save(layout, into.get()["rev"])

    def new_keys(self):
        with self.lock:
            self.data["editor"] = secrets.token_hex(32)
            for phone in self.data["phones"]:
                phone["key"] = secrets.token_hex(32)
            self._save()


class Pairing:
    """One-time codes. The code's secret is only ever in the QR code: both sides
    prove they know it and derive the phone's key from it."""

    def __init__(self, phones, now=time.monotonic):
        self.phones, self.now = phones, now
        self.lock, self.codes = threading.Lock(), {}

    def start(self, addresses, port, phone_id=None):
        """phone_id pairs an existing phone again and keeps its layout."""
        if phone_id:
            self.phones.need(phone_id)
        secret = secrets.token_bytes(16)
        code_id = mac(secret, "id")[:16]
        with self.lock:
            self._expire()
            self.codes[code_id] = {
                "secret": secret, "until": self.now() + CODE_SECONDS, "phone": phone_id, "used": None,
            }
        link = "nokiadeck://pair?" + urlencode(
            {"v": 1, "h": ",".join(addresses), "p": port, "s": secret.hex()}, safe=","
        )
        return {"code": code_id, "link": link, "seconds": CODE_SECONDS}

    def _expire(self):
        self.codes = {i: c for i, c in self.codes.items() if c["until"] > self.now()}

    def status(self, code_id):
        with self.lock:
            self._expire()
            code = self.codes.get(code_id)
            if not code:
                return {"state": "expired"}
            if code["used"]:
                return {"state": "paired", "phone": code["used"][1]["id"]}
            return {"state": "waiting"}

    def finish(self, code_id, nonce, name, proof):
        if not re.fullmatch(r"[0-9a-f]{32}", nonce):
            raise PairingError("Bad pairing request")
        with self.lock:
            self._expire()
            code = self.codes.get(code_id)
            good = code and hmac.compare_digest(
                mac(code["secret"], "pair", nonce, name).encode(), proof.encode()
            )
            if not good:
                raise PairingError("This code is not valid any more. Show a new one on the laptop")
            if code["used"]:
                if code["used"][0] == nonce:  # the reply got lost: same phone asks again
                    return code["used"][1]
                raise PairingError("This code was already used. Show a new one on the laptop")
            mine = secrets.token_hex(16)
            key = mac(code["secret"], "key", nonce, mine)
            phone_id = code["phone"]
            if phone_id:
                self.phones.set_key(phone_id, key)
            else:
                phone_id = self.phones.add(name, key)
            reply = {"id": phone_id, "nonce": mine,
                     "proof": mac(code["secret"], "paired", nonce, mine, phone_id)}
            code["used"] = (nonce, reply)
            return reply
