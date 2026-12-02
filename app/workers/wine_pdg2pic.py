"""Phase A backend: drive Pdg2Pic.exe under Wine/Xvfb via the Win32 driver.

Flow per conversion job:
  1. Copy the deployer-provided Pdg2Pic.exe into a writable per-job staging
     dir (the app writes Pdg2Pic.ini / logs next to its own executable).
  2. Locate the directory that actually holds the PDG files (archives often
     nest a top-level folder).
  3. Run driver/pgdrive.exe under Wine: it sets the source-folder edit
     control, clicks the start button, watches for the output PDF and
     dismisses completion/error popups.
  4. Collect the produced PDF. The app's default "target = source folder"
     setting means the PDF appears next to the PDG files.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import uuid
from pathlib import Path

from ..archives import Extraction, find_pdg_files
from ..config import PDG2PIC_EXE
from ..workers_support import book_root_or_raise

DRIVER = Path(__file__).resolve().parents[2] / "driver" / "pdgdrive.exe"
TIMEOUT = int(os.environ.get("PDG2PDF_CONVERT_TIMEOUT", "1800"))





_IMG_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}


async def _apply_ocr(result: Path, enabled: bool) -> Path:
    if enabled:
        from engine.ocr import ocr_pdf

        await asyncio.to_thread(ocr_pdf, result)
    return result


def _book_root_lenient(extracted: Extraction) -> Path:
    """Common root of the book files (may contain images or PDFs)."""
    pdgs = find_pdg_files(extracted.extract_dir)
    files = [p for p in extracted.extract_dir.rglob("*") if p.is_file()]
    if not files:
        raise RuntimeError("archive is empty")
    selected = pdgs or files
    return Path(os.path.commonpath([str(p.parent) for p in selected]))


def _prepare_book(book: Path):
    """Return a Path to a ready-made PDF when the archive already is one;
    otherwise rename image pages to .pdg (Pdg2Pic reads them natively)."""
    if find_pdg_files(book):
        return None
    pdfs = sorted((p for p in book.rglob("*.pdf") if p.is_file()),
                  key=lambda p: p.stat().st_size, reverse=True)
    if pdfs:
        return pdfs[0]
    imgs = sorted(p for p in book.rglob("*")
                  if p.is_file() and p.suffix.lower() in _IMG_EXTS)
    if imgs:
        for p in imgs:
            target = p.with_suffix(".pdg")
            if not target.exists():
                p.rename(target)
        return None
    raise RuntimeError("no PDG files found in the archive")


class WinePdg2PicConverter:
    name = "wine_pdg2pic"

    async def convert(self, extracted: Extraction, out_dir: Path,
                      ocr: bool = False) -> Path:
        if not PDG2PIC_EXE.exists():
            raise RuntimeError(
                f"Pdg2Pic.exe not found at {PDG2PIC_EXE}. Obtain it from the "
                "author's distribution page (see README) or set PDG2PIC_EXE."
            )
        if not DRIVER.exists():
            raise RuntimeError(f"driver not built: {DRIVER} (run 'make -C driver')")

        direct = _prepare_book(_book_root_lenient(extracted))
        if direct is not None:
            result = out_dir / "book.pdf"
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(direct, result)
            print(f"[worker] archive already contains a PDF: {direct}", flush=True)
            return await _apply_ocr(result, ocr)
        book = book_root_or_raise(extracted)
        print(f"[worker] book root: {book}", flush=True)
        stage = out_dir.parent / "wine"
        stage.mkdir(parents=True, exist_ok=True)
        exe = stage / "Pdg2Pic.exe"
        shutil.copyfile(PDG2PIC_EXE, exe)
        # the driver launches Pdg2Pic.exe from its own directory
        driver = stage / "pdgdrive.exe"
        shutil.copyfile(DRIVER, driver)

        # Stage the book as a REAL directory on the Wine desktop: the
        # driver's tree walk picks it there (Wine's folder picker does not
        # enumerate drive contents, and symlinks break path resolution).
        name = f"pdgbook_{uuid.uuid4().hex[:8]}"
        desk = Path(env_wineprefix()) / "drive_c/users/root/Desktop"
        desk.mkdir(parents=True, exist_ok=True)
        staged = desk / name
        staged.mkdir()
        for f in book.rglob("*"):
            if not f.is_file():
                continue
            target = staged / f.relative_to(book)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(f, target)
            except OSError:
                shutil.copyfile(f, target)
        # The app writes "<source folder name>.pdf" into the user profile
        # dir; the driver searches both locations and reports the real one.
        print(f"[worker] staged: {staged}", flush=True)
        env = dict(os.environ)
        env.setdefault("WINEDEBUG", "-1")
        cmd = ["wine", str(driver), "--src", str(staged),
               "--pdf", str(staged / f"{name}.pdf"),
               "--home", os.environ.get("HOME", "/root"),
               "--name", name, "--timeout", str(TIMEOUT)]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=stage,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), TIMEOUT + 120)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
                raise RuntimeError("conversion timed out") from None
        finally:
            await asyncio.to_thread(subprocess_wineserver_kill, env)
            shutil.rmtree(staged, ignore_errors=True)

        print("[worker] driver finished", flush=True)
        text = out.decode("utf-8", "replace") if out else ""
        pdf_line = next(
            (l for l in text.splitlines()
             if l.startswith("PDF=") or l.startswith("COLLECT=")),
            None,
        )
        if proc.returncode != 0 or not pdf_line:
            tail_txt = "\n".join(text.splitlines()[-10:])
            raise RuntimeError(
                f"pdgdrive failed (rc={proc.returncode}): {tail_txt}"
            )
        collect = stage / "result.pdf"
        if collect.exists():
            pdf = collect
        elif pdf_line.startswith("PDF="):
            pdf = await _locate_pdf(wine_path_to_unix(pdf_line[4:]), staged)
        else:
            raise RuntimeError("pdgdrive reported a result that does not exist")
        result = out_dir / "book.pdf"
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pdf, result)
        # remove the PDF from the wine profile dir (best effort)
        try:
            pdf.unlink()
        except OSError:
            pass
        return await _apply_ocr(result, ocr)




async def _locate_pdf(reported: Path, staged: Path) -> Path:
    """Return the newest PDF among the reported path and the known output
    locations (the driver reports wine paths; the app writes next to the
    source folder or into the unix home)."""
    import time

    cands = [reported, Path.home() / reported.name, staged / reported.name]
    best, best_mt = None, -1.0
    deadline = time.time() + 10
    while time.time() < deadline:
        for c in cands:
            try:
                mt = c.stat().st_mtime
            except OSError:
                continue
            if mt > best_mt:
                best, best_mt = c, mt
        if best is not None:
            return best
        await asyncio.sleep(0.5)
    raise RuntimeError(f"pdgdrive reported {reported} but no PDF appeared")


def env_wineprefix() -> str:
    return os.environ.get("WINEPREFIX", str(Path.home() / ".wine"))




def wine_path_to_unix(p: str) -> Path:
    """Convert a Windows path returned by the driver to a host path."""
    if len(p) >= 3 and p[1] == ":" and p[2] == "\\":
        drive, rest = p[0].lower(), p[3:]
        rel = Path(rest.replace("\\", "/"))
        if drive == "z":
            return Path("/") / rel
        return Path(env_wineprefix()) / f"drive_{drive}" / rel
    return Path(p)


def subprocess_wineserver_kill(env: dict) -> None:
    """Best-effort cleanup so a crashed app cannot poison the next job."""
    try:
        subprocess.run(["wineserver", "-k"], env=env, timeout=15,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
