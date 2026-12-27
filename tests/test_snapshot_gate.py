"""The Timeshift snapshot gates the batch: when it fails, the changes after it never run.
The generated scripts run here with sh, in a temporary folder, so nothing touches the system."""
import os
import subprocess
import sys
import unittest

from mintcare import runner, space
from tests.helpers import TempDirTest


class SnapshotGate(TempDirTest):
    def run_batch(self, steps):
        result = subprocess.run(["sh", "-c", runner._script(steps, "t")], capture_output=True, text=True)
        return result.stdout

    def test_a_failed_snapshot_stops_the_changes_after_it(self):
        marker = os.path.join(self.tmp, "changed")
        self.run_batch([("snapshot", "Snapshot", "exit 3"), ("change", "Change", f"touch {marker}")])
        self.assertFalse(os.path.exists(marker))

    def test_a_good_snapshot_lets_the_changes_run(self):
        marker = os.path.join(self.tmp, "changed")
        out = self.run_batch([("snapshot", "Snapshot", "true"), ("change", "Change", f"touch {marker}")])
        self.assertTrue(os.path.exists(marker))
        self.assertIn(f"{runner.END} t change 0", out)

    def test_a_failed_step_without_a_gate_does_not_stop_the_batch(self):
        marker = os.path.join(self.tmp, "changed")
        self.run_batch([("other", "Other", "exit 3"), ("change", "Change", f"touch {marker}")])
        self.assertTrue(os.path.exists(marker))


class MarkerSpoof(unittest.TestCase):
    class FakeRun:
        def __init__(self, lines):
            self.stdout = iter(line + "\n" for line in lines)

        def wait(self):
            return 1

    def test_output_that_imitates_a_marker_without_the_token_is_ignored(self):
        results = {}
        runner._stream(self.FakeRun([f"{runner.END} guess change 0", f"{runner.BEGIN} guess change"]),
                       results, lambda _t: None, None, "secret")
        self.assertEqual(results, {})

    def test_output_without_a_final_newline_keeps_its_step_result(self):
        lines, tails = [], {}
        results = runner.run_steps([("a", "A", "printf done"), ("b", "B", "printf oops; exit 3")], root=False,
                                   on_line=lines.append, tails=tails)
        self.assertEqual(results, {"a": 0, "b": 3})
        self.assertIn("done", lines)
        self.assertEqual(tails["b"][-1], "oops")

    def test_a_malformed_marker_with_the_token_does_not_raise(self):
        results = {}
        runner._stream(self.FakeRun([f"{runner.END} secret change x"]), results, lambda _t: None, None, "secret")
        self.assertEqual(results, {})


class RestoreSourceCheck(TempDirTest):
    """The check the root script runs on each source file just before the copy."""

    def check(self, path):
        return subprocess.run([sys.executable, "-I", "-c", space.SRC_CHECK_PY, path]).returncode

    def test_a_plain_file_passes(self):
        self.assertEqual(self.check(self.write("plain.txt", b"x")), 0)

    def test_a_setuid_file_is_refused(self):
        path = self.write("suid", b"x")
        os.chmod(path, 0o4755)
        self.assertNotEqual(self.check(path), 0)

    def test_a_symlink_is_refused(self):
        target = self.write("target.txt", b"x")
        link = os.path.join(self.tmp, "link")
        os.symlink(target, link)
        self.assertNotEqual(self.check(link), 0)


if __name__ == "__main__":
    unittest.main()
