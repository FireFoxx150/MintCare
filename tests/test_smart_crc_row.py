"""A drive with interface CRC errors is not described as healthy on the Diagnose page."""
import unittest
from unittest import mock

from mintcare import checks, hardware
from mintcare.checks import INFO, OK


class SmartCrcRow(unittest.TestCase):
    def run_check(self, notes):
        drive = {"model": "ST16000NM001G-2KK103", "device": "/dev/sdc", "health": OK, "notes": notes}
        with mock.patch.object(hardware, "drives", return_value=[drive]):
            return checks.c_smart()

    def test_crc_errors_are_not_called_healthy(self):
        note = "28 interface CRC error(s): usually a loose or poor SATA cable, not the disk itself. " \
               "Reseat the cable, then rescan"
        result = self.run_check([(INFO, note)])
        self.assertEqual(result.status, INFO)
        self.assertNotIn("healthy", result.summary.lower())
        self.assertEqual(result.summary, "ST16000NM001G-2KK103 (/dev/sdc): " + note)

    def test_clean_drive_still_reports_healthy(self):
        result = self.run_check([])
        self.assertEqual(result.status, OK)
        self.assertIn("healthy", result.summary.lower())


if __name__ == "__main__":
    unittest.main()
