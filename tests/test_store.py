import tempfile
import unittest
from pathlib import Path

from deck import store


def layout(*buttons):
    return {"pages": [{"name": "Main", "buttons": list(buttons)}]}


APP = {"id": "a1", "type": "app", "target": "org.gnome.Nautilus.desktop", "label": "Files"}


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_save_reload_backup(self):
        s = store.Store(self.dir)
        first = self.dir.joinpath("layout.json").read_text()
        self.assertEqual(s.save(layout(APP), 1), 2)
        again = store.Store(self.dir)
        self.assertEqual((again.rev, again.find("a1")["label"]), (2, "Files"))
        self.assertEqual(self.dir.joinpath("layout.backup.json").read_text(), first)

    def test_conflict_keeps_the_saved_layout(self):
        s = store.Store(self.dir)
        s.save(layout(APP), 1)
        with self.assertRaises(store.Conflict):
            s.save(layout(), 1)
        self.assertIsNotNone(s.find("a1"))

    def test_rejects_bad_buttons(self):
        for bad in (
            {"type": "command", "target": "rm"},
            {"type": "app", "target": "../../x.desktop"},
            {"type": "app", "target": "--help"},
            {"type": "url", "target": "file:///etc/passwd"},
            {"type": "url", "target": "javascript:alert(1)"},
            {"type": "path", "target": "relative"},
            {"type": "path", "target": "/a\nb"},
            {"type": "volume", "target": "11"},
            {"type": "app", "target": "a.desktop", "color": "red;"},
            "text",
        ):
            with self.subTest(bad), self.assertRaises(store.LayoutError):
                store.clean_layout(layout(bad))

    def test_rejects_bad_layouts(self):
        for bad in ([], {}, {"pages": []}, {"pages": [{}]}, layout(APP, APP), layout(*[None] * 16)):
            with self.subTest(bad), self.assertRaises(store.LayoutError):
                store.clean_layout(bad)

    def test_phone_cannot_add_websites_but_may_move_them(self):
        s = store.Store(self.dir)
        url = {"id": "u", "type": "url", "target": "https://example.org"}
        with self.assertRaises(store.LayoutError):
            s.save(layout(url), 1, from_phone=True)
        s.save(layout(url), 1)
        s.save(layout(None, url, APP), 2, from_phone=True)

    def test_default_only_uses_installed_apps(self):
        got = store.default_layout({"org.gnome.Nautilus.desktop"})
        apps = [b["target"] for b in store.buttons_of(got) if b["type"] == "app"]
        self.assertEqual(apps, ["org.gnome.Nautilus.desktop"])
