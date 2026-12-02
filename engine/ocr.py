"""OCR hidden-text layers for native pages and existing PDF documents.

Tesseract and poppler-utils are required whenever OCR is requested. Existing
PDFs are rendered page by page and merged with invisible text overlays;
native image pages use the same recognizer without an in-process JPEG decoder.
"""
from __future__ import annotations

import io
import logging
import os
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .pdfdoc import ContentPage, Page, write_pdf

logger = logging.getLogger(__name__)


class OcrError(RuntimeError):
    pass


@dataclass
class Word:
    x: float
    y: float
    size: float
    text: str


def _require_tools() -> None:
    missing = [name for name in ("pdftoppm", "tesseract")
               if not shutil.which(name)]
    if missing:
        raise OcrError(f"OCR tools are not installed: {', '.join(missing)}")


def _run(command: list[str], timeout: int, text: bool = False):
    try:
        proc = subprocess.run(
            command, capture_output=True, timeout=timeout, text=text,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrError(f"{command[0]} failed: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr if text else proc.stderr.decode("utf-8", "replace")
        detail = "\n".join(detail.splitlines()[-8:])
        raise OcrError(f"{command[0]} failed (rc={proc.returncode}): {detail}")
    return proc


def _render_pdf_page(
    pdf_path: Path, tmpdir: Path, page_number: int, dpi: int
) -> Path:
    prefix = tmpdir / "render"
    _run([
        "pdftoppm", "-f", str(page_number), "-l", str(page_number),
        "-r", str(dpi), "-gray", "-png", "-singlefile",
        str(pdf_path), str(prefix),
    ], timeout=180)
    output = prefix.with_suffix(".png")
    if not output.is_file():
        raise OcrError("pdftoppm did not produce a page image")
    return output


def _render_gray(page: Page, tmpdir: str) -> Path:
    pdf_path = Path(tmpdir) / "page.pdf"
    pdf_path.write_bytes(write_pdf([page]))
    return _render_pdf_page(
        pdf_path, Path(tmpdir), 1, max(72, round(page.dpi))
    )


def _png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as rendered:
        header = rendered.read(24)
    if len(header) < 24 or not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise OcrError("pdftoppm produced an invalid PNG")
    return struct.unpack(">II", header[16:24])


def _tsv_words(tsv: str, w_px: int, h_px: int, w_pt: float,
               h_pt: float) -> list[Word]:
    if not w_px or not h_px:
        return []
    sx, sy = w_pt / w_px, h_pt / h_px
    out: list[Word] = []
    for line in tsv.splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        try:
            left, top, width, height = (int(f[6]), int(f[7]),
                                        int(f[8]), int(f[9]))
        except ValueError:
            continue
        out.append(Word(left * sx,
                        h_pt - (top + height) * sy,
                        max(4.0, height * sy),
                        "\t".join(f[11:]).strip()))
    return out


def _ocr_image(image: Path, langs: str, width_pt: float,
               height_pt: float) -> list[Word]:
    render_width, render_height = _png_size(image)
    proc = _run(
        ["tesseract", str(image), "stdout", "-l", langs, "tsv"],
        timeout=300, text=True,
    )
    return _tsv_words(proc.stdout, render_width, render_height,
                      width_pt, height_pt)


def _escape_text(text: str) -> bytes:
    raw = text.encode("utf-16-be", "replace")
    raw = raw.replace(b"\\", b"\\\\")
    raw = raw.replace(b"(", b"\\(")
    raw = raw.replace(b")", b"\\)")
    return raw


def _hidden_text_stream(words: list[Word]) -> bytes | None:
    if not words:
        return None
    parts = [b"BT", b"/F1 10 Tf", b"3 Tr"]
    for word in words:
        head = f"1 0 0 1 {word.x:.1f} {word.y:.1f} Tm /F1 {word.size:.1f} Tf ("
        parts.append(head.encode("latin-1") + _escape_text(word.text) + b") Tj")
    parts.append(b"ET")
    return b"\n".join(parts)


def ocr_page(page: Page, langs: str = "chi_sim+eng") -> bytes | None:
    """Return hidden PDF content, or None when a page contains no words."""
    _require_tools()
    width_pt = page.width_px * 72.0 / page.dpi
    height_pt = page.height_px * 72.0 / page.dpi
    with tempfile.TemporaryDirectory() as tmp:
        image = _render_gray(page, tmp)
        words = _ocr_image(image, langs, width_pt, height_pt)
    return _hidden_text_stream(words)


def ocr_pdf(
    source: Path,
    destination: Path | None = None,
    langs: str = "chi_sim+eng",
    dpi: int = 300,
) -> int:
    """OCR every page of an existing PDF and atomically write the result.

    Original image streams are retained. Returns the number of pages for
    which a nonempty text layer was added.
    """
    _require_tools()
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as exc:
        raise OcrError("pypdf is required to OCR an existing PDF") from exc

    source = Path(source)
    destination = source if destination is None else Path(destination)
    reader = PdfReader(source)
    writer = PdfWriter()
    writer.clone_document_from_reader(reader)
    recognized_pages = 0
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for index in range(len(reader.pages)):
            page = writer.pages[index]
            if page.rotation:
                page.transfer_rotation_to_content()
            width_pt = float(page.mediabox.width)
            height_pt = float(page.mediabox.height)
            page_root = root / str(index)
            page_root.mkdir()
            image = _render_pdf_page(source, page_root, index + 1, dpi)
            words = _ocr_image(image, langs, width_pt, height_pt)
            content = _hidden_text_stream(words)
            if content is None:
                continue
            overlay_bytes = write_pdf([
                ContentPage(width_pt, height_pt, content),
            ])
            overlay = PdfReader(io.BytesIO(overlay_bytes)).pages[0]
            page.merge_page(overlay, over=True)
            recognized_pages += 1

    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        dir=destination.parent, prefix=".ocr-", suffix=".pdf"
    )
    os.close(fd)
    try:
        with open(temporary, "wb") as output:
            writer.write(output)
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)
    logger.info("OCR added text to %d of %d PDF pages",
                recognized_pages, len(reader.pages))
    return recognized_pages
