"""Settings files with the wrong shape load as the defaults for that part, and never crash the app."""
from pathlib import Path
from unittest import mock

from mintcare import maintenance
from tests.helpers import TempDirTest


class LoadSettingsShape(TempDirTest):
    def load(self, text):
        path = Path(self.tmp) / "settings.json"
        path.write_text(text)
        with mock.patch.object(maintenance, "SETTINGS_FILE", path):
            return maintenance.load_settings()

    def test_maintenance_that_is_not_an_object_keeps_the_defaults(self):
        for value in ("null", "5", "true", '"weekly"'):
            s = self.load('{"maintenance": ' + value + ', "theme": "light"}')
            self.assertEqual(s["maintenance"]["frequency"], "weekly", value)
            self.assertEqual(s["theme"], "light")

    def test_a_file_that_is_not_an_object_gives_the_defaults(self):
        self.assertEqual(self.load("[1, 2]")["maintenance"]["frequency"], "weekly")

    def test_a_valid_maintenance_object_is_merged(self):
        self.assertEqual(self.load('{"maintenance": {"frequency": "daily"}}')["maintenance"]["frequency"], "daily")


if __name__ == "__main__":
    import unittest
    unittest.main()
