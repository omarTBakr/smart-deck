"""Signed requests: the key itself never travels over the network."""
import hashlib
import hmac
import threading
import time

WINDOW_MS = 30_000


def signature(key, method, path, stamp, nonce, body):
    digest = hashlib.sha256(body).hexdigest()
    text = "\n".join((method, path, stamp, nonce, digest))
    return hmac.new(bytes.fromhex(key), text.encode(), hashlib.sha256).hexdigest()


class Verifier:
    def __init__(self, keys, now=lambda: int(time.time() * 1000)):
        self.keys, self.now = keys, now
        self.lock, self.nonces = threading.Lock(), {}
        # Used nonces are forgotten on restart, so older requests are refused.
        self.started = now()

    def check(self, client, method, path, stamp, nonce, sig, body):
        """Returns "" when accepted, otherwise the reason."""
        key = self.keys.get(client)
        if not key or not (8 <= len(nonce) <= 64) or not stamp.isascii() or not stamp.isdigit():
            return "signature"
        expected = signature(key, method, path, stamp, nonce, body)
        if not hmac.compare_digest(expected.encode(), sig.encode()):
            return "signature"
        now, sent = self.now(), int(stamp)
        if abs(now - sent) > WINDOW_MS or sent < self.started:
            return "clock"
        with self.lock:
            self.nonces = {n: t for n, t in self.nonces.items() if t > now - 2 * WINDOW_MS}
            if nonce in self.nonces:
                return "replay"
            self.nonces[nonce] = now
        return ""
