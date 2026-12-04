import os
import shlex
import tempfile
import unittest
from pathlib import Path

from mintcare import cleaner
from mintcare.util import dir_size


class AptLeftovers(unittest.TestCase):
    """Home folders named after the packages the user asked apt to remove."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def folder(self, name, size):
        d = self.base / name
        d.mkdir()
        (d / "settings").write_bytes(b"x" * size)
        return str(d)

    def test_the_requested_package_folder_is_offered_with_its_size(self):
        foo = self.folder("foo", 10)
        self.folder("bar", 99)                                  # not named after anything removed
        found = cleaner.apt_leftovers(["foo"], {"bar": {}}, bases=[str(self.base)])
        self.assertEqual(found, [(foo, dir_size(foo))])

    def test_a_folder_is_kept_when_another_installed_package_has_the_same_name(self):
        self.folder("foo", 10)
        found = cleaner.apt_leftovers(["foo"], {"fo-o": {}}, bases=[str(self.base)])
        self.assertEqual(found, [])

    def test_a_longer_name_that_only_contains_the_package_is_not_offered(self):
        self.folder("libfoo", 10)
        found = cleaner.apt_leftovers(["foo"], {}, bases=[str(self.base)])
        self.assertEqual(found, [])


class FlatpakData(unittest.TestCase):
    """The data folder an uninstalled Flatpak app leaves in ~/.var/app."""

    def test_an_app_without_data_gives_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(cleaner.flatpak_data("org.example.App", base=Path(tmp)))

    def test_an_app_with_data_gives_its_folder_and_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "org.example.App"
            d.mkdir()
            (d / "config").write_bytes(b"12345")
            self.assertEqual(cleaner.flatpak_data("org.example.App", base=Path(tmp)), (str(d), dir_size(str(d))))


class TrashStep(unittest.TestCase):
    """The user step that moves folders to the Trash."""

    def test_no_folders_gives_no_step(self):
        self.assertIsNone(cleaner.trash_step("sid", "Title", []))

    def test_paths_with_spaces_are_quoted(self):
        step = cleaner.trash_step("sid", "Title", ["/home/x/My App"])
        self.assertEqual(step[0], "sid")
        self.assertEqual(step[2], "gio trash " + shlex.quote("/home/x/My App"))


if __name__ == "__main__":
    unittest.main()
