"""Archive extraction safety and resource-limit tests."""
from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.archives import (  # noqa: E402
    ArchiveTooLarge, UnsafeArchive, extract_any, load_passwords,
)


class ArchiveSecurityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def make_zip(self, members: dict[str, bytes]):
        archive = self.root / "book.zip"
        with zipfile.ZipFile(archive, "w") as output:
            for name, data in members.items():
                output.writestr(name, data)
        return archive

    def test_parent_traversal_is_rejected(self):
        archive = self.make_zip({"../escaped.txt": b"bad"})
        with self.assertRaises(UnsafeArchive):
            extract_any(archive, self.root / "out", [])
        self.assertFalse((self.root / "escaped.txt").exists())

    def test_absolute_and_windows_paths_are_rejected(self):
        for name in ("/tmp/escaped", "C:\\tmp\\escaped", "folder\\..\\escaped"):
            with self.subTest(name=name):
                archive = self.make_zip({name: b"bad"})
                with self.assertRaises(UnsafeArchive):
                    extract_any(archive, self.root / "out", [])

    def test_expanded_size_limit_is_checked_before_writing(self):
        archive = self.make_zip({"book/000001.pdg": b"123456"})
        with self.assertRaises(ArchiveTooLarge):
            extract_any(archive, self.root / "out", [], max_bytes=5)
        self.assertFalse((self.root / "out" / "book" / "000001.pdg").exists())

    def test_file_count_limit(self):
        archive = self.make_zip({"a.pdg": b"a", "b.pdg": b"b"})
        with self.assertRaises(ArchiveTooLarge):
            extract_any(archive, self.root / "out", [], max_files=1)

    def test_valid_nested_zip_still_extracts(self):
        archive = self.make_zip({"book/000001.pdg": b"abc"})
        extracted = extract_any(archive, self.root / "out", [])
        self.assertEqual(extracted.file_count, 1)
        self.assertEqual(
            (extracted.extract_dir / "book" / "000001.pdg").read_bytes(), b"abc"
        )

    def test_duplicate_passwords_are_tried_once(self):
        wordlist = self.root / "passwords.txt"
        wordlist.write_text("one\ntwo\none\n# two\n", encoding="utf-8")
        self.assertEqual(load_passwords(wordlist), ["one", "two"])


if __name__ == "__main__":
    unittest.main()
