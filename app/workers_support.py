"""Shared helper: locate the directory that holds a book's pages."""
from __future__ import annotations

import os
from pathlib import Path

from .archives import Extraction, find_pdg_files


def book_root_or_raise(extracted: Extraction) -> Path:
    pdgs = find_pdg_files(extracted.extract_dir)
    if not pdgs:
        raise RuntimeError("no PDG files found in the archive")
    return Path(os.path.commonpath([str(p.parent) for p in pdgs]))


class FallbackToWine(Exception):
    """The native engine cannot handle this book; retry with the wrapper."""
