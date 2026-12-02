"""Worker scheduling and fallback regression tests."""
from __future__ import annotations

import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.archives import Extraction  # noqa: E402
from app.workers.native_engine import NativeEngineConverter  # noqa: E402
from app.workers_support import (  # noqa: E402
    FallbackToWine, book_root_or_raise,
)
from engine.pdgspec import list_pages  # noqa: E402


class BookRootTest(unittest.TestCase):
    def test_chapter_directories_share_one_book_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("chapter-a/000002.pdg", "chapter-b/000001.pdg"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"page")
            extracted = Extraction(root / "book.zip", "zip", root, None, 2)
            self.assertEqual(book_root_or_raise(extracted), root)
            self.assertEqual(
                [path.name for path in list_pages(root)],
                ["000001.pdg", "000002.pdg"],
            )

    def test_plain_image_pages_are_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "chapter").mkdir()
            (root / "chapter" / "000001.png").write_bytes(b"image")
            extracted = Extraction(root / "book.zip", "zip", root, None, 1)
            self.assertEqual(book_root_or_raise(extracted), root / "chapter")


class NativeWorkerTest(unittest.TestCase):
    def test_no_native_pages_emits_fallback_signal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            extracted = Extraction(root / "book.zip", "zip", root, None, 0)
            with self.assertRaises(FallbackToWine):
                asyncio.run(NativeEngineConverter().convert(extracted, root / "out"))

    def test_cpu_work_is_offloaded_from_event_loop(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "000001.pdg").write_bytes(b"page")
            extracted = Extraction(root / "book.zip", "zip", root, None, 1)

            def slow_convert(_book, _result, _ocr):
                time.sleep(0.15)

            async def exercise():
                with patch(
                    "app.workers.native_engine.book_supported", return_value=True
                ), patch("app.workers.native_engine.convert_book", slow_convert):
                    task = asyncio.create_task(
                        NativeEngineConverter().convert(extracted, root / "out")
                    )
                    await asyncio.sleep(0.03)
                    self.assertFalse(task.done())
                    await task

            asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
