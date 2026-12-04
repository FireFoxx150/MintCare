import unittest

from mintcare import processes


class DesktopSession(unittest.TestCase):
    """Xfce and MATE session processes are protected from the memory-waste scan, like Cinnamon's."""

    def test_xfce_and_mate_session_processes_are_protected(self):
        for name in ("xfce4-panel", "xfwm4", "xfdesktop", "xfsettingsd", "xfconfd", "xfce4-session",
                     "mate-session", "mate-panel", "marco", "caja-desktop", "mate-settings-d"):
            with self.subTest(name=name):
                self.assertTrue(processes._session(name))

    def test_ordinary_programs_are_not_protected(self):
        for name in ("firefox", "mate-terminal", "gimp"):
            with self.subTest(name=name):
                self.assertFalse(processes._session(name))

    def test_xfce_and_mate_session_processes_have_a_plain_description(self):
        for name in ("xfce4-panel", "xfwm4", "xfdesktop", "xfce4-session", "mate-session", "mate-panel", "marco",
                     "caja-desktop"):
            with self.subTest(name=name):
                self.assertTrue(processes.KNOWN[name])


if __name__ == "__main__":
    unittest.main()
