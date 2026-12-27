"""The package's removal script: purge deletes only what MintCare can make again, and keeps
quarantined files, the original package list and what undoes its changes; remove keeps everything. Runs against a temporary folder, never /var/lib."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT

SCRIPT = os.path.join(ROOT, "packaging", "postrm")


class Postrm(unittest.TestCase):
    KEPT = ("quarantine/evil.bin", "official-package-repositories.list.orig", "units/x.service", "applied/bbr",
            "sysctl-bbr.bak", "grub.cfg.bak")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = os.path.join(tmp.name, "mintcare")
        for name in ("memory.txt", "lynis-summary"):
            p = os.path.join(self.state, name)
            Path(p).parent.mkdir(parents=True, exist_ok=True)
            Path(p).write_text("x")
        for name in self.KEPT:
            p = os.path.join(self.state, name)
            Path(p).parent.mkdir(parents=True, exist_ok=True)
            Path(p).write_text("keep")

    def run_script(self, action):
        env = dict(os.environ, MINTCARE_STATE_DIR=self.state)
        return subprocess.run(["sh", SCRIPT, action], env=env, capture_output=True, text=True)

    def test_purge_keeps_every_only_copy(self):
        done = self.run_script("purge")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.state, "memory.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "lynis-summary")))
        for name in self.KEPT:
            self.assertTrue(os.path.exists(os.path.join(self.state, name)), name)
        self.assertIn("quarantine", done.stderr)

    def test_purge_removes_the_folder_when_nothing_is_kept(self):
        for name in self.KEPT:
            top = os.path.join(self.state, name.split("/")[0])
            shutil.rmtree(top) if os.path.isdir(top) else os.remove(top)
        done = self.run_script("purge")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertFalse(os.path.exists(self.state))

    def test_remove_keeps_everything(self):
        self.assertEqual(self.run_script("remove").returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.state, "memory.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.state, "quarantine", "evil.bin")))

    def test_purge_without_a_state_folder_is_fine(self):
        shutil.rmtree(self.state)
        self.assertEqual(self.run_script("purge").returncode, 0)


if __name__ == "__main__":
    unittest.main()
