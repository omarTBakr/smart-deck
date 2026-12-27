import unittest

from deck.apps import Apps


class AppsTest(unittest.TestCase):
    """Runs against the applications really installed here."""

    @classmethod
    def setUpClass(cls):
        cls.apps = Apps()

    def test_lists_files(self):
        found = {a["id"] for a in self.apps.list()}
        self.assertIn("org.gnome.Nautilus.desktop", found)

    def test_icons(self):
        kind, data = self.apps.icon("org.gnome.Nautilus.desktop")
        self.assertIn(kind, ("image/svg+xml", "image/png"))
        self.assertGreater(len(data), 100)
        have = sum(self.apps.icon(a["id"]) is not None for a in self.apps.list())
        self.assertGreater(have / len(self.apps.list()), 0.9)

    def test_unknown(self):
        self.assertIsNone(self.apps.info("no.such.desktop"))
        self.assertIsNone(self.apps.icon("no.such.desktop"))
