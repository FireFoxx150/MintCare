import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mintcare import space


def snap(name, comment=""):
    return {"name": name, "comment": comment}


class OlderMintcareSnapshots(unittest.TestCase):
    """The select button picks MintCare's own snapshots beyond the newest few, and never a snapshot with a comment of your own."""

    def test_keeps_the_newest_mintcare_snapshots_and_skips_your_own_comments(self):
        snaps = [snap("a", "MintCare: before x"), snap("b", "my note"),
                 snap("c", "MintCare: before y"), snap("d", "MintCare: z")]
        self.assertEqual(space.older_mintcare_snapshots(snaps, keep=1), ["c", "d"])
        self.assertEqual(space.older_mintcare_snapshots(snaps, keep=2), ["d"])

    def test_nothing_to_select_within_the_limit(self):
        self.assertEqual(space.older_mintcare_snapshots([snap("a", "MintCare: x")]), [])

    def test_default_limit_keeps_SNAPSHOT_KEEP(self):
        names = [f"s{i}" for i in range(space.SNAPSHOT_KEEP + 2)]
        snaps = [snap(n, "MintCare: x") for n in names]
        self.assertEqual(space.older_mintcare_snapshots(snaps), names[space.SNAPSHOT_KEEP:])


class SnapshotSize(unittest.TestCase):
    """Each snapshot's size comes from Timeshift's info.json, and is 0 when it isn't recorded."""

    def listed(self, info):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "2026-12-01_10-00-00")
            p.mkdir()
            (p / "info.json").write_text(json.dumps(info))
            with mock.patch.object(space, "_ts_config", return_value={"backup_device_uuid": "u"}), \
                    mock.patch.object(space, "snapshot_dir", return_value=d):
                snaps, _note = space.snapshots()
        return snaps

    def test_reads_snapshot_size(self):
        snaps = self.listed({"created": 1, "snapshot_size": 4096, "file_count": 3, "comments": "MintCare: x"})
        self.assertEqual(snaps[0]["size"], 4096)

    def test_size_is_zero_when_not_recorded(self):
        snaps = self.listed({"created": 1, "file_count": 3})
        self.assertEqual(snaps[0]["size"], 0)


if __name__ == "__main__":
    unittest.main()
