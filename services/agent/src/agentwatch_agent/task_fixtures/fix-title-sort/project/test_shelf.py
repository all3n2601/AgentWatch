import unittest

from shelf import sort_titles


class ShelfOrderTests(unittest.TestCase):
    def test_case_is_ignored(self):
        self.assertEqual(sort_titles(["banana", "Apple", "cherry"]), ["Apple", "banana", "cherry"])

    def test_letters_decide_not_length(self):
        self.assertEqual(sort_titles(["cherry", "Apple", "fig"]), ["Apple", "cherry", "fig"])

    def test_titles_keep_their_case(self):
        self.assertEqual(sort_titles(["Dune", "Emma"]), ["Dune", "Emma"])

    def test_titles_differing_only_in_case_keep_their_order(self):
        self.assertEqual(sort_titles(["dune", "Dune"]), ["dune", "Dune"])

    def test_empty_shelf(self):
        self.assertEqual(sort_titles([]), [])
