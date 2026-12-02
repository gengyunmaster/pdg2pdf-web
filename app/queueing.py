"""In-process asyncio job runner with JSON-persisted state.

Jobs survive a restart: state files live under DATA_DIR/jobs and a queued
job is re-run after startup. One job at a time (the wrapped application is
single-instance by design); scale by running more containers.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
import traceback
from pathlib import Path

from .archives import extract_any, load_passwords
from .config import (
    CONVERTER_BACKEND, JOB_DIR, PASSWORD_LIST_FILE, RESULT_DIR,
    UPLOAD_DIR, WORK_DIR, ensure_dirs,
)
from .jobs import Job, load, save
from .workers import get_converter

logger = logging.getLogger(__name__)


def recover_pending(job_dir: Path = JOB_DIR) -> list[str]:
    """Reset interrupted jobs and return them in their original FIFO order."""
    pending: list[Job] = []
    for jf in job_dir.glob("*.json"):
        try:
            job = load(job_dir, jf.stem)
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Ignoring unreadable job record %s: %s", jf, exc)
            continue
        if job.status in ("queued", "running"):
            job.status = "queued"
            job.finished = None
            save(job_dir, job)
            pending.append(job)
    pending.sort(key=lambda job: job.created)
    return [job.id for job in pending]


class JobRunner:
    def __init__(self, backend: str = CONVERTER_BACKEND) -> None:
        self.backend = backend
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        ensure_dirs()
        for job_id in recover_pending():
            self._queue.put_nowait(job_id)
        self._task = asyncio.create_task(self._loop(), name="job-runner")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    async def _loop(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                await self._run(job_id)
            except Exception:
                logger.exception("Job runner failed unexpectedly: %s", job_id)
            finally:
                self._queue.task_done()

    def enqueue(self, job_id: str) -> None:
        self._queue.put_nowait(job_id)

    async def _run(self, job_id: str) -> None:
        try:
            job = load(JOB_DIR, job_id)
        except (OSError, ValueError, TypeError) as exc:
            logger.error("Skipping unreadable job %s: %s", job_id, exc)
            return
        job.status = "running"
        job.error = None
        job.finished = None
        save(JOB_DIR, job)
        work = WORK_DIR / job_id
        try:
            src = UPLOAD_DIR / job.meta.get("stored", job.filename)
            passwords = load_passwords(PASSWORD_LIST_FILE)
            extracted = await asyncio.to_thread(
                extract_any, src, work / "book", passwords
            )
            backend = job.meta.get("backend", self.backend)
            ocr = bool(job.meta.get("ocr")) or None
            pdf = await get_converter(backend).convert(
                extracted, work / "out", ocr=ocr
            )
            result = RESULT_DIR / f"{job.id}.pdf"
            RESULT_DIR.mkdir(parents=True, exist_ok=True)
            os.replace(pdf, result)
            job.status = "done"
            job.result = result.name
            job.meta = {
                "archive_format": extracted.fmt,
                "archive_password_used": extracted.password is not None,
                "extracted_files": extracted.file_count,
                "backend": backend,
                "ocr": bool(job.meta.get("ocr")),
            }
        except Exception as exc:  # noqa: BLE001 - report any failure to the UI
            job.status = "error"
            job.result = None
            job.error = "".join(
                traceback.format_exception_only(type(exc), exc)
            ).strip()[:2000]
        finally:
            job.finished = time.time()
            save(JOB_DIR, job)
            shutil.rmtree(work, ignore_errors=True)


runner = JobRunner()
