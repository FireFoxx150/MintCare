"""The guard's memory is bounded: the seen list forgets its oldest entries, and a full scan queue reports the
file instead of growing. Nothing here starts a scan or touches Downloads."""
import queue
import unittest

from mintcare import guard


class Bounds(unittest.TestCase):
    def test_the_seen_list_forgets_the_oldest_first(self):
        seen = guard.Recent(2)
        for k in ("a", "b", "c"):
            seen.add(k)
        self.assertNotIn("a", seen)
        self.assertIn("b", seen)
        self.assertIn("c", seen)

    def test_discard_lets_a_failed_file_be_tried_again(self):
        seen = guard.Recent(5)
        seen.add("x")
        seen.discard("x")
        self.assertNotIn("x", seen)

    def test_a_full_queue_reports_the_file_and_forgets_it(self):
        scans, seen, told = queue.Queue(maxsize=1), guard.Recent(5), []
        seen.add(("/d/one", 1, 1))
        guard.enqueue(scans, seen, "/d/one", ("/d/one", 1, 1), told.append)
        seen.add(("/d/two", 2, 2))
        guard.enqueue(scans, seen, "/d/two", ("/d/two", 2, 2), told.append)
        self.assertEqual(scans.qsize(), 1)
        self.assertNotIn(("/d/two", 2, 2), seen)
        self.assertEqual(len(told), 1)
        self.assertIn("two", told[0])


if __name__ == "__main__":
    unittest.main()
