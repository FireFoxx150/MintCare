"""Backup records and paths: what a snapshot says it holds, where restores go, one backup per drive at a time,
and a backup drive that sits inside a folder being backed up is refused. Only RealCopies runs rsync, between temporary folders."""
import errno
import itertools
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mintcare import backup, checks, maintenance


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

    def test_a_drive_without_locks_can_still_be_backed_up_to(self):
        for code, answer in ((errno.EOPNOTSUPP, None), (errno.ENOLCK, None), (errno.EWOULDBLOCK, False),
                             (errno.EACCES, False)):
            with tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(backup.fcntl, "flock", side_effect=OSError(code, "x")), \
                    backup._backup_lock(Path(d)) as free:
                self.assertIs(free, answer, errno.errorcode[code])


@unittest.skipUnless(shutil.which("rsync"), "rsync needed")
class RealCopies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.dest, state = (Path(tmp.name, n) for n in ("home", "dest", "state"))
        for d in (self.home / "Docs", self.dest, state):
            d.mkdir(parents=True)
        names = (f"2001-01-01_00-{i:02d}" for i in itertools.count())         # one name per run, even in one minute
        real = backup.time.strftime
        for patch in (mock.patch.object(backup, "HOME", self.home), mock.patch.object(maintenance, "STATE", state),
                      mock.patch.object(backup, "check_destination", lambda _d: []),
                      mock.patch.object(backup.time, "strftime",
                                        lambda f, *a: next(names) if f == "%Y-%m-%d_%H-%M" else real(f, *a))):
            patch.start()
            self.addCleanup(patch.stop)

    def back_up(self, folder, keep=2):
        return backup.run_backup({"dest": str(self.dest), "folders": [str(folder)], "excludes": [], "keep": keep})

    def test_a_whole_home_backup_restores_one_file_and_everything(self):
        note = self.home / "note.txt"
        note.write_text("v1")
        snap = self.back_up(self.home)["snapshot"]
        copy = next(Path(snap).rglob("note.txt"))
        for pick in (str(copy), snap):
            note.write_text("changed")
            self.assertTrue(all(ok for _p, ok, _m in backup.restore(snap, [pick], [str(self.home)])), pick)
            self.assertEqual(note.read_text(), "v1")

    @unittest.skipIf(os.geteuid() == 0, "root can read every file")
    def test_incomplete_copies_share_files_and_are_pruned(self):
        (self.home / "Docs" / "big.bin").write_bytes(b"x" * 100_000)
        locked = self.home / "Docs" / "locked"
        locked.write_text("x")
        locked.chmod(0)
        for _ in range(4):
            self.assertFalse(self.back_up(self.home / "Docs")["ok"])
        kept = backup.incomplete(self.dest)
        self.assertEqual([p.name for p in kept], ["2001-01-01_00-03.incomplete", "2001-01-01_00-02.incomplete"])
        self.assertTrue(os.path.samefile(*(p / "Docs" / "big.bin" for p in kept)))

    @unittest.skipIf(os.geteuid() == 0, "root can read every file")
    def test_an_incomplete_copy_goes_once_every_complete_backup_is_newer(self):
        locked = self.home / "Docs" / "locked"
        locked.write_text("x")
        locked.chmod(0)
        self.back_up(self.home / "Docs")
        locked.chmod(0o600)
        self.assertTrue(self.back_up(self.home / "Docs")["ok"])
        self.assertEqual(backup.incomplete(self.dest), [])

    def test_the_health_check_warns_about_an_incomplete_backup(self):
        import time
        cfg = {"dest": str(self.dest), "frequency": "daily"}
        for error, level in (("1 file could not be copied", checks.WARN), (None, checks.OK)):
            last = {"ok": not error, "ts": time.time()} | ({"error": error} if error else {})
            with mock.patch.object(backup, "config", return_value=cfg), \
                    mock.patch.object(backup, "last_backup", return_value=last), \
                    mock.patch.object(backup, "timer_next", return_value="tomorrow"):
                self.assertEqual(checks.c_backup().status, level)

    def leftovers(self):
        root = backup.root(self.dest)
        for name in ("2000-01-01_00-00.partial", "my files.partial"):
            (root / name / "Docs").mkdir(parents=True)
        self.assertTrue(self.back_up(self.home / "Docs")["ok"])
        return sorted(p.name for p in root.glob("*.partial"))

    def test_a_backup_clears_what_a_crash_left_behind(self):
        self.assertEqual(self.leftovers(), ["my files.partial"])           # only names MintCare gives

    def test_nothing_is_cleared_on_a_drive_without_locks(self):
        # another backup could be running there, and this could be its copy
        with mock.patch.object(backup.fcntl, "flock", side_effect=OSError(errno.ENOLCK, "x")):
            self.assertEqual(self.leftovers(), ["2000-01-01_00-00.partial", "my files.partial"])

    def test_only_dated_folders_count_as_incomplete_copies(self):
        (backup.root(self.dest) / "my files.incomplete").mkdir(parents=True)
        self.assertEqual(backup.incomplete(self.dest), [])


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
