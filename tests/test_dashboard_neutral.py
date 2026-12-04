import pathlib
import re
import unittest

from mintcare import theme

SRC = pathlib.Path(__file__).resolve().parent.parent / "mintcare" / "gui_dashboard.py"


class DashboardNeutral(unittest.TestCase):
    """The Dashboard is drawn in neutrals: emerald stays on the primary action, and charts carry the colour."""

    def test_no_accent_colours_in_the_dashboard(self):
        text = SRC.read_text(encoding="utf-8")
        for name in ("EMERALD", "BLUE", "ORANGE", "VIOLET"):
            with self.subTest(name=name):
                self.assertIsNone(re.search(rf"\b{name}\b", text))

    def test_the_two_series_colours_are_neutral_greys(self):
        colours = re.findall(r'^GRAPHITE(?:_SOFT)? = "(#[0-9a-fA-F]{6})"', SRC.read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(colours), 2)
        for colour in colours:
            r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
            self.assertLessEqual(max(r, g, b) - min(r, g, b), 16)     # a grey, with at most a whisper of tint

    def test_dashboard_surfaces_use_the_theme_ink_colour(self):
        self.assertIn(".dashboard .card { background-color: alpha(@ink, 0.035); }", theme.RULES)


if __name__ == "__main__":
    unittest.main()
