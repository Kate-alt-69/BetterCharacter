import unittest

from pathlib import Path


class CliContractTests(unittest.TestCase):
    def test_ui_registry_lists_all_requested_entry_points(self):
        source = (Path(__file__).parents[1] / "src" / "ui_mode.rs").read_text(encoding="utf-8")
        for mode in ('"stage"', '"painting"', '"garments"', '"states"', '"post-edit"'):
            self.assertIn(mode, source)

    def test_cli_supports_both_ui_argument_forms(self):
        source = (Path(__file__).parents[1] / "src" / "cli.rs").read_text(encoding="utf-8")
        self.assertIn('if arg == "--ui"', source)
        self.assertIn('strip_prefix("--ui=")', source)


if __name__ == "__main__":
    unittest.main()
