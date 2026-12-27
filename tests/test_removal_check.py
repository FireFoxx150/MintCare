"""Removing packages: apt's dry run happens in the background job, and a refused, failed or cancelled removal
never reaches the root step. A stand-in window is used, so no display, apt run or password is needed."""
import unittest
from unittest import mock

from mintcare import gui  # noqa: F401  (gui must be imported before its page modules)
from mintcare import gui_packages, packages


class Window:
    def __init__(self, run_jobs=True, agree=True):
        self.run_jobs, self.agree, self.jobs, self.status, self.root = run_jobs, agree, [], [], []

    def in_thread(self, text, work, done):
        self.jobs.append(text)
        if self.run_jobs:
            done(work())

    def set_status(self, text, bad=False):
        self.status.append((text, bad))

    def log(self, _text):
        pass

    def confirm_with_leftovers(self, *_a):
        return self.agree, False

    def _root_job(self, _text, steps, *_a, **_k):
        self.root += steps

    def _confirm_removal(self, *a):
        gui_packages.PackagesPage._confirm_removal(self, *a)


class Removal(unittest.TestCase):
    PK = {n: {"essential": False, "priority": "optional", "size": 1} for n in ("gimp", "cinnamon")}

    def remove(self, window, removed, ok=True):
        with mock.patch.object(packages, "simulate_remove", return_value=(removed, ok)) as sim, \
                mock.patch.object(packages, "installed", return_value=self.PK), \
                mock.patch.object(gui_packages.cleaner, "apt_leftovers", return_value=[]):
            gui_packages.PackagesPage.remove_packages(window, ["gimp"])
        return sim

    def test_nothing_is_checked_on_the_ui_thread(self):
        window = Window(run_jobs=False)
        self.assertFalse(self.remove(window, ["gimp"]).called)
        self.assertEqual(len(window.jobs), 1)

    def test_an_ordinary_removal_reaches_the_root_step(self):
        window = Window()
        self.remove(window, ["gimp"])
        self.assertEqual([s[0] for s in window.root], ["pkg-remove"])

    def test_a_cancelled_removal_does_not(self):
        window = Window(agree=False)
        self.remove(window, ["gimp"])
        self.assertEqual(window.root, [])

    def test_system_software_or_a_failed_dry_run_stops_it(self):
        for removed, ok in ((["gimp", "cinnamon"], True), (["gimp"], False), ([], True)):
            window = Window()
            self.remove(window, removed, ok)
            self.assertEqual(window.root, [], removed)
            self.assertTrue(window.status[-1][1])


if __name__ == "__main__":
    unittest.main()
