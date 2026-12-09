"""The dirty writeback tweak records the ratio keys before it applies, and restores them last on revert.
Writing a byte limit while a ratio is 0 is rejected by the kernel, so the ratios must be the last lines
of the backup. Only the generated scripts are checked; nothing here writes to sysctl."""
import unittest

from mintcare import tweaks


class DirtyRestore(unittest.TestCase):
    def setUp(self):
        self.tweak = tweaks.BY_ID["dirty"]

    def test_the_backup_records_the_ratio_keys(self):
        loop = next(line for line in self.tweak.apply_script().splitlines() if line.startswith("  for k in"))
        self.assertEqual(loop.split(" in ")[1].split(";")[0],
                         "vm.dirty_background_bytes vm.dirty_bytes vm.dirty_background_ratio vm.dirty_ratio")

    def test_the_ratios_are_restored_after_the_byte_limits(self):
        revert = self.tweak.revert_script()
        self.assertIn("sysctl -q -p /var/lib/mintcare/sysctl-dirty.bak", revert)
        # The backup is written in key order, so the ratio lines follow the byte lines.
        keys = next(line for line in self.tweak.apply_script().splitlines() if line.startswith("  for k in"))
        order = keys.split(" in ")[1].split(";")[0].split()
        self.assertGreater(order.index("vm.dirty_ratio"), order.index("vm.dirty_bytes"))
        self.assertGreater(order.index("vm.dirty_background_ratio"), order.index("vm.dirty_background_bytes"))


if __name__ == "__main__":
    unittest.main()
