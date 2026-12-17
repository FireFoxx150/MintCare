"""A failed step keeps its last output lines, so the history can say why it failed. Runs only harmless shell steps."""
import unittest

from mintcare.runner import run_steps


class StepTails(unittest.TestCase):
    def test_the_last_lines_of_each_step_are_kept(self):
        tails = {}
        res = run_steps([("a", "ok", "echo fine"), ("b", "bad", "echo one; echo two; echo three; echo four; exit 3")],
                        root=False, on_line=lambda _l: None, tails=tails)
        self.assertEqual(res["b"], 3)
        self.assertEqual(list(tails["b"]), ["two", "three", "four"])
        self.assertEqual(list(tails["a"])[-1], "fine")


if __name__ == "__main__":
    unittest.main()
