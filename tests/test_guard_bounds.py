"""The guard's memory is bounded: the seen list forgets its oldest entries, and a full scan queue reports the
file instead of growing. Nothing here starts a scan or touches Downloads."""
import io
import unittest
from unittest import mock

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

    @mock.patch("sys.stderr", new_callable=io.StringIO)
    def test_a_full_queue_reports_once_per_burst_and_forgets_the_files(self, journal):
        scans, seen, told = guard.Scans(maxsize=1), guard.Recent(5), []
        seen.add(("/d/one", 1, 1))
        guard.enqueue(scans, seen, "/d/one", ("/d/one", 1, 1), told.append)
        seen.add(("/d/two", 2, 2))
        guard.enqueue(scans, seen, "/d/two", ("/d/two", 2, 2), told.append)
        self.assertEqual(scans.qsize(), 1)
        self.assertNotIn(("/d/two", 2, 2), seen)
        self.assertEqual(len(told), 1)
        self.assertIn("two", told[0])
        guard.enqueue(scans, seen, "/d/three", ("/d/three", 3, 3), told.append)
        self.assertEqual(len(told), 1)                       # the same burst: no second notification
        self.assertIn("/d/three", journal.getvalue())
        scans.get()                                          # the queue empties, so the next burst is news again
        for name in ("four", "five"):
            guard.enqueue(scans, seen, "/d/" + name, name, told.append)
        self.assertEqual(len(told), 2)


if __name__ == "__main__":
    unittest.main()
