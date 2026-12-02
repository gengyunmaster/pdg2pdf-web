"""Upload storage and job persistence regression tests."""
from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.jobs import Job, list_all, load, save  # noqa: E402
from app.uploads import EmptyUpload, UploadTooLarge, store_upload  # noqa: E402


class FakeUpload:
    def __init__(self, data: bytes, fail_after: int | None = None):
        self.data = data
        self.offset = 0
        self.fail_after = fail_after
        self.closed = False

    async def read(self, size: int = -1) -> bytes:
        if self.fail_after is not None and self.offset >= self.fail_after:
            raise OSError("simulated interrupted upload")
        if self.offset >= len(self.data):
            return b""
        size = min(size, 7, len(self.data) - self.offset)
        chunk = self.data[self.offset:self.offset + size]
        self.offset += len(chunk)
        return chunk

    async def close(self) -> None:
        self.closed = True


class UploadStorageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dest = Path(self.temp.name) / "upload.zip"

    def test_success_is_atomic_and_closes_upload(self):
        upload = FakeUpload(b"book archive")
        written = asyncio.run(store_upload(upload, self.dest, 100))
        self.assertEqual(written, len(upload.data))
        self.assertEqual(self.dest.read_bytes(), upload.data)
        self.assertTrue(upload.closed)
        self.assertEqual(list(self.dest.parent.glob("*.tmp")), [])

    def test_empty_upload_leaves_no_file(self):
        upload = FakeUpload(b"")
        with self.assertRaises(EmptyUpload):
            asyncio.run(store_upload(upload, self.dest, 100))
        self.assertFalse(self.dest.exists())
        self.assertTrue(upload.closed)

    def test_oversized_upload_leaves_no_file(self):
        upload = FakeUpload(b"12345678")
        with self.assertRaises(UploadTooLarge):
            asyncio.run(store_upload(upload, self.dest, 7))
        self.assertFalse(self.dest.exists())
        self.assertEqual(list(self.dest.parent.iterdir()), [])

    def test_interrupted_upload_removes_partial_file(self):
        upload = FakeUpload(b"1234567890", fail_after=4)
        with self.assertRaises(OSError):
            asyncio.run(store_upload(upload, self.dest, 100))
        self.assertFalse(self.dest.exists())
        self.assertEqual(list(self.dest.parent.iterdir()), [])


class JobPersistenceTest(unittest.TestCase):
    def test_failed_save_preserves_previous_record(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            job = Job.new("old.zip")
            save(directory, job)
            original = (directory / f"{job.id}.json").read_bytes()
            job.meta["unserializable"] = object()
            with self.assertRaises(TypeError):
                save(directory, job)
            self.assertEqual((directory / f"{job.id}.json").read_bytes(), original)
            self.assertEqual(list(directory.glob("*.tmp")), [])

    def test_corrupt_record_does_not_hide_valid_jobs(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            job = Job.new("book.zip")
            save(directory, job)
            (directory / "broken.json").write_text("{", encoding="utf-8")
            self.assertEqual([item.id for item in list_all(directory)], [job.id])

    def test_mismatched_record_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            job = Job.new("book.zip")
            save(directory, job)
            (directory / f"{job.id}.json").rename(directory / "other.json")
            with self.assertRaises(ValueError):
                load(directory, "other")


if __name__ == "__main__":
    unittest.main()
