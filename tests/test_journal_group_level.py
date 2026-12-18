"""A group's level is the most serious of its entries, whichever order they arrive in. Synthetic entries only."""
import unittest

from mintcare import journal

PREFIX = "x" * 120            # the grouping key looks at the first 120 characters only


class GroupLevel(unittest.TestCase):
    def grouped(self, *msgs):
        return journal.grouped([{"who": "kernel", "msg": m, "ts": i} for i, m in enumerate(msgs)])

    def test_a_serious_entry_after_a_harmless_one_with_the_same_prefix_still_counts(self):
        g = self.grouped(PREFIX, PREFIX + " I/O error, dev sda")
        self.assertEqual(g[0]["level"], journal.FAIL)
        self.assertEqual(g[0]["count"], 2)

    def test_the_serious_entry_first_still_counts(self):
        g = self.grouped(PREFIX + " I/O error, dev sda", PREFIX)
        self.assertEqual(g[0]["level"], journal.FAIL)


if __name__ == "__main__":
    unittest.main()
