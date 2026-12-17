"""A pending restart offers a Restart now button on the Diagnose page."""
import unittest
from pathlib import Path
from unittest import mock

from mintcare import checks


class RestartFix(unittest.TestCase):
    def test_a_pending_restart_offers_restart_now(self):
        with mock.patch.object(Path, "exists", return_value=True), mock.patch.object(checks, "read", return_value=""):
            res = checks.c_reboot()
        self.assertEqual(res.status, checks.WARN)
        self.assertEqual(res.fix.kind, "restart")


if __name__ == "__main__":
    unittest.main()
