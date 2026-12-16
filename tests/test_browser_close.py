"""Closing an open browser before its cache is cleaned: only the browser behind a browser-<id> item, asked to quit."""
import unittest

from mintcare import cleaner


class BrowserClose(unittest.TestCase):
    def test_a_browser_item_maps_to_its_browser(self):
        self.assertEqual(cleaner.browser_of("browser-firefox")[1], "Firefox")
        self.assertIsNone(cleaner.browser_of("thumbs"))

    def test_the_close_step_asks_each_process_to_quit_as_the_user(self):
        script = cleaner.close_browser_script(["firefox", "firefox-bin"])
        self.assertIn('pkill -TERM -x -u "$(id -u)" firefox;', script)
        self.assertIn('pkill -TERM -x -u "$(id -u)" firefox-bin;', script)
        self.assertNotIn("-9", script)


if __name__ == "__main__":
    unittest.main()
