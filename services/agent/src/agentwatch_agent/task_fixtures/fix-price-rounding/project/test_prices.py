import unittest

from prices import format_price


class PriceLabelTests(unittest.TestCase):
    def test_label_always_shows_two_decimals(self):
        self.assertEqual(format_price("12.5"), "12.50 EUR")

    def test_amount_below_half_a_cent_rounds_down(self):
        self.assertEqual(format_price("1.234"), "1.23 EUR")

    def test_amount_of_exactly_half_a_cent_rounds_up(self):
        self.assertEqual(format_price("0.125"), "0.13 EUR")

    def test_amount_above_half_a_cent_rounds_up(self):
        self.assertEqual(format_price("2.678"), "2.68 EUR")
