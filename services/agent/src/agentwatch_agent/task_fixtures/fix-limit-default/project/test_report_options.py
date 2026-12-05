import unittest

from option_defaults import DEFAULTS
from report_options import parse_options


class ReportOptionTests(unittest.TestCase):
    def test_default_limit_without_arguments(self):
        self.assertEqual(parse_options([])["limit"], 50)

    def test_limit_argument_overrides_the_default(self):
        self.assertEqual(parse_options(["--limit=5"])["limit"], 5)

    def test_other_defaults_are_kept(self):
        options = parse_options(["--sort=count"])
        self.assertEqual((options["format"], options["sort"]), ("text", "count"))

    def test_unknown_option_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_options(["--color=red"])

    def test_defaults_are_not_modified(self):
        before = dict(DEFAULTS)
        parse_options(["--limit=5", "--sort=count"])
        self.assertEqual(DEFAULTS, before)
