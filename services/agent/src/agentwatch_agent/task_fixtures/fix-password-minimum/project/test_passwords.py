import unittest

from passwords import is_long_enough


class PasswordLengthTests(unittest.TestCase):
    def test_password_of_exactly_the_minimum_is_accepted(self):
        self.assertTrue(is_long_enough("k" * 12))

    def test_longer_password_is_accepted(self):
        self.assertTrue(is_long_enough("k" * 40))

    def test_shorter_password_is_refused(self):
        self.assertFalse(is_long_enough("k" * 11))

    def test_empty_password_is_refused(self):
        self.assertFalse(is_long_enough(""))
