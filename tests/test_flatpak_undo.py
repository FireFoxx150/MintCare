"""Undo for Flatpak permission changes puts back the override file as it was before MintCare's first change.
The overrides folder and the changes file point at a temporary folder, and flatpak itself is replaced."""
import unittest
from pathlib import Path
from unittest import mock

from mintcare import flatpaks, maintenance
from tests.helpers import TempDirTest

APP = "org.example.App"
ORIGINAL = "[Context]\nfilesystems=home;\n"
CHANGED = "[Context]\nfilesystems=!home;\n"


class FlatpakUndo(TempDirTest):
    def setUp(self):
        super().setUp()
        root = Path(self.tmp)
        self.overrides = root / "overrides"
        patches = [
            mock.patch.object(flatpaks, "USER_OVERRIDES", self.overrides),
            mock.patch.object(maintenance, "STATE", root / "state"),
            mock.patch.object(maintenance, "CHANGES_FILE", root / "state" / "changes.json"),
            mock.patch.object(flatpaks, "run", return_value=(0, "")),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_undo_puts_back_the_file_from_before_the_first_change(self):
        self.overrides.mkdir()
        (self.overrides / APP).write_text(ORIGINAL)
        maintenance.note_flatpak_before(APP, flatpaks.read_overrides(APP))
        flatpaks.write_overrides(APP, CHANGED)
        maintenance.note_flatpak(APP)
        # A second change must not replace the saved copy.
        maintenance.note_flatpak_before(APP, CHANGED)
        flatpaks.write_overrides(APP, "[Context]\nfilesystems=!home;\nsockets=!x11;\n")
        maintenance.note_flatpak(APP)

        maintenance.undo_user_item("flatpak", APP)

        self.assertEqual(flatpaks.read_overrides(APP), ORIGINAL)
        flatpaks.run.assert_not_called()

    def test_an_app_with_no_file_loses_its_file_on_undo(self):
        maintenance.note_flatpak_before(APP, flatpaks.read_overrides(APP))
        flatpaks.write_overrides(APP, CHANGED)
        maintenance.note_flatpak(APP)

        maintenance.undo_user_item("flatpak", APP)

        self.assertIsNone(flatpaks.read_overrides(APP))

    def test_undo_without_a_saved_copy_still_resets(self):
        flatpaks.write_overrides(APP, CHANGED)
        maintenance.note_flatpak(APP)                   # changed before the saved copy existed

        maintenance.undo_user_item("flatpak", APP)

        flatpaks.run.assert_called_once_with(["flatpak", "override", "--user", "--reset", APP])

    def test_a_reset_forgets_the_saved_copy(self):
        maintenance.note_flatpak_before(APP, ORIGINAL)
        maintenance.note_flatpak(APP)
        maintenance.note_flatpak(APP, reset=True)

        self.assertNotIn(APP, maintenance._changes()["flatpak_saved"])

    def test_a_bad_app_id_never_touches_the_disk(self):
        self.assertIsNone(flatpaks.read_overrides("../escape"))
        flatpaks.write_overrides("../escape", "x")
        self.assertFalse((Path(self.tmp) / "escape").exists())


if __name__ == "__main__":
    unittest.main()
