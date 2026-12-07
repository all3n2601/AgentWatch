import unittest

from phones import normalize_phone


class PhoneTests(unittest.TestCase):
    def test_dashes_are_removed(self):
        self.assertEqual(normalize_phone("555-123-4567"), "5551234567")

    def test_dots_are_removed(self):
        self.assertEqual(normalize_phone("555.123.4567"), "5551234567")

    def test_spaces_and_brackets_are_removed_and_plus_is_kept(self):
        self.assertEqual(normalize_phone("+1 (555) 123-4567"), "+15551234567")
