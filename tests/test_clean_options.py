"""Clean page options: how long cache files must sit untouched, and which folders the unused-project scan skips."""
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from mintcare import cleaner
from tests.helpers import TempDirTest

OLD = time.time() - 200 * 86400
LOAD = "mintcare.maintenance.load_settings"


def touch(path, when=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 100)
    if when is not None:
        os.utime(path, (when, when))


class CacheDays(unittest.TestCase):
    def test_the_script_uses_the_given_age(self):
        script = cleaner.usercache_script(Path("/x/.cache"), days=7)
        self.assertIn("-atime +7 -mtime +7", script)
        self.assertNotIn("+30", script)

    def test_the_setting_is_read_and_kept_in_range(self):
        with mock.patch(LOAD, return_value={"cache_days": 14}):
            self.assertEqual(cleaner.cache_days(), 14)
        with mock.patch(LOAD, return_value={"cache_days": 2}):
            self.assertEqual(cleaner.cache_days(), cleaner.CACHE_MIN_DAYS)
        with mock.patch(LOAD, return_value={"cache_days": 99999}):
            self.assertEqual(cleaner.cache_days(), 3650)
        with mock.patch(LOAD, return_value={"cache_days": "soon"}):
            self.assertEqual(cleaner.cache_days(), cleaner.CACHE_DAYS)

    def test_the_scheduled_clean_uses_the_setting(self):
        with mock.patch(LOAD, return_value={"cache_days": 14}):
            self.assertIn("+14", cleaner.current_user_script(cleaner.BY_ID["usercache"]))

    def test_other_items_keep_their_own_script(self):
        item = cleaner.BY_ID["thumbs"]
        self.assertEqual(cleaner.current_user_script(item), item.user_script)


class SkipFolders(TempDirTest):
    """A project the user skips is left out of the unused-project scan, along with any project under it."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp)
        touch(self.root / "proj_a/package.json", OLD)
        touch(self.root / "proj_a/node_modules/x.js")
        touch(self.root / "proj_b/package.json", OLD)
        touch(self.root / "proj_b/node_modules/x.js")
        touch(self.root / "group/proj_c/package.json", OLD)
        touch(self.root / "group/proj_c/node_modules/x.js")

    def found(self, skip):
        return {os.path.relpath(p, self.root) for p, _n in cleaner.stale_folders(root=self.root, skip=skip)}

    def test_no_skips_lists_every_untouched_project(self):
        self.assertEqual(self.found(()), {"proj_a/node_modules", "proj_b/node_modules", "group/proj_c/node_modules"})

    def test_a_skipped_project_is_left_out(self):
        self.assertEqual(self.found([str(self.root / "proj_a")]),
                         {"proj_b/node_modules", "group/proj_c/node_modules"})

    def test_skipping_a_parent_folder_skips_the_projects_under_it(self):
        self.assertEqual(self.found([str(self.root / "group")]), {"proj_a/node_modules", "proj_b/node_modules"})

    def test_skipping_matches_whole_folders_not_name_prefixes(self):
        self.assertEqual(self.found([str(self.root / "proj")]),
                         {"proj_a/node_modules", "proj_b/node_modules", "group/proj_c/node_modules"})

    def test_the_setting_applies_to_the_scan(self):
        settings = {"stale_skip": [str(self.root / "proj_a")]}
        with mock.patch(LOAD, return_value=settings), mock.patch.object(cleaner, "STALE_ROOT", self.root):
            _size, _detail, script = cleaner.s_stale()
        self.assertNotIn("proj_a", script)
        self.assertIn("proj_b", script)


if __name__ == "__main__":
    unittest.main()
