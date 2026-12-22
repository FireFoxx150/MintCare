"""Secure delete: the shred guard, and the scripts it builds. The free-space wipe is never run here."""
import os
import shutil
import subprocess
import unittest

from mintcare import shred
from tests.helpers import TempDirTest


class ShredGuard(TempDirTest):
    def test_a_link_is_refused_so_its_target_is_never_overwritten(self):
        target = self.write("keep.txt", b"keep")
        link = os.path.join(self.tmp, "link")
        os.symlink(target, link)
        with self.assertRaises(ValueError):
            shred.shred_script(link)

    def test_a_folder_is_refused(self):
        with self.assertRaises(ValueError):
            shred.shred_script(self.tmp)

    @unittest.skipUnless(shutil.which("shred"), "coreutils shred needed")
    def test_a_regular_file_is_overwritten_and_removed(self):
        path = self.write("secret.txt", b"secret data")
        subprocess.run(["sh", "-c", shred.shred_script(path)], check=True)
        self.assertFalse(os.path.exists(path))

    def test_the_path_is_quoted(self):
        path = self.write("a b;c.txt", b"x")
        self.assertIn("'", shred.shred_script(path))


class HardLinks(TempDirTest):
    def test_a_file_with_a_hard_link_is_refused(self):
        path = self.write("a.txt", b"x")
        os.link(path, os.path.join(self.tmp, "b.txt"))
        with self.assertRaises(ValueError):
            shred.shred_script(path)


class WipeScript(TempDirTest):
    def test_the_filler_is_a_new_file_from_mktemp_in_the_chosen_folder(self):
        script = shred.wipe_free_script("/mnt/data disk")
        self.assertIn("mktemp", script)
        self.assertIn("d='/mnt/data disk'", script)
        self.assertIn("rm -f --", script)
        self.assertIn("trap 'rm -f -- \"$f\"' EXIT", script)

    def test_a_full_disk_is_the_expected_end_and_other_errors_fail(self):
        script = shred.wipe_free_script("/x")
        self.assertIn("*'No space left'*)", script)
        self.assertTrue(script.rstrip().endswith("echo 'Free space wiped'"))

    def test_the_reserve_is_left_free(self):
        self.assertIn(str(5 << 30), shred.wipe_free_script("/x", reserve=5 << 30))

    def test_with_no_room_to_wipe_it_writes_nothing_and_leaves_no_filler(self):
        # the reserve is larger than any disk, so nothing is written; this runs the real script in a temp folder
        before = sorted(os.listdir(self.tmp))
        result = subprocess.run(["sh", "-c", shred.wipe_free_script(self.tmp, reserve=1 << 62)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("No free space to wipe", result.stdout)
        self.assertEqual(sorted(os.listdir(self.tmp)), before)


class SystemVolume(TempDirTest):
    def test_the_folder_on_the_system_disk_is_refused(self):
        self.assertTrue(shred.is_system_volume(self.tmp, root=self.tmp))

    def test_a_folder_on_another_disk_is_allowed(self):
        self.assertFalse(shred.is_system_volume(self.tmp, root="/proc"))


if __name__ == "__main__":
    unittest.main()
