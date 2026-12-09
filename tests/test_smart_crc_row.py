"""A drive with interface CRC errors is a warning on the Diagnose page, never described as healthy."""
import unittest
from unittest import mock

from mintcare import checks, hardware
from mintcare.checks import OK, WARN


class SmartCrcRow(unittest.TestCase):
    def run_check(self, health, notes):
        drive = {"model": "ST16000NM001G-2KK103", "device": "/dev/sdc", "health": health, "notes": notes}
        with mock.patch.object(hardware, "drives", return_value=[drive]):
            return checks.c_smart()

    def test_crc_errors_are_a_warning_not_healthy(self):
        note = "28 interface CRC error(s): usually a loose or poor SATA cable, not the disk itself. " \
               "Reseat the cable, then rescan"
        result = self.run_check(WARN, [(WARN, note)])
        self.assertEqual(result.status, WARN)
        self.assertNotIn("healthy", result.summary.lower())
        self.assertEqual(result.summary, "ST16000NM001G-2KK103 (/dev/sdc): " + note)

    def test_dismissed_crc_warning_returns_only_when_the_count_rises(self):
        def note(count):
            return f"{count} interface CRC error(s): usually a loose or poor SATA cable, not the disk itself. " \
                   "Reseat the cable, then rescan"
        shown = self.run_check(WARN, [(WARN, note(28))])
        dismissed = {"smart": shown.summary}
        held = checks.apply_dismissals({"smart": self.run_check(WARN, [(WARN, note(28))])}, dismissed)
        self.assertEqual(held["smart"].status, OK)
        risen = checks.apply_dismissals({"smart": self.run_check(WARN, [(WARN, note(29))])}, dismissed)
        self.assertEqual(risen["smart"].status, WARN)

    def test_clean_drive_still_reports_healthy(self):
        result = self.run_check(OK, [])
        self.assertEqual(result.status, OK)
        self.assertIn("healthy", result.summary.lower())


if __name__ == "__main__":
    unittest.main()
