"""Retention cleanup for uploads, results, job records and stale work dirs.

Uploaded archives, produced PDFs and job metadata are kept for
PDG2PDF_RETENTION_HOURS (default 24) after a job finishes, then deleted by
a periodic sweep. Set the retention to 0 to keep everything forever.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
from pathlib import Path

from .config import JOB_DIR, RESULT_DIR, UPLOAD_DIR, WORK_DIR

logger = logging.getLogger(__name__)
SWEEP_INTERVAL_S = 1800


def retention_hours() -> float:
    return float(os.environ.get("PDG2PDF_RETENTION_HOURS", "24"))


def _stored_name(job: dict) -> str | None:
    meta = job.get("meta")
    name = meta.get("stored") if isinstance(meta, dict) else None
    name = name or job.get("filename")
    if not isinstance(name, str) or not name or Path(name).name != name:
        return None
    return name


def _unlink(path: Path) -> int:
    try:
        path.unlink()
        return 1
    except FileNotFoundError:
        return 0
    except OSError:
        logger.warning("Could not delete expired file: %s", path, exc_info=True)
        return 0


def cleanup_once(
    now: float | None = None,
    job_dir: Path = JOB_DIR,
    upload_dir: Path = UPLOAD_DIR,
    result_dir: Path = RESULT_DIR,
    work_dir: Path = WORK_DIR,
    ttl_hours: float | None = None,
) -> int:
    """Delete expired artifacts and return the number of paths removed."""
    ttl = retention_hours() if ttl_hours is None else ttl_hours
    if ttl <= 0:
        return 0
    now = time.time() if now is None else now
    horizon = ttl * 3600
    deleted = 0
    records: list[tuple[Path, dict]] = []
    referenced_uploads: set[str] = set()
    referenced_results: set[str] = set()
    active_work: set[str] = set()

    for jf in job_dir.glob("*.json"):
        try:
            job = json.loads(jf.read_text(encoding="utf-8"))
            if not isinstance(job, dict):
                raise ValueError("job record must be an object")
        except (OSError, ValueError):
            logger.warning("Ignoring unreadable job record: %s", jf)
            continue
        records.append((jf, job))
        stored = _stored_name(job)
        if stored:
            referenced_uploads.add(stored)
        referenced_results.add(f"{jf.stem}.pdf")
        if job.get("status") in ("queued", "running"):
            active_work.add(jf.stem)

    for jf, job in records:
        if job.get("status") not in ("done", "error"):
            continue
        ref = job.get("finished") or job.get("created") or 0
        if not isinstance(ref, (int, float)) or now - ref <= horizon:
            continue
        stored = _stored_name(job)
        if stored:
            deleted += _unlink(upload_dir / stored)
        deleted += _unlink(result_dir / f"{jf.stem}.pdf")
        deleted += _unlink(jf)
        referenced_uploads.discard(stored)
        referenced_results.discard(f"{jf.stem}.pdf")

    for directory, referenced in (
        (upload_dir, referenced_uploads), (result_dir, referenced_results),
    ):
        for path in directory.glob("*"):
            try:
                if (path.is_file() and path.name not in referenced
                        and now - path.stat().st_mtime > horizon):
                    deleted += _unlink(path)
            except OSError:
                logger.warning("Could not inspect orphan: %s", path, exc_info=True)

    for path in work_dir.glob("*"):
        try:
            if (path.name not in active_work
                    and now - path.stat().st_mtime > horizon):
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
                deleted += 1
        except OSError:
            logger.warning("Could not delete stale work path: %s", path,
                           exc_info=True)
    return deleted


async def cleaner_loop(interval_s: int = SWEEP_INTERVAL_S) -> None:
    while True:
        await asyncio.sleep(interval_s)
        try:
            await asyncio.to_thread(cleanup_once)
        except Exception:
            logger.exception("Retention sweep failed")
