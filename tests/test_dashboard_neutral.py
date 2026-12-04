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

    def test_the_default_chart_colours_are_neutral_greys(self):
        self.assertNotIn("GRAPHITE", SRC.read_text(encoding="utf-8"))      # colours come from the theme now
        for key in ("chart1", "chart2"):
            with self.subTest(key=key):
                colour = theme.PALETTES["dark"][key]
                r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
                self.assertLessEqual(max(r, g, b) - min(r, g, b), 16)     # a grey, with at most a whisper of tint

    def test_the_emerald_chart_theme_puts_colour_in_the_charts(self):
        pal = theme.PALETTES["dark_emerald"]
        self.assertEqual(pal["chart1"], "#10b981")
        self.assertNotEqual(pal["chart1"], theme.PALETTES["dark"]["chart1"])
        self.assertIn("dark_emerald", theme.DARK_BASE)

    def test_dashboard_surfaces_use_the_theme_ink_colour(self):
        self.assertIn(".dashboard .card { background-color: alpha(@ink, 0.035); }", theme.RULES)


if __name__ == "__main__":
    unittest.main()
