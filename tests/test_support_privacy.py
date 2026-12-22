"""The activity list in a support bundle follows the same privacy rule as every other export: trash entries
(which name files) are left out, and paths and names are scrubbed."""
import unittest

from mintcare import report


class ActivityPolicy(unittest.TestCase):
    EVENTS = [
        {"kind": "trash", "title": "Moved /home/alice/taxes-2025.pdf to the Trash", "ts": 0, "ok": True},
        {"kind": "clean", "title": "Cleaned caches in /home/alice/Downloads", "ts": 0, "ok": True,
         "detail": "removed /home/alice/Downloads/old.zip"},
    ]

    def test_trash_entries_are_left_out_of_a_private_export(self):
        text = report.activity_text(self.EVENTS, True)
        self.assertNotIn("taxes-2025", text)
        self.assertIn("Cleaned caches", text)

    def test_paths_are_scrubbed_in_a_private_export(self):
        text = report.activity_text(self.EVENTS, True)
        self.assertNotIn("/home/alice", text)

    def test_a_full_export_keeps_everything(self):
        self.assertIn("taxes-2025", report.activity_text(self.EVENTS, False))


if __name__ == "__main__":
    unittest.main()
