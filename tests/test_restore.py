"""Restoring from a MintCare backup puts files back and keeps whatever they would overwrite."""
import json
import os
from pathlib import Path
from unittest import mock

from mintcare import backup, gui
from tests.helpers import TempDirTest


class Restore(TempDirTest):
    def setUp(self):
        super().setUp()
        self.home = Path(self.tmp) / "home"
        self.outside = Path(self.tmp) / "data" / "photos"
        self.snap = Path(self.tmp) / "snap"
        (self.snap / "Documents").mkdir(parents=True)
        (self.snap / "Documents" / "a.txt").write_text("from backup")
        (self.snap / self.outside.relative_to("/") / "p.jpg").parent.mkdir(parents=True)
        (self.snap / self.outside.relative_to("/") / "p.jpg").write_text("photo")
        (self.home / "Documents").mkdir(parents=True)
        (self.home / "Documents" / "a.txt").write_text("changed since")
        self.folders = [str(self.home / "Documents"), str(self.outside)]

    def restore(self, paths):
        with mock.patch.object(backup, "HOME", self.home):
            return backup.restore(self.snap, paths, self.folders)

    def test_single_file_keeps_the_current_copy(self):
        res = self.restore([self.snap / "Documents" / "a.txt"])
        self.assertTrue(res[0][1], res)
        self.assertEqual((self.home / "Documents" / "a.txt").read_text(), "from backup")
        kept = list((self.home / "Documents").glob("a.txt.before-restore-*"))
        self.assertEqual([k.read_text() for k in kept], ["changed since"])

    def test_whole_snapshot_and_outside_home(self):
        res = self.restore([self.snap])
        self.assertTrue(all(ok for _p, ok, _m in res), res)
        self.assertEqual((self.outside / "p.jpg").read_text(), "photo")

    def test_refuses_paths_outside_the_snapshot(self):
        res = self.restore([Path(self.tmp) / "home" / "Documents" / "a.txt"])
        self.assertFalse(res[0][1])
        self.assertFalse(os.path.exists(self.home / "Documents" / "a.txt.before-restore"))

    def test_symlinks_in_the_snapshot_are_not_recreated(self):
        (self.snap / "Documents" / "link").symlink_to("../.config")
        res = self.restore([self.snap / "Documents"])
        self.assertTrue(res[0][1], res)
        self.assertTrue((self.home / "Documents" / "a.txt").exists())
        self.assertFalse(os.path.lexists(self.home / "Documents" / "link"))
        self.assertIn("skipping", res[0][2])                 # the skip is reported, not silent

    def test_refuses_a_destination_that_goes_through_a_symlink(self):
        target = self.home / ".config"                  # where a link from an earlier restore would lead
        target.mkdir()
        (self.home / "Documents" / "link").symlink_to(target)
        evil = self.snap / "Documents" / "link" / "autostart" / "evil.desktop"
        evil.parent.mkdir(parents=True)
        evil.write_text("[Desktop Entry]\n")
        res = self.restore([evil])
        self.assertFalse(res[0][1], res)
        self.assertFalse((target / "autostart").exists())

    def record(self, sources):
        (self.snap / backup.SOURCES_FILE).write_text(json.dumps(sources))

    def test_a_record_that_sends_a_folder_elsewhere_is_not_used(self):
        autostart = self.home / ".config" / "autostart"
        for folder in (str(autostart), "Documents", str(self.home / ".config" / ".." / "Documents"), ""):
            self.record({"Documents": folder})
            self.assertIsNone(backup._sources(self.snap), folder)
        self.restore([self.snap / "Documents"])
        self.assertFalse(autostart.exists())
        self.assertEqual((self.home / "Documents" / "a.txt").read_text(), "from backup")

    def test_the_record_a_backup_writes_is_accepted(self):
        with mock.patch.object(backup, "HOME", self.home):
            for folder in (*self.folders, str(self.home)):
                self.record({backup._key(folder): folder})
                self.assertIsNotNone(backup._sources(self.snap), folder)

    def test_destinations_mark_places_outside_the_chosen_folders(self):
        self.record({"Documents": "/home/someone/Documents", str(self.outside).lstrip("/"): str(self.outside)})
        with mock.patch.object(backup, "HOME", self.home):
            found = backup.destinations(self.snap, [self.snap], self.folders)
        self.assertEqual(found, [("/home/someone/Documents", False), (str(self.outside), True)])

    def test_the_dialog_shows_destinations_and_no_writes_nothing(self):
        (self.snap / "Documents" / "a.txt").rename(self.snap / "Documents" / "<b>x\udcff")
        self.record({"Documents": "/home/someone/Documents"})
        asked, window = [], mock.Mock()
        window._pick_from.return_value = [str(self.snap / "Documents" / "<b>x\udcff")]
        window.confirm.side_effect = lambda _title, body: asked.append(body)          # answers no
        with mock.patch.object(backup, "config", return_value={"folders": self.folders}):
            gui.MintCareWindow.restore_backup(window, self.snap)
        self.assertIn("/home/someone/Documents/&lt;b&gt;x", asked[0])
        self.assertIn("not in your backup folders", asked[0])
        self.assertFalse(window.in_thread.called)
