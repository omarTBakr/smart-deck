import http.client
import json
import secrets
import tempfile
import threading
import time
import unittest

import deck.apps  # noqa: F401
from deck import actions
from deck.auth import WINDOW_MS, Verifier, signature
from deck.phones import FIRST, Phones, mac
from deck.server import Deck, Server


class FakeApps:
    def list(self):
        return [{"id": "x.desktop", "name": "X"}]

    def icon(self, i):
        return ("image/png", b"png") if i == "x.desktop" else None


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.phones = Phones(tmp.name)
        self.pressed, self.fail = [], False
        layout = self.phones.store(FIRST)
        layout.save({"pages": [{"name": "", "buttons": [
            {"id": "b", "type": "volume", "target": "up"}]}]}, 1)
        self.deck = Deck(self.phones, FakeApps(), self.perform, lambda: ["10.0.0.9"])
        self.server = Server(("127.0.0.1", 0), self.deck)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        time.sleep(0.002)

    def perform(self, button, _):
        if self.fail:
            raise actions.ActionError("nope")
        self.pressed.append(button["id"])

    def raw(self, method, path, body=b"", headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, body, {"Host": f"localhost:{self.port}", **(headers or {})})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data, r.headers

    def signed(self, method, path, body=b"", client="phone", key=None, stamp=None, nonce=None):
        stamp = str(stamp or int(time.time() * 1000))
        nonce = nonce or secrets.token_hex(8)
        sig = signature(key or self.phones.get(client) or "00" * 32, method, path, stamp, nonce, body)
        return {"X-Deck-Client": client, "X-Deck-Time": stamp, "X-Deck-Nonce": nonce,
                "X-Deck-Sig": sig}

    def call(self, method, path, data=None, client="phone", extra=None, **kw):
        body = json.dumps(data).encode() if data is not None else b""
        headers = {**self.signed(method, path, body, client, **kw), **(extra or {})}
        status, out, _ = self.raw(method, path, body, headers)
        return status, json.loads(out)

    def test_press_once_per_press_id(self):
        for _ in range(2):
            self.assertEqual(self.call("POST", "/api/press", {"id": "b", "press": "p"})[0], 200)
        self.assertEqual(self.pressed, ["b"])

    def test_failure_is_reported(self):
        self.fail = True
        got = self.call("POST", "/api/press", {"id": "b", "press": "p"})
        self.assertEqual(got, (422, {"error": "nope"}))

    def test_bad_signatures(self):
        body = {"id": "b", "press": "p"}
        self.assertEqual(self.raw("POST", "/api/press", b"{}")[0], 401)
        self.assertEqual(self.call("POST", "/api/press", body, key="00" * 32)[0], 401)
        old = int(time.time() * 1000) - WINDOW_MS - 1000
        self.assertEqual(self.call("POST", "/api/press", body, stamp=old)[1]["error"], "clock")
        headers = self.signed("POST", "/api/press", b"{}")
        self.assertEqual(self.raw("POST", "/api/press", b'{"id":"b"}', headers)[0], 401)
        self.assertEqual(self.pressed, [])

    def test_replay(self):
        raw = json.dumps({"id": "b", "press": "p"}).encode()
        headers = self.signed("POST", "/api/press", raw)
        self.assertEqual(self.raw("POST", "/api/press", raw, headers)[0], 200)
        self.assertEqual(self.raw("POST", "/api/press", raw, headers)[0], 401)

    def test_foreign_host_and_origin(self):
        self.assertEqual(self.raw("GET", "/", headers={"Host": f"evil.test:{self.port}"})[0], 403)
        bad = {"Origin": "https://evil.test"}
        self.assertEqual(self.call("GET", "/api/state", extra=bad)[0], 403)
        self.assertEqual(self.raw("OPTIONS", "/api/press", headers=bad)[0], 403)

    def test_wifi_preflight(self):
        origin = f"http://localhost:{self.port}"
        status, _, headers = self.raw("OPTIONS", "/api/press", headers={
            "Host": f"10.0.0.9:{self.port}", "Origin": origin})
        self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (204, origin))

    def test_layout_save_and_conflict(self):
        _, data = self.call("GET", "/api/layout")
        self.assertEqual(self.call("PUT", "/api/layout", data), (200, {"rev": 3}))
        self.assertEqual(self.call("PUT", "/api/layout", data)[0], 409)

    def test_phone_and_editor_rights(self):
        data = {"rev": 2, "pages": [{"buttons": [{"type": "url", "target": "https://a.b"}]}]}
        self.assertEqual(self.call("PUT", "/api/layout", data)[0], 422)
        self.assertEqual(self.call("PUT", "/api/layout?phone=phone", data, client="editor")[0], 200)

    def pair(self, link_secret, name="Second", nonce="ab" * 16):
        secret = bytes.fromhex(link_secret)
        body = {"code": mac(secret, "id")[:16], "nonce": nonce, "name": name,
                "proof": mac(secret, "pair", nonce, name)}
        status, out, _ = self.raw("POST", "/api/pair", json.dumps(body).encode())
        return status, json.loads(out)

    def test_second_phone_end_to_end(self):
        status, code = self.call("POST", "/api/phones/pair", {}, client="editor")
        self.assertEqual(status, 200)
        self.assertIn("<svg", code["qr"])
        secret = code["link"].rsplit("s=", 1)[1]
        status, got = self.pair(secret)
        self.assertEqual(status, 200)
        key = mac(bytes.fromhex(secret), "key", "ab" * 16, got["nonce"])
        self.assertEqual(self.phones.get(got["id"]), key)
        _, state = self.call("GET", "/api/pair?code=" + code["code"], client="editor")
        self.assertEqual(state, {"state": "paired", "phone": got["id"]})
        # its own layout, starting as a copy
        _, mine = self.call("GET", "/api/layout", client=got["id"])
        self.assertEqual(mine["pages"][0]["buttons"][0]["id"], "b")
        mine["pages"][0]["buttons"] = []
        self.assertEqual(self.call("PUT", "/api/layout", mine, client=got["id"])[0], 200)
        self.assertEqual(self.call("GET", "/api/layout")[1]["pages"][0]["buttons"][0]["id"], "b")
        # removed: refused at once, the first phone keeps working
        self.call("POST", "/api/phones/remove", {"phone": got["id"]}, client="editor")
        self.assertEqual(self.call("GET", "/api/state", client=got["id"], key=key)[0], 401)
        self.assertEqual(self.call("GET", "/api/state")[0], 200)

    def test_phones_cannot_manage_phones(self):
        for path in ("pair", "remove", "rename", "copy"):
            data = {"phone": FIRST, "name": "x", "from": FIRST}
            self.assertEqual(self.call("POST", "/api/phones/" + path, data)[0], 404)
        self.assertEqual(self.call("GET", "/api/phones")[0], 404)

    def test_wrong_code(self):
        self.assertEqual(self.pair("00" * 16)[0], 403)
        self.assertEqual(self.raw("POST", "/api/pair", b"[]")[0], 400)

    def test_malformed_requests(self):
        for data in ([], {}, {"rev": 2}, 5):
            self.assertIn(self.call("PUT", "/api/layout", data)[0], (400, 422))
        self.assertEqual(self.raw("GET", "/../deck/auth.py")[0], 404)
        self.assertEqual(self.call("GET", "/api/icon/none.desktop")[0], 404)

    def test_pages_are_served(self):
        for path in ("/", "/edit", "/common.js", "/sw.js"):
            self.assertEqual(self.raw("GET", path)[0], 200, path)


class RestartTest(unittest.TestCase):
    def test_requests_from_before_a_restart_are_refused(self):
        v = Verifier({"phone": "ab"}, now=lambda: 1_000_000)
        sig = signature("ab", "GET", "/", "999000", "n" * 8, b"")
        self.assertEqual(v.check("phone", "GET", "/", "999000", "n" * 8, sig, b""), "clock")
