import unittest

from mintcare import packages


class RemoveStep(unittest.TestCase):
    def test_removes_only_the_confirmed_packages(self):
        # No autoremove afterwards: it would also delete orphans the user never saw in the confirm dialog.
        _name, _label, script = packages.remove_step(["foo", "bar"])
        self.assertIn("apt-get remove -y foo bar", script)
        self.assertNotIn("autoremove", script)

    def test_purge_also_leaves_nothing_extra(self):
        _name, _label, script = packages.remove_step(["foo"], purge=True)
        self.assertIn("apt-get purge -y foo", script)
        self.assertNotIn("autoremove", script)


if __name__ == "__main__":
    unittest.main()
