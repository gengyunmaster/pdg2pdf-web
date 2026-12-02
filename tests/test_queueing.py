"""Job-runner reliability tests using the dependency-free echo backend."""
from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.jobs import Job, load, save  # noqa: E402
import app.queueing as queueing  # noqa: E402


class JobRunnerTest(unittest.TestCase):
    def run_conversion(self, global_backend: str, job_backend: str | None = None):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            job_dir = root / "jobs"
            upload_dir = root / "uploads"
            result_dir = root / "results"
            work_dir = root / "work"
            job_dir.mkdir(); upload_dir.mkdir()
            job = Job.new("book.zip")
            stored = f"{job.id}_book.zip"
            job.meta = {"stored": stored, "ocr": False}
            if job_backend is not None:
                job.meta["backend"] = job_backend
            save(job_dir, job)
            with zipfile.ZipFile(upload_dir / stored, "w") as archive:
                archive.writestr("000001.pdg", b"page")
            runner = queueing.JobRunner(global_backend)
            with patch.multiple(
                queueing, JOB_DIR=job_dir, UPLOAD_DIR=upload_dir,
                RESULT_DIR=result_dir, WORK_DIR=work_dir,
                PASSWORD_LIST_FILE=None,
            ):
                asyncio.run(runner._run(job.id))
            finished = load(job_dir, job.id)
            self.assertEqual(finished.status, "done")
            self.assertEqual(finished.meta["backend"], "echo")
            self.assertTrue((result_dir / f"{job.id}.pdf").read_bytes().startswith(b"%PDF"))
            self.assertFalse((work_dir / job.id).exists())

    def test_job_backend_overrides_global_default(self):
        self.run_conversion(global_backend="native", job_backend="echo")

    def test_legacy_job_uses_global_default(self):
        self.run_conversion(global_backend="echo")

    def test_missing_job_does_not_propagate_to_queue_loop(self):
        runner = queueing.JobRunner("echo")
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(queueing, "JOB_DIR", Path(temp)):
                with self.assertLogs(queueing.logger, level="ERROR"):
                    asyncio.run(runner._run("missing"))

    def test_unexpected_job_error_does_not_kill_queue_loop(self):
        event = asyncio.Event()

        class Runner(queueing.JobRunner):
            async def _run(self, job_id):
                if job_id == "bad":
                    raise RuntimeError("unexpected")
                event.set()

        async def exercise():
            runner = Runner("echo")
            task = asyncio.create_task(runner._loop())
            runner.enqueue("bad")
            runner.enqueue("good")
            await asyncio.wait_for(event.wait(), 1)
            self.assertFalse(task.done())
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        with self.assertLogs(queueing.logger, level="ERROR"):
            asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
