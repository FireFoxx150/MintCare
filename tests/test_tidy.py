"""Tidy-up finders: empty folders and mislabelled files, on temporary folders. Nothing is moved or deleted here."""

import os
import tempfile
import unittest
from pathlib import Path

from mintcare import tidy


class EmptyFolders(unittest.TestCase):
    def test_a_folder_with_nothing_in_it_is_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "empty").mkdir()
            self.assertEqual(tidy.find_empty_folders(tmp), [os.path.join(tmp, "empty")])

    def test_a_folder_of_empty_folders_is_listed_deepest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a" / "b" / "c").mkdir(parents=True)
            found = tidy.find_empty_folders(tmp)
            self.assertEqual(found, [os.path.join(tmp, "a", "b", "c"), os.path.join(tmp, "a", "b"), os.path.join(tmp, "a")])

    def test_a_folder_with_a_file_anywhere_below_is_not_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a" / "b").mkdir(parents=True)
            (Path(tmp) / "a" / "b" / "note.txt").write_text("keep")
            self.assertEqual(tidy.find_empty_folders(tmp), [])

    def test_the_root_itself_is_never_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(tidy.find_empty_folders(tmp), [])

    def test_a_folder_holding_only_a_hidden_file_is_never_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "project").mkdir()
            (Path(tmp) / "project" / ".git-config").write_text("x")
            self.assertEqual(tidy.find_empty_folders(tmp, include_hidden=True), [])

    def test_an_empty_hidden_folder_is_listed_only_when_hidden_folders_are_included(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".cache").mkdir()
            self.assertEqual(tidy.find_empty_folders(tmp), [])
            self.assertEqual(tidy.find_empty_folders(tmp, include_hidden=True), [os.path.join(tmp, ".cache")])

    def test_symlinks_are_not_followed_or_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "real"
            target.mkdir()
            (Path(tmp) / "link").symlink_to(target)
            self.assertEqual(tidy.find_empty_folders(tmp), [os.path.join(tmp, "real")])


class Mislabelled(unittest.TestCase):
    def test_a_png_named_jpg_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "photo.jpg").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
            found = tidy.find_mislabelled([tmp])
            self.assertEqual(found, [(os.path.join(tmp, "photo.jpg"), ".jpg", "PNG picture")])

    def test_a_file_whose_name_matches_its_content_is_not_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "photo.jpeg").write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 20)
            (Path(tmp) / "doc.pdf").write_bytes(b"%PDF-1.7 rest")
            self.assertEqual(tidy.find_mislabelled([tmp]), [])

    def test_unknown_content_and_unknown_names_are_not_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "notes.jpg").write_bytes(b"just text, no signature")
            (Path(tmp) / "archive.zip").write_bytes(b"\x89PNG\r\n\x1a\n")
            self.assertEqual(tidy.find_mislabelled([tmp]), [])

    def test_a_pdf_named_png_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "scan.png").write_bytes(b"%PDF-1.4 body")
            self.assertEqual(tidy.find_mislabelled([tmp]), [(os.path.join(tmp, "scan.png"), ".png", "PDF document")])


if __name__ == "__main__":
    unittest.main()
