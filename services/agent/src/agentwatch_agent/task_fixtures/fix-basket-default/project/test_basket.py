import unittest

from basket import add_item


class AddItemTests(unittest.TestCase):
    def test_each_call_without_a_basket_starts_a_new_one(self):
        add_item("apple")
        self.assertEqual(add_item("pear"), ["pear"])

    def test_given_basket_is_changed_in_place(self):
        basket = ["milk"]
        self.assertIs(add_item("eggs", basket), basket)
        self.assertEqual(basket, ["milk", "eggs"])

    def test_given_empty_basket_is_changed_in_place(self):
        basket = []
        self.assertIs(add_item("bread", basket), basket)
        self.assertEqual(basket, ["bread"])
