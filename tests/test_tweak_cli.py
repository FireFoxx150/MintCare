"""`tweaks --apply` and `--revert` refuse a tweak this system doesn't have, such as a Mint-only tool on Ubuntu.
run_steps is replaced, so nothing here runs a script or changes the system."""
import unittest
from unittest import mock

from mintcare import cli, tweaks


class Availability(unittest.TestCase):
    def test_apply_refuses_a_tweak_whose_tool_is_missing(self):
        # autoremove needs mintupdate-automation, which Ubuntu and Debian don't have.
        with mock.patch.object(tweaks, "has_cmd", return_value=False), \
                mock.patch.object(cli, "run_steps") as steps:
            with self.assertRaises(SystemExit) as ctx:
                cli.main(["tweaks", "--apply", "autoremove"])
        self.assertEqual(str(ctx.exception), "Not available on this system: autoremove")
        steps.assert_not_called()

    def test_revert_refuses_a_tweak_whose_tool_is_missing(self):
        with mock.patch.object(tweaks, "has_cmd", return_value=False), \
                mock.patch.object(cli, "run_steps") as steps:
            with self.assertRaises(SystemExit):
                cli.main(["tweaks", "--revert", "autoupdate"])
        steps.assert_not_called()

    def test_revert_refuses_a_tweak_that_mintcare_did_not_apply(self):
        with mock.patch.object(tweaks, "has_cmd", return_value=True), \
                mock.patch.object(tweaks.Tweak, "state", return_value="system"), \
                mock.patch.object(cli, "run_steps") as steps:
            with self.assertRaises(SystemExit) as ctx:
                cli.main(["tweaks", "--revert", "autoremove"])
        self.assertIn("Not applied by MintCare", str(ctx.exception))
        steps.assert_not_called()

    def test_revert_recommended_skips_everything_mintcare_did_not_apply(self):
        with mock.patch.object(tweaks, "has_cmd", return_value=True), \
                mock.patch.object(tweaks.Tweak, "state", return_value="off"), \
                mock.patch.object(cli, "run_steps") as steps:
            rc = cli.main(["tweaks", "--revert", "recommended"])
        self.assertEqual(rc, 0)
        steps.assert_not_called()

    def test_an_available_tweak_still_runs(self):
        with mock.patch.object(tweaks, "has_cmd", return_value=True), \
                mock.patch.object(cli, "run_steps", return_value={"autoremove": 0}) as steps:
            rc = cli.main(["tweaks", "--apply", "autoremove"])
        self.assertEqual(rc, 0)
        steps.assert_called_once()


if __name__ == "__main__":
    unittest.main()
