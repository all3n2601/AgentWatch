import unittest
from datetime import date

from festival import festival_days


class FestivalDaysTests(unittest.TestCase):
    def test_first_and_last_day_are_included(self):
        self.assertEqual(
            festival_days(date(2026, 7, 3), date(2026, 7, 5)),
            [date(2026, 7, 3), date(2026, 7, 4), date(2026, 7, 5)],
        )

    def test_one_day_festival(self):
        self.assertEqual(festival_days(date(2026, 7, 3), date(2026, 7, 3)), [date(2026, 7, 3)])

    def test_festival_across_a_month_end(self):
        days = festival_days(date(2026, 7, 30), date(2026, 8, 2))
        self.assertEqual((len(days), days[0], days[-1]), (4, date(2026, 7, 30), date(2026, 8, 2)))
