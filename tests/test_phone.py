import tempfile
import unittest
from unittest import mock

from deck.phone import Phone


class ChooseTest(unittest.TestCase):
    def choose(self, listing, serial=""):
        with tempfile.TemporaryDirectory() as tmp:
            phone = Phone(tmp, None, 1)
            phone.state["serial"] = serial
            with mock.patch("deck.phone.subprocess.run") as run:
                run.return_value.stdout = "List of devices attached\n" + listing
                phone.choose()
            return phone.state["serial"]

    def test_only_one_ready_phone_is_taken(self):
        self.assertEqual(self.choose("A1\tdevice\n"), "A1")
        self.assertEqual(self.choose("A1\tdevice\nB2\tdevice\n"), "")
        self.assertEqual(self.choose("A1\tunauthorized\n"), "")
        self.assertEqual(self.choose("A1\tdevice\n", serial="Z9"), "Z9")

    def test_no_phone_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(Phone(tmp, None, 1).connected())
