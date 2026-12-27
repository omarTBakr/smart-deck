import json
import tempfile
import unittest
from pathlib import Path

from deck.phones import CODE_SECONDS, FIRST, Pairing, PairingError, Phones, mac
from deck.store import LayoutError, Store

NONCE = "cd" * 16


class PhonesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_migrates_the_first_version(self):
        old = Store(self.dir)
        layout = old.get()
        layout["pages"][0]["name"] = "Mine"
        old.save(layout, 1)
        keys = {"phone": "11" * 32, "editor": "22" * 32}
        self.dir.joinpath("keys.json").write_text(json.dumps(keys))
        before = self.dir.joinpath("layout.json").read_text()
        phones = Phones(self.dir)
        self.assertEqual((phones.get(FIRST), phones.get("editor")), ("11" * 32, "22" * 32))
        self.assertEqual(phones.store(FIRST).get()["pages"][0]["name"], "Mine")
        self.assertEqual(self.dir.joinpath("layout.json").read_text(), before)

    def test_file_is_private_and_reloads(self):
        phones = Phones(self.dir)
        new = phones.add("  Pixel\n8 ", "33" * 32)
        self.assertEqual(self.dir.joinpath("phones.json").stat().st_mode & 0o777, 0o600)
        again = Phones(self.dir)
        self.assertEqual(again.list()[1], {"id": new, "name": "Pixel8"})
        self.assertEqual(again.get(new), "33" * 32)

    def test_remove_and_unknown(self):
        phones = Phones(self.dir)
        phones.remove(FIRST)
        self.assertIsNone(phones.get(FIRST))
        for call in (phones.store, phones.remove):
            with self.assertRaises(LayoutError):
                call(FIRST)
        phones.add("New", "44" * 32)  # works with no phone to copy from


class PairingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.time = 100.0
        self.phones = Phones(tmp.name)
        self.pairing = Pairing(self.phones, now=lambda: self.time)

    def begin(self, phone=None):
        code = self.pairing.start(["10.42.0.1"], 8770, phone)
        self.secret = bytes.fromhex(code["link"].rsplit("s=", 1)[1])
        return code["code"]

    def finish(self, code, nonce=NONCE, name="A"):
        return self.pairing.finish(code, nonce, name, mac(self.secret, "pair", nonce, name))

    def test_link(self):
        link = self.pairing.start(["10.42.0.1", "192.168.1.11"], 8770)["link"]
        self.assertRegex(link, r"^nokiadeck://pair\?v=1&h=10.42.0.1,192.168.1.11&p=8770&s=[0-9a-f]{32}$")

    def test_works_once_but_survives_a_lost_reply(self):
        code = self.begin()
        first = self.finish(code)
        self.assertEqual(self.finish(code), first)
        with self.assertRaises(PairingError):
            self.finish(code, nonce="ef" * 16)
        self.assertEqual(len(self.phones.list()), 2)

    def test_expires(self):
        code = self.begin()
        self.time += CODE_SECONDS + 1
        with self.assertRaises(PairingError):
            self.finish(code)
        self.assertEqual(self.pairing.status(code)["state"], "expired")

    def test_wrong_proof_changes_nothing(self):
        code = self.begin()
        with self.assertRaises(PairingError):
            self.pairing.finish(code, NONCE, "B", mac(self.secret, "pair", NONCE, "A"))
        self.assertEqual(self.pairing.status(code)["state"], "waiting")
        self.assertEqual(len(self.phones.list()), 1)

    def test_pair_again_keeps_the_phone(self):
        old = self.phones.get(FIRST)
        got = self.finish(self.begin(FIRST))
        self.assertEqual(got["id"], FIRST)
        self.assertNotEqual(self.phones.get(FIRST), old)
        self.assertEqual(len(self.phones.list()), 1)
