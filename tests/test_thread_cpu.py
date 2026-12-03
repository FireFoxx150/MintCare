import os
import unittest

from mintcare import processes


class ThreadCpu(unittest.TestCase):
    """Per-thread CPU on the Processes page, read from /proc/<pid>/task."""

    def test_own_process_lists_its_main_thread_with_a_name(self):
        found, when = processes.thread_sample(os.getpid())
        self.assertIn(os.getpid(), found)
        self.assertTrue(found[os.getpid()][1])
        self.assertIsInstance(when, float)

    def test_a_process_that_has_gone_has_no_threads(self):
        found, _when = processes.thread_sample(2 ** 22 + 12345)
        self.assertEqual(found, {})

    def test_cpu_is_the_ticks_used_between_two_samples(self):
        ticks = processes._clk()
        prev = ({1: (0, "GeckoMain"), 2: (100, "idle")}, 10.0)
        cur = ({1: (ticks, "GeckoMain"), 2: (100, "idle"), 3: (500, "new")}, 11.0)
        rows = processes.thread_rows(cur, prev)
        self.assertEqual([r[0] for r in rows], [1, 2, 3])                 # busiest first, the new thread last
        self.assertAlmostEqual(rows[0][2], 100.0)                         # one full second on one core
        self.assertEqual(rows[1][2], 0.0)
        self.assertEqual(rows[2][2], 0.0)                                 # no earlier sample, so 0%

    def test_first_sample_shows_zero_for_every_thread(self):
        rows = processes.thread_rows(({7: (400, "a"), 8: (5, "b")}, 1.0), None)
        self.assertEqual([(r[0], r[2]) for r in rows], [(7, 0.0), (8, 0.0)])


if __name__ == "__main__":
    unittest.main()
