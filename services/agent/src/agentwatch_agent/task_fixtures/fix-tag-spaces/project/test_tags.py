import unittest

from tags import normalize_tag


class TagTests(unittest.TestCase):
    def test_tag_is_lowercase(self):
        self.assertEqual(normalize_tag("Dessert"), "dessert")

    def test_spaces_at_the_ends_are_removed(self):
        self.assertEqual(normalize_tag("  dessert "), "dessert")

    def test_run_of_inner_spaces_becomes_one_space(self):
        self.assertEqual(normalize_tag("green   tea"), "green tea")

    def test_words_stay_separated(self):
        self.assertEqual(normalize_tag("  Green Tea "), "green tea")
