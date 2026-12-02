"""Converter backends (worker interface).

A converter turns an extracted PDG book directory into a single PDF file.
WinePdg2PicConverter drives the original freeware under Wine; the native
engine implements the same interface without the original program.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..archives import Extraction


class Converter(Protocol):
    name: str

    async def convert(self, extracted: Extraction, out_dir: Path,
                      ocr: bool = False) -> Path:
        """Produce a PDF at out_dir and return its path. Raise on failure.
        `ocr` requests a hidden searchable text layer when supported."""
        ...
