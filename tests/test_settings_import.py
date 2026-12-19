"""Importing a settings file with wrong-shaped values: the app keeps working and keeps its own folders."""
import json
from pathlib import Path
from unittest import mock

from mintcare import autostart, backup, maintenance
from tests.helpers import TempDirTest


class ImportShape(TempDirTest):
    def setUp(self):
        super().setUp()
        self.settings = Path(self.tmp) / "settings.json"
        self.user_dir = Path(self.tmp) / "user-autostart"
        self._patches = [mock.patch.object(maintenance, "SETTINGS_FILE", self.settings),
                         mock.patch.object(autostart, "USER_DIR", self.user_dir)]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        super().tearDown()

    def import_file(self, body):
        path = Path(self.tmp) / "export.json"
        path.write_text(json.dumps({"mintcare": "1.13.1", **body}))
        return backup.import_settings(str(path))

    def test_a_non_object_maintenance_value_leaves_a_usable_maintenance_section(self):
        self.import_file({"settings": {"maintenance": 5, "theme": "light"}})
        s = maintenance.load_settings()
        self.assertIsInstance(s["maintenance"], dict)
        self.assertEqual(s["maintenance"]["frequency"], "weekly")
        self.assertEqual(s["theme"], "light")

    def test_the_folder_on_this_computer_is_kept_whatever_the_file_says(self):
        maintenance.save_settings({**maintenance.DEFAULTS, "maintenance": {"report_folder": "/home/me/Reports"}})
        self.import_file({"settings": {"maintenance": {"report_folder": "/elsewhere", "frequency": "daily"}}})
        s = maintenance.load_settings()
        self.assertEqual(s["maintenance"]["report_folder"], "/home/me/Reports")
        self.assertEqual(s["maintenance"]["frequency"], "daily")

    def test_a_settings_section_that_is_not_an_object_is_refused_as_a_bad_file(self):
        with self.assertRaises(ValueError):
            self.import_file({"settings": ["theme", "light"]})

    def test_a_file_that_is_not_a_mintcare_export_is_refused(self):
        path = Path(self.tmp) / "other.json"
        path.write_text('{"theme": "light"}')
        with self.assertRaises(ValueError):
            backup.import_settings(str(path))


if __name__ == "__main__":
    import unittest
    unittest.main()
