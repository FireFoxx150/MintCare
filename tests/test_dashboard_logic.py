import unittest
from unittest import mock

from mintcare import processes
from mintcare.gui import LEVEL_PAGES, NAV
from mintcare.gui_dashboard import next_step

PROC_NET_DEV = """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo:    1000      10    0    0    0     0          0         0     1000      10    0    0    0     0       0          0
  eth0:    5000      50    0    0    0     0          0         0     2000      20    0    0    0     0       0          0
wlan0:     300       3    0    0    0     0          0         0      700       7    0    0    0     0       0          0
"""


class NextStep(unittest.TestCase):
    """The Dashboard's one suggested action."""

    def test_scan_first_when_nothing_has_been_checked(self):
        self.assertEqual(next_step(fails=0, warns=0, backup_due=True, scanned=False), "scan")

    def test_fix_when_there_are_problems_even_if_a_backup_is_due(self):
        self.assertEqual(next_step(fails=1, warns=0, backup_due=True, scanned=True), "fix")
        self.assertEqual(next_step(fails=0, warns=2, backup_due=False, scanned=True), "fix")

    def test_backup_when_the_scan_is_clean_and_a_backup_is_due(self):
        self.assertEqual(next_step(fails=0, warns=0, backup_due=True, scanned=True), "backup")

    def test_clean_when_everything_is_in_order(self):
        self.assertEqual(next_step(fails=0, warns=0, backup_due=False, scanned=True), "clean")


class ExperienceLevels(unittest.TestCase):
    """Beginner, intermediate and advanced show 6, 11 and every page."""

    def test_page_counts_per_level(self):
        self.assertEqual(len(LEVEL_PAGES["beginner"]), 6)
        self.assertEqual(len(LEVEL_PAGES["intermediate"]), 11)
        self.assertNotIn("advanced", LEVEL_PAGES)                    # no filter: every page shows
        self.assertEqual(len(NAV), 16)

    def test_every_level_page_is_a_real_page(self):
        keys = {key for key, _title, _icon in NAV}
        for level, pages in LEVEL_PAGES.items():
            with self.subTest(level=level):
                self.assertLessEqual(set(pages), keys)

    def test_beginner_is_a_subset_of_intermediate(self):
        self.assertLessEqual(LEVEL_PAGES["beginner"], LEVEL_PAGES["intermediate"])


class NetworkBytes(unittest.TestCase):
    """Whole-PC network totals from /proc/net/dev, without loopback."""

    def test_sums_receive_and_transmit_over_real_interfaces(self):
        with mock.patch.object(processes, "read", return_value=PROC_NET_DEV):
            self.assertEqual(processes.net_bytes(), (5300, 2700))

    def test_empty_table_gives_zero(self):
        with mock.patch.object(processes, "read", return_value="header\nheader\n"):
            self.assertEqual(processes.net_bytes(), (0, 0))


if __name__ == "__main__":
    unittest.main()
