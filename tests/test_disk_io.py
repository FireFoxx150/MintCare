"""Disk read and write rates: whole disks only, from /proc/diskstats. Only sample text is used."""
import unittest
from unittest import mock

from mintcare import stats

DISKSTATS = """\
   7       0 loop0 10 0 999 0 0 0 0 0 0 0 0
   8       0 sda 100 0 2048 0 50 0 1024 0 0 0 0
   8       1 sda1 80 0 1000 0 40 0 500 0 0 0 0
 259       0 nvme0n1 5 0 8 0 5 0 16 0 0 0 0
 259       1 nvme0n1p1 5 0 8 0 5 0 16 0 0 0 0
"""


class DiskBytes(unittest.TestCase):
    def test_whole_disks_are_summed_and_partitions_and_loop_devices_skipped(self):
        with mock.patch.object(stats, "read", return_value=DISKSTATS):
            read_bytes, written = stats.Sampler._disk_bytes()
        self.assertEqual(read_bytes, (2048 + 8) * 512)
        self.assertEqual(written, (1024 + 16) * 512)


if __name__ == "__main__":
    unittest.main()
