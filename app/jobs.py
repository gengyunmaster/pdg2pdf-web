"""Job model and JSON persistence.

State machine: queued -> running -> done | error
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Job:
    id: str
    filename: str          # stored upload file name (sanitized)
    status: str = "queued"
    created: float = field(default_factory=time.time)
    finished: float | None = None
    error: str | None = None
    result: str | None = None   # file name in RESULT_DIR when done
    meta: dict = field(default_factory=dict)

    @staticmethod
    def new(filename: str) -> "Job":
        return Job(id=uuid.uuid4().hex, filename=filename)


def save(job_dir: Path, job: Job) -> None:
    """Atomically replace a job record so readers never see partial JSON."""
    job_dir.mkdir(parents=True, exist_ok=True)
    path = job_dir / f"{job.id}.json"
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=job_dir,
            prefix=f".{job.id}.", suffix=".tmp", delete=False,
        ) as f:
            tmp_name = f.name
            json.dump(asdict(job), f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_name, path)
    finally:
        if tmp_name is not None:
            Path(tmp_name).unlink(missing_ok=True)


def load(job_dir: Path, job_id: str) -> Job:
    data = json.loads((job_dir / f"{job_id}.json").read_text(encoding="utf-8"))
    job = Job(**data)
    if job.id != job_id:
        raise ValueError("job record ID does not match its file name")
    return job


def list_all(job_dir: Path, limit: int = 50) -> list[Job]:
    jobs = []
    for path in job_dir.glob("*.json"):
        try:
            jobs.append(load(job_dir, path.stem))
        except (OSError, ValueError, TypeError):
            continue
    jobs.sort(key=lambda j: j.created, reverse=True)
    return jobs[:limit]
