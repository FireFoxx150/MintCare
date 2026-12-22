import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mintcare import backup


class VerifyBackup(unittest.TestCase):
    def test_a_read_error_past_the_first_chunk_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d, "snap")
            snap.mkdir()
            big = snap / "big.bin"
            big.write_bytes(b"x" * (3 << 20))
            real_open = open

            class Flaky:
                def __init__(self, fh):
                    self.fh, self.reads = fh, 0

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    self.fh.close()

                def read(self, n=-1):
                    self.reads += 1
                    if self.reads > 1:
                        raise OSError("late failure")
                    return self.fh.read(n)

            with mock.patch("builtins.open", lambda p, m="r", *a, **k: Flaky(real_open(p, m))):
                _checked, bad = backup.verify(snap)
            self.assertEqual(bad, [str(big)])

    def test_readable_copies_pass_and_an_unreadable_one_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d, "snap")
            (snap / "docs").mkdir(parents=True)
            (snap / "docs" / "a.txt").write_text("hello")
            (snap / "b.txt").write_text("world")
            checked, bad = backup.verify(snap)
            self.assertEqual((checked, bad), (2, []))
            os.chmod(snap / "b.txt", 0)
            try:
                if os.geteuid() == 0:
                    self.skipTest("root can read files without permission")
                _checked, bad = backup.verify(snap)
                self.assertEqual(bad, [str(snap / "b.txt")])
            finally:
                os.chmod(snap / "b.txt", 0o600)


if __name__ == "__main__":
    unittest.main()
