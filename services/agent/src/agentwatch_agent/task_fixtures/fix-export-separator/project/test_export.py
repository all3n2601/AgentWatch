import unittest

from export import export_line


class ExportLineTests(unittest.TestCase):
    def test_fields_are_joined_with_the_default_separator(self):
        self.assertEqual(export_line(["Mira", "Holt", "42"]), "Mira,Holt,42")

    def test_single_field_has_no_separator(self):
        self.assertEqual(export_line(["Mira"]), "Mira")

    def test_given_separator_overrides_the_default(self):
        self.assertEqual(export_line(["Mira", "Holt"], "/"), "Mira/Holt")
