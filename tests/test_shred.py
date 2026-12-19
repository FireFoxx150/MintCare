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


class WipeScript(unittest.TestCase):
    def test_fills_then_removes_the_filler_in_the_chosen_folder(self):
        script = shred.wipe_free_script("/mnt/data disk")
        self.assertIn("dd if=/dev/urandom", script)
        self.assertIn("rm -f", script)
        self.assertIn("'/mnt/data disk/.mintcare-wipe'", script)

    def test_the_dd_failure_when_full_does_not_fail_the_script(self):
        self.assertTrue(shred.wipe_free_script("/x").rstrip().endswith("echo 'Free space wiped'"))


if __name__ == "__main__":
    unittest.main()
