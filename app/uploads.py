"""Streaming upload storage with size enforcement and failure rollback."""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Protocol


class Upload(Protocol):
    async def read(self, size: int = -1) -> bytes: ...

    async def close(self) -> None: ...


class EmptyUpload(ValueError):
    pass


class UploadTooLarge(ValueError):
    pass


async def store_upload(file: Upload, dest: Path, max_bytes: int) -> int:
    """Store an upload atomically and remove partial data on every failure."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_name: str | None = None
    written = 0
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=dest.parent, prefix=f".{dest.name}.",
            suffix=".tmp", delete=False,
        ) as f:
            tmp_name = f.name
            while chunk := await file.read(1 << 20):
                written += len(chunk)
                if written > max_bytes:
                    raise UploadTooLarge("upload too large")
                await asyncio.to_thread(f.write, chunk)
        os.replace(tmp_name, dest)
        tmp_name = None
        if written == 0:
            raise EmptyUpload("empty upload")
        return written
    finally:
        await file.close()
        if tmp_name is not None:
            Path(tmp_name).unlink(missing_ok=True)
        if written == 0 or written > max_bytes:
            dest.unlink(missing_ok=True)
