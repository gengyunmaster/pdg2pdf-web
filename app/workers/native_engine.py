"""Phase B backend: the self-developed engine (see docs/FORMAT.md)."""
from __future__ import annotations

import asyncio
from pathlib import Path

from engine.convert import UnsupportedPayload, book_supported, convert_book
from engine.imgdec import UnsupportedImage

from ..archives import Extraction
from ..workers_support import FallbackToWine, book_root_or_raise


class NativeEngineConverter:
    name = "native"

    async def convert(self, extracted: Extraction, out_dir: Path,
                      ocr: bool = False) -> Path:
        try:
            book = book_root_or_raise(extracted)
        except RuntimeError as exc:
            raise FallbackToWine(str(exc)) from exc
        if not book_supported(book):
            raise FallbackToWine("native engine does not support every page")
        result = out_dir / "book.pdf"
        try:
            await asyncio.to_thread(convert_book, book, result, ocr or None)
        except (UnsupportedPayload, UnsupportedImage) as exc:
            raise FallbackToWine(str(exc)) from exc
        return result
