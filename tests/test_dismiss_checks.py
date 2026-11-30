import unittest

from mintcare import checks, maintenance
from mintcare.checks import FAIL, INFO, OK, WARN, Result


class DismissChecks(unittest.TestCase):
    def setUp(self):
        maintenance.SETTINGS_FILE.unlink(missing_ok=True)

    def test_dismiss_and_restore_are_saved(self):
        maintenance.set_check_dismissed("failedunits", "1 failed service: a.service")
        maintenance.set_check_dismissed("backup", "not available")
        self.assertEqual(maintenance.dismissed_checks(),
                         {"failedunits": "1 failed service: a.service", "backup": "not available"})
        maintenance.set_check_dismissed("backup", None)
        self.assertEqual(list(maintenance.dismissed_checks()), ["failedunits"])

    def test_a_dismissed_warning_becomes_ok_and_keeps_the_original(self):
        warn = Result(WARN, "1 failed service: a.service")
        res = checks.apply_dismissals({"u": warn}, {"u": "1 failed service: a.service"})
        self.assertEqual(res["u"].status, OK)
        self.assertIs(res["u"].original, warn)

    def test_a_changed_message_shows_again(self):
        res = checks.apply_dismissals({"u": Result(FAIL, "2 failed services: a, b")}, {"u": "1 failed service: a"})
        self.assertEqual(res["u"].status, FAIL)
        self.assertIsNone(res["u"].original)

    def test_only_warnings_and_problems_are_dismissed(self):
        res = checks.apply_dismissals({"t": Result(INFO, "tip"), "k": Result(OK, "fine")}, {"t": "tip", "k": "fine"})
        self.assertEqual((res["t"].status, res["k"].status), (INFO, OK))
        self.assertTrue(all(r.original is None for r in res.values()))

    def test_bad_saved_data_is_ignored(self):
        maintenance.save_settings({"dismissed_checks": ["x"]})
        self.assertEqual(maintenance.dismissed_checks(), {})
        maintenance.save_settings({"dismissed_checks": {"x": 5, "y": "ok"}})
        self.assertEqual(maintenance.dismissed_checks(), {"y": "ok"})


if __name__ == "__main__":
    unittest.main()
