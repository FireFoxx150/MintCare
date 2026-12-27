"""Snap old-revision cleanup: parsing, and the root step it builds. No snapd needed."""
import unittest

from mintcare import snap_packages

LIST = """Name      Version  Rev   Tracking       Publisher   Notes
firefox   120.0    3000  latest/stable  mozilla✓    -
firefox   119.0    2900  latest/stable  mozilla✓    disabled
core22    20240101 1600  latest/stable  canonical✓  disabled,held
"""


class OldRevisions(unittest.TestCase):
    def test_only_disabled_revisions_are_listed(self):
        self.assertEqual(snap_packages.old_revisions(LIST),
                         [("firefox", "2900", "119.0"), ("core22", "1600", "20240101")])

    def test_empty_list_gives_nothing(self):
        self.assertEqual(snap_packages.old_revisions("Name Version Rev\n"), [])


class RemovalStep(unittest.TestCase):
    def test_builds_a_root_step_for_one_revision(self):
        self.assertEqual(snap_packages.removal_step("firefox", "2900"),
                         ("snap-rm-firefox-2900", "Remove firefox 2900", "snap remove firefox --revision=2900"))

    def test_each_revision_has_its_own_step_id(self):
        ids = {snap_packages.removal_step(n, r)[0] for n, r, _v in snap_packages.old_revisions(LIST)}
        self.assertEqual(len(ids), 2)

    def test_refuses_anything_that_is_not_a_snap_name_and_a_number(self):
        for name, rev in (("fire fox", "1"), ("x; rm -rf /", "1"), ("firefox", "1; reboot"), ("firefox", "-1")):
            with self.assertRaises(ValueError, msg=(name, rev)):
                snap_packages.removal_step(name, rev)


if __name__ == "__main__":
    unittest.main()
