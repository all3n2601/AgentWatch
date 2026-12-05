import unittest

from pages import page

ITEMS = list(range(25))


class PageTests(unittest.TestCase):
    def test_first_page_starts_at_the_first_item(self):
        self.assertEqual(page(ITEMS, 1, 10), list(range(10)))

    def test_last_page_holds_the_remaining_items(self):
        self.assertEqual(page(ITEMS, 3, 10), [20, 21, 22, 23, 24])

    def test_page_after_the_last_is_empty(self):
        self.assertEqual(page(ITEMS, 4, 10), [])

    def test_page_number_must_be_positive(self):
        with self.assertRaises(ValueError):
            page(ITEMS, 0, 10)
