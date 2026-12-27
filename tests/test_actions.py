import deck.apps  # noqa: F401  (selects the GTK versions)
import unittest
from unittest import mock

from deck import actions


class FakeApps:
    def __init__(self, info):
        self.value = info

    def info(self, _):
        return self.value


class ActionsTest(unittest.TestCase):
    def perform(self, kind, target, info=None):
        with mock.patch.object(actions, "run") as run:
            actions.perform({"type": kind, "target": target}, FakeApps(info))
        return run.call_args[0][0]

    def test_app_runs_in_its_own_scope(self):
        got = self.perform("app", "x.desktop", {"terminal": False, "command": "x %U"})
        self.assertEqual(got, [*actions.SCOPE, "/usr/bin/gtk-launch", "x.desktop"])

    def test_terminal_app_opens_in_ptyxis(self):
        got = self.perform("app", "h.desktop", {"terminal": True, "command": "nvim %F"})
        self.assertEqual(got[-4:], ["/usr/bin/ptyxis", "--new-window", "-x", "nvim"])

    def test_missing_app_and_path(self):
        with self.assertRaises(actions.ActionError):
            self.perform("app", "gone.desktop")
        with self.assertRaises(actions.ActionError):
            self.perform("path", "/no/such/place")

    def test_open_and_volume(self):
        self.assertEqual(self.perform("url", "https://a.b")[-2:], ["open", "https://a.b"])
        self.assertEqual(self.perform("path", "/tmp")[-1], "/tmp")
        self.assertIn("1.0", self.perform("volume", "up"))
        self.assertEqual(self.perform("volume", "mute")[-1], "toggle")

    def test_player_choice(self):
        self.assertIsNone(actions.choose_player([]))
        states = [("a", "Stopped"), ("b", "Paused"), ("c", "Playing")]
        self.assertEqual(actions.choose_player(states), "c")
        self.assertEqual(actions.choose_player(states[:2]), "b")

    def test_failed_launcher_is_reported(self):
        with self.assertRaises(actions.ActionError):
            actions.run(["/usr/bin/false"])
