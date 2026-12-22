"""Backup records and paths: what a snapshot says it holds, where restores go, one backup per drive at a time,
and a backup drive that sits inside a folder being backed up is refused. Nothing here runs rsync."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mintcare import backup


class Containment(unittest.TestCase):
    def test_a_sibling_with_a_shared_prefix_is_not_inside(self):
        self.assertFalse(backup._within("/home/matthew2/x", "/home/matthew"))
        self.assertTrue(backup._within("/home/matthew/x", "/home/matthew"))
        self.assertTrue(backup._within("/home/matthew", "/home/matthew"))


class Origins(unittest.TestCase):
    def test_the_snapshot_record_wins_over_the_folders_chosen_now(self):
        sources = {"Docs": "/home/u/Docs"}
        self.assertEqual(backup._origin("Docs/a.txt", ["/home/u/Music"], sources), "/home/u/Docs/a.txt")

    def test_a_path_the_record_does_not_cover_is_refused_not_sent_home(self):
        with self.assertRaises(ValueError):
            backup._origin("Pictures/x.jpg", [], {"Docs": "/home/u/Docs"})

    def test_older_snapshots_without_a_record_use_the_folders_chosen_now(self):
        with mock.patch.object(backup, "HOME", Path("/home/u")):
            self.assertEqual(backup._origin("Docs/a", ["/home/u/Docs"]), "/home/u/Docs/a")

    def test_a_folder_outside_home_keeps_its_full_path(self):
        with mock.patch.object(backup, "HOME", Path("/home/u")):
            self.assertEqual(backup._origin("mnt/data/a", ["/mnt/data"]), "/mnt/data/a")


class Lock(unittest.TestCase):
    def test_a_second_backup_to_the_same_drive_is_refused_until_the_first_ends(self):
        with tempfile.TemporaryDirectory() as d:
            with backup._backup_lock(Path(d)) as first:
                with backup._backup_lock(Path(d)) as second:
                    self.assertTrue(first)
                    self.assertFalse(second)
            with backup._backup_lock(Path(d)) as again:
                self.assertTrue(again)


class DestinationInsideSource(unittest.TestCase):
    def test_a_drive_inside_a_folder_being_backed_up_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, "Docs")
            dest = src / "drive"
            dest.mkdir(parents=True)
            result = backup.run_backup({"dest": str(dest), "folders": [str(src)], "excludes": []})
            self.assertFalse(result["ok"])
            self.assertIn("inside", result["error"])


if __name__ == "__main__":
    unittest.main()
