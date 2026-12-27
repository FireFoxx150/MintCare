"""uninstall.sh stops every unit MintCare set up. A stand-in systemctl is used, in a temporary home folder."""
import os
import subprocess
import unittest

from tests.helpers import ROOT, TempDirTest

# like the real one, it does nothing for a call that names a unit which doesn't exist
SYSTEMCTL = """#!/bin/sh
[ "$2" = disable ] || exit 0
shift 3
for u; do [ -e "$HOME/.config/systemd/user/$u" ] || exit 1; done
echo "$@" >> "$HOME/stopped"
"""


class Uninstall(TempDirTest):
    def test_the_guard_is_stopped_although_it_has_no_timer(self):
        os.chmod(self.write("bin/systemctl", SYSTEMCTL.encode()), 0o755)
        units = ["mintcare-backup.timer", "mintcare-backup.service", "mintcare-guard.service"]
        for u in units:
            self.write(f".config/systemd/user/{u}", b"x")
        env = dict(os.environ, HOME=self.tmp, PATH=os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"])
        subprocess.run(["bash", os.path.join(ROOT, "uninstall.sh")], env=env, check=True, capture_output=True)
        with open(os.path.join(self.tmp, "stopped")) as f:
            self.assertEqual(f.read().split(), units)
        self.assertEqual(os.listdir(os.path.join(self.tmp, ".config/systemd/user")), [])


if __name__ == "__main__":
    unittest.main()
