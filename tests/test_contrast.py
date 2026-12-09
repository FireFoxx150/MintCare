"""The grey secondary text meets the 4.5:1 contrast target on every surface it sits on."""
import unittest

from mintcare import theme


def _channel(c):
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_colour):
    h = hex_colour.lstrip("#")
    r, g, b = (_channel(int(h[i:i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class SecondaryTextContrast(unittest.TestCase):
    def test_grey_text_meets_4_5_to_1_on_every_surface(self):
        for name, palette in theme.PALETTES.items():
            if not all(k in palette for k in ("bg", "panel", "card", "slate4", "slate5")):
                continue
            for text in ("slate4", "slate5"):
                for surface in ("bg", "panel", "card"):
                    with self.subTest(palette=name, text=text, surface=surface):
                        self.assertGreaterEqual(_ratio(palette[text], palette[surface]), 4.5)


if __name__ == "__main__":
    unittest.main()
