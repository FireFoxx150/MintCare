"""Desktop detection from XDG_CURRENT_DESKTOP: no real environment is read."""
import unittest

from mintcare import desktop


class Current(unittest.TestCase):
    def test_known_desktops_are_recognised(self):
        self.assertEqual(desktop.current({"XDG_CURRENT_DESKTOP": "X-Cinnamon"}), "cinnamon")
        self.assertEqual(desktop.current({"XDG_CURRENT_DESKTOP": "MATE"}), "mate")
        self.assertEqual(desktop.current({"XDG_CURRENT_DESKTOP": "XFCE"}), "xfce")

    def test_anything_else_is_other(self):
        self.assertEqual(desktop.current({}), "other")
        self.assertEqual(desktop.current({"XDG_CURRENT_DESKTOP": "KDE"}), "other")

    def test_only_the_desktops_with_a_known_lock_setting_are_read(self):
        self.assertNotIn("xfce", desktop.SCREEN_LOCK)


if __name__ == "__main__":
    unittest.main()
