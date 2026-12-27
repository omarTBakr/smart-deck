import subprocess
import tempfile
import unittest
from pathlib import Path

from deck.auth import signature
from deck.phones import mac

TOOLS = Path(__file__).resolve().parent.parent / "android/.tools"
JAVA = TOOLS / "jdk/bin/java"


@unittest.skipUnless((TOOLS / "out/test").exists(), "run android/build.sh first")
class AndroidTest(unittest.TestCase):
    """The app's own Java code against the laptop's Python code."""

    def java(self, *args):
        path = f"{TOOLS}/out/test:{TOOLS}/dl/zxing.jar"
        command = [JAVA, "-cp", path, "dev.nokiadeck.app.Check", *args]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()

    def test_same_request_signature(self):
        parts = ("ab" * 32, "PUT", "/api/layout", "1700000000000", "0123456789abcdef")
        body = '{"label":"Café ⏯"}'
        self.assertEqual(self.java("sign", *parts, body), signature(*parts, body.encode()))

    def test_same_pairing_proof(self):
        self.assertEqual(self.java("mac", "cd" * 16, "pair", "ef", "Téléphone 1"),
                         mac(bytes.fromhex("cd" * 16), "pair", "ef", "Téléphone 1"))

    def test_reads_a_pairing_code(self):
        link = "nokiadeck://pair?v=1&h=10.42.0.1,192.168.1.11&p=8770&s=" + "5e" * 16
        with tempfile.TemporaryDirectory() as tmp:
            image = f"{tmp}/qr.png"
            subprocess.run(["qrencode", "-s", "6", "-o", image], input=link.encode(), check=True)
            self.assertEqual(self.java("qr", image), link)
