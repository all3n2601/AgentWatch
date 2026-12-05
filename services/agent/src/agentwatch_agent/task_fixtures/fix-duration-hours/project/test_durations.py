import unittest

from durations import parse_duration


class DurationTests(unittest.TestCase):
    def test_seconds(self):
        self.assertEqual(parse_duration("90s"), 90)

    def test_minutes(self):
        self.assertEqual(parse_duration("5m"), 300)

    def test_hours(self):
        self.assertEqual(parse_duration("2h"), 7200)

    def test_days_are_rejected(self):
        with self.assertRaises(ValueError):
            parse_duration("1d")

    def test_missing_count_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_duration("m")
