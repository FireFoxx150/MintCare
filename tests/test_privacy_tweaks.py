"""Privacy panel and per-browser logoff cache clearing. systemctl is a stub; nothing real is changed."""
import os
import shutil
import stat
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from mintcare import tweaks
from tests.helpers import TempDirTest


class PrivacyPanel(unittest.TestCase):
    def test_the_recommended_preset_holds_only_reversible_desktop_settings(self):
        pr = tweaks.PROFILE_BY_ID["privacy"]
        self.assertEqual(sorted(pr.tweaks), sorted(["priv-recent", "priv-app-usage", "priv-reports", "priv-usage"]))
        for tid in pr.tweaks:
            t = tweaks.BY_ID[tid]
            self.assertTrue(t.user)
            self.assertIsNotNone(t.revert)
            self.assertEqual(t.category, "Privacy")

    def test_logoff_clearing_is_not_part_of_the_preset(self):
        self.assertFalse(any(t.startswith("logoff") for t in tweaks.PROFILE_BY_ID["privacy"].tweaks))


class LogoffTweak(TempDirTest):
    def setUp(self):
        super().setUp()
        self.units = Path(self.tmp) / "units"
        self.state = Path(self.tmp) / "state"
        self.bin = Path(self.tmp) / "bin"
        self.bin.mkdir()
        self.calls = Path(self.tmp) / "calls.log"
        stub = self.bin / "systemctl"
        stub.write_text(f'#!/bin/sh\necho "$@" >> {self.calls}\n')
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        self._patches = [mock.patch.object(tweaks, "LOGOFF_UNITS", self.units),
                         mock.patch.object(tweaks, "USER_STATE", self.state)]
        for p in self._patches:
            p.start()
        self.t = tweaks._logoff_tweak("tst", "Test Browser", [".cache/testbrowser"], ["testbrowser"])

    def tearDown(self):
        for p in self._patches:
            p.stop()
        super().tearDown()

    def run_sh(self, script):
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        subprocess.run(["sh", "-e", "-c", script], check=True, env=env)

    def test_apply_writes_the_unit_and_script_and_enables_the_unit(self):
        self.run_sh(self.t.apply)
        unit = (self.units / "mintcare-logoff-tst.service").read_text()
        self.assertIn("WantedBy=graphical-session.target", unit)
        self.assertIn("ExecStop=/bin/sh -c", unit)
        self.assertTrue((self.state / "logoff" / "tst.sh").exists())
        calls = self.calls.read_text()
        self.assertIn("--user enable mintcare-logoff-tst.service", calls)

    def test_revert_removes_the_script_first_so_logout_does_nothing(self):
        self.run_sh(self.t.apply)
        self.run_sh(self.t.revert)
        self.assertFalse((self.state / "logoff" / "tst.sh").exists())
        self.assertFalse((self.units / "mintcare-logoff-tst.service").exists())
        self.assertIn("--user disable mintcare-logoff-tst.service", self.calls.read_text())

    def test_the_stop_step_runs_the_script_only_while_it_exists(self):
        self.run_sh(self.t.apply)
        unit = (self.units / "mintcare-logoff-tst.service").read_text()
        line = next(x for x in unit.splitlines() if x.startswith("ExecStop="))
        inner = line[len("ExecStop=/bin/sh -c "):].strip('"')
        script = self.state / "logoff" / "tst.sh"
        marker = Path(self.tmp) / "ran"
        script.write_text(f"touch {marker}\n")
        self.assertEqual(subprocess.run(["sh", "-c", inner]).returncode, 0)
        self.assertTrue(marker.exists())
        script.unlink()
        self.assertEqual(subprocess.run(["sh", "-c", inner]).returncode, 0)   # gone after undo: quiet, not an error

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze needed")
    def test_the_unit_file_verifies(self):
        self.run_sh(self.t.apply)
        unit = self.units / "mintcare-logoff-tst.service"
        r = subprocess.run(["systemd-analyze", "verify", str(unit)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
