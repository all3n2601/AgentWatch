import unittest

from timeouts import timeout_seconds


class TimeoutTests(unittest.TestCase):
    def test_whole_seconds(self):
        self.assertEqual(timeout_seconds({"timeout_ms": 30000}), 30)

    def test_fraction_of_a_second_is_kept(self):
        self.assertEqual(timeout_seconds({"timeout_ms": 2500}), 2.5)

    def test_less_than_a_second(self):
        self.assertEqual(timeout_seconds({"timeout_ms": 750}), 0.75)
