import unittest
from pathlib import Path

from mintcare import maintenance, report


def event(title, ok=True, admin=False, kind="clean", detail="", ts=1_700_000_000):
    return {"ts": ts, "kind": kind, "title": title, "ok": ok, "detail": detail, "admin": admin}


class FilterHistory(unittest.TestCase):
    """The Activity log chips: All, Changes, Admin actions, Errors."""

    def setUp(self):
        self.events = [event("Cleared cache"),
                       event("Removed packages", admin=True),
                       event("Repair failed", ok=False, admin=True),
                       event("Moved file", kind="trash", ok=True)]

    def titles(self, mode):
        return [e["title"] for e in maintenance.filter_history(self.events, mode)]

    def test_all_keeps_everything(self):
        self.assertEqual(self.titles("all"), ["Cleared cache", "Removed packages", "Repair failed", "Moved file"])

    def test_changes_are_the_steps_that_succeeded(self):
        self.assertEqual(self.titles("changes"), ["Cleared cache", "Removed packages", "Moved file"])

    def test_admin_actions_are_the_steps_run_as_root(self):
        self.assertEqual(self.titles("admin"), ["Removed packages", "Repair failed"])

    def test_errors_are_the_failed_steps(self):
        self.assertEqual(self.titles("errors"), ["Repair failed"])

    def test_old_records_without_admin_flag_are_not_admin(self):
        old = [{"ts": 1, "kind": "clean", "title": "Old entry", "ok": True}]
        self.assertEqual(maintenance.filter_history(old, "admin"), [])

    def test_record_writes_the_admin_flag(self):
        maintenance.record("fix", "Admin step", True, "", admin=True)
        self.assertTrue(maintenance.history(1)[0]["admin"])


class ActivityText(unittest.TestCase):
    """The Activity log export: private copies leave out trash entries and personal details."""

    def test_one_line_per_event_with_detail_indented(self):
        text = report.activity_text([event("Cleared cache", detail="apt, thumbnails")], private=False)
        self.assertIn("ok", text)
        self.assertIn("clean  Cleared cache", text)
        self.assertIn("\n    apt, thumbnails\n", text)

    def test_failed_steps_are_marked(self):
        text = report.activity_text([event("Repair", ok=False)], private=False)
        self.assertIn("failed", text)

    def test_private_export_leaves_out_trash_entries(self):
        events = [event("Moved a file to the Trash", kind="trash", detail="/somewhere/file"),
                  event("Cleared cache")]
        private = report.activity_text(events, private=True)
        self.assertNotIn("Trash", private)
        self.assertIn("Cleared cache", private)
        public = report.activity_text(events, private=False)
        self.assertIn("Moved a file to the Trash", public)

    def test_private_export_shortens_the_home_folder(self):
        home = str(Path.home())
        text = report.activity_text([event("Cleared cache", detail=f"{home}/.cache/thing")], private=True)
        self.assertNotIn(home, text)
        self.assertIn("~/.cache/thing", text)


if __name__ == "__main__":
    unittest.main()
