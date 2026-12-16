import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mintcare import maintenance, space

UUID = "8e615b7c-f153-4e26-8ed9-b54f8df56e6b"


class TimeshiftReady(unittest.TestCase):
    """Snapshots are only offered when the configured backup drive is plugged in."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.by_uuid = Path(self.tmp.name)
        patches = [
            mock.patch.object(maintenance, "BY_UUID", self.by_uuid),
            mock.patch.object(maintenance.shutil, "which", return_value="/usr/bin/timeshift"),
            mock.patch.object(space, "_ts_config", return_value={"backup_device_uuid": UUID}),
            mock.patch.object(space, "timeshift_free", return_value=None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_ready_when_the_backup_drive_is_connected(self):
        (self.by_uuid / UUID).touch()
        self.assertEqual(maintenance.timeshift_ready(), (True, ""))

    def test_not_ready_when_the_backup_drive_is_missing(self):
        ready, why = maintenance.timeshift_ready()
        self.assertFalse(ready)
        self.assertIn("isn't connected", why)

    def test_not_ready_when_no_backup_drive_is_configured(self):
        with mock.patch.object(space, "_ts_config", return_value={}):
            ready, why = maintenance.timeshift_ready()
        self.assertFalse(ready)
        self.assertIn("no backup drive", why)

    def test_not_ready_when_the_backup_drive_is_nearly_full(self):
        (self.by_uuid / UUID).touch()
        with mock.patch.object(space, "timeshift_free", return_value=1 << 30):
            ready, why = maintenance.timeshift_ready()
        self.assertFalse(ready)
        self.assertIn("1.0 GB free", why)

    def test_ready_when_free_space_is_exactly_the_minimum(self):
        (self.by_uuid / UUID).touch()
        with mock.patch.object(space, "timeshift_free", return_value=maintenance.MIN_FREE_SNAPSHOT):
            self.assertEqual(maintenance.timeshift_ready(), (True, ""))


if __name__ == "__main__":
    unittest.main()
