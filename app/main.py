"""FastAPI application: upload, job status, download, static UI."""
from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from .cleanup import cleaner_loop
from .config import (
    CONVERTER_BACKEND, JOB_DIR, MAX_UPLOAD_BYTES, PDG2PIC_EXE, RESULT_DIR,
    UPLOAD_DIR, ensure_dirs,
)
from .jobs import Job, list_all, load, save
from .queueing import runner
from .uploads import EmptyUpload, UploadTooLarge, store_upload
from .workers import USER_BACKENDS

STATIC_DIR = Path(__file__).parent / "static"
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
_JOB_ID = re.compile(r"[0-9a-f]{12,32}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_dirs()
    await runner.start()
    cleaner = asyncio.create_task(cleaner_loop(), name="retention-cleaner")
    try:
        yield
    finally:
        cleaner.cancel()
        await runner.stop()
        await asyncio.gather(cleaner, return_exceptions=True)


app = FastAPI(title="pdg2pdf-web", version="0.1.0", lifespan=lifespan)


@app.get("/api/config")
async def client_config() -> dict:
    return {
        "default_backend": CONVERTER_BACKEND,
        "selectable_backends": list(USER_BACKENDS),
        "wine_available": PDG2PIC_EXE.is_file(),
    }


@app.post("/api/jobs")
async def create_job(
    file: UploadFile,
    ocr: str | None = Form(None),
    backend: str | None = Form(None),
) -> dict:
    if backend and backend not in USER_BACKENDS:
        await file.close()
        raise HTTPException(
            400, f"backend must be one of: {', '.join(USER_BACKENDS)}"
        )
    selected_backend = backend or CONVERTER_BACKEND
    if selected_backend == "wine_pdg2pic" and ocr == "1":
        await file.close()
        raise HTTPException(
            400, "OCR is not available with the Wine-only backend"
        )
    name = _SAFE_NAME.sub("_", Path(file.filename or "upload.bin").name)
    name = name.strip(".") or "upload.bin"
    job = Job.new(name)
    job.meta = {
        "ocr": ocr == "1",
        "backend": selected_backend,
        "stored": f"{job.id}_{name}",
    }
    dest = UPLOAD_DIR / job.meta["stored"]
    try:
        await store_upload(file, dest, MAX_UPLOAD_BYTES)
    except EmptyUpload as exc:
        raise HTTPException(400, str(exc)) from None
    except UploadTooLarge as exc:
        raise HTTPException(413, str(exc)) from None
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    try:
        save(JOB_DIR, job)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    runner.enqueue(job.id)
    return {
        "job_id": job.id, "status": job.status, "backend": selected_backend,
    }


@app.get("/api/jobs")
async def jobs() -> dict:
    records = await asyncio.to_thread(list_all, JOB_DIR)
    return {"jobs": [vars(j) for j in records]}


@app.get("/api/jobs/{job_id}")
async def job_status(job_id: str) -> dict:
    if not _JOB_ID.fullmatch(job_id):
        raise HTTPException(404, "job not found")
    try:
        return vars(await asyncio.to_thread(load, JOB_DIR, job_id))
    except (FileNotFoundError, NotADirectoryError):
        raise HTTPException(404, "job not found") from None


@app.get("/api/jobs/{job_id}/download")
async def download(job_id: str) -> FileResponse:
    job = await job_status(job_id)
    if job["status"] != "done" or not job["result"]:
        raise HTTPException(409, "job has no result yet")
    result = Path(job["result"])
    if result.name != job["result"]:
        raise HTTPException(410, "result was cleaned up")
    path = RESULT_DIR / result
    if not path.is_file():
        raise HTTPException(410, "result was cleaned up")
    download_name = f"{Path(job['filename']).stem or 'book'}.pdf"
    return FileResponse(
        path, media_type="application/pdf", filename=download_name
    )


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")
