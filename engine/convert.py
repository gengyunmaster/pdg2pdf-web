"""Engine orchestration: a folder of PDG pages -> one PDF.

JPEG, PNG, bitonal TIFF, DjVu, and observed V2 00/02/03/04/05/11/1A/AA/AB
payloads are handled natively. PDF fragments are merged with pypdf. Other
containers and text-type books raise UnsupportedPayload for fallback.
"""
from __future__ import annotations

import copy
import io
import os
import pickle
import struct
import sys
import tempfile
import zlib
from pathlib import Path

from .imgdec import UnsupportedImage, jpeg_details, png_decode, tiff_decode
from .pdfdoc import ImageLayer, OutlineEntry, Page, TextPage, write_pdf_file
from .pdgspec import default_bookmarks, list_pages, sniff, sniff_file

SPOOL_THRESHOLD = 256 * 1024 * 1024


class UnsupportedPayload(Exception):
    def __init__(self, path: Path, kind: str | None):
        self.path = path
        self.kind = kind
        super().__init__(f"unsupported payload {kind or 'unknown'}: {path.name}")


def _strip_app14(data: bytes) -> bytes:
    """Remove APP14 (Adobe) segments, as the reference tool does when
    embedding JPEGs into PDF."""
    out = bytearray(data[:2])
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            out += data[pos:pos + 2]
            pos += 2
            continue
        (length,) = struct.unpack_from(">H", data, pos + 2)
        seg = data[pos:pos + 2 + length]
        if marker != 0xEE:
            out += seg
        pos += 2 + length
        if marker == 0xDA:
            out += data[pos:]
            break
    return bytes(out)


def _jpeg_page(data: bytes) -> Page:
    w, h, dpi, components = jpeg_details(data)
    if components == 1:
        colorspace = "/DeviceGray"
    elif components == 3:
        colorspace = "/DeviceRGB"
    else:
        raise UnsupportedImage(f"unsupported JPEG components={components}")
    return Page(w, h, dpi, colorspace, 8,
                _strip_app14(data), "/DCTDecode")


def _v2_layers(data: bytes) -> list[ImageLayer]:
    from .pdgccitt import _layers

    return [
        ImageLayer(_jpeg_page(layer.data), layer.x, layer.y,
                   layer.width, layer.height)
        for layer in _layers(data)
    ]


def _attach_v2_layers(page: Page, container: bytes | None) -> Page:
    if container is not None and container[0x15]:
        page.layers = _v2_layers(container)
    return page


def _v2_bitonal_page(data: bytes) -> Page:
    from .ccitt import encode_g4
    from .pdgccitt import decode_v2_bitonal

    decoded = decode_v2_bitonal(data)
    width, height = decoded.width, decoded.height
    g4 = encode_g4(decoded.pixels, width, height)
    parms = f"<< /K -1 /Columns {width} /Rows {height} /BlackIs1 true >>"
    page = Page(width, height, 300, "/DeviceGray", 1, g4,
                "/CCITTFaxDecode", decode_parms=parms)
    page.layers = _v2_layers(data)
    return page


def _tiff_page(data: bytes) -> Page:
    from .ccitt import encode_g4
    width, height, dpi, pixels = tiff_decode(data)
    g4 = encode_g4(pixels, width, height)
    parms = f"<< /K -1 /Columns {width} /Rows {height} /BlackIs1 true >>"
    return Page(width, height, dpi, "/DeviceGray", 1, g4,
                "/CCITTFaxDecode", decode_parms=parms)


def _djvu_page(data: bytes) -> Page:
    from .djvu import djvu_decode
    width, height, dpi, colorspace, bits, pixels = djvu_decode(data)
    if bits == 1:
        from .ccitt import encode_g4
        stream = encode_g4(pixels, width, height)
        parms = f"<< /K -1 /Columns {width} /Rows {height} /BlackIs1 true >>"
        return Page(width, height, dpi, colorspace, bits, stream,
                    "/CCITTFaxDecode", decode_parms=parms)
    return Page(width, height, dpi, colorspace, bits, zlib.compress(pixels),
                "/FlateDecode")


def _load_page(path: Path) -> Page:
    data = path.read_bytes()
    container = None
    if data.startswith(b"HH"):
        container = data
        from .pdgccitt import is_v2_bitonal
        if is_v2_bitonal(data):
            try:
                return _v2_bitonal_page(data)
            except ValueError as exc:
                raise UnsupportedPayload(path, "v2-bitonal") from exc
        if data[0x0F] == 0x00:
            from .pdgccitt import extract_v2_00_payload
            try:
                data = extract_v2_00_payload(data)
            except ValueError as exc:
                raise UnsupportedPayload(path, "v2-00") from exc
        elif data[0x0F] in (0x03, 0x04, 0x05):
            from .pdgccitt import decrypt_v2_tea
            try:
                data = decrypt_v2_tea(data)
            except ValueError as exc:
                raise UnsupportedPayload(path, "v2-tea") from exc
        elif data[0x0F] == 0xAB:
            from .pdgdeal import decrypt_ab_payload
            try:
                data = decrypt_ab_payload(data)
            except ValueError as exc:
                raise UnsupportedPayload(path, "ab-payload") from exc
        else:
            from .pdgdeal import (
                decrypt_aa_djvu, decrypt_aa_jpeg, is_aa_djvu, is_aa_jpeg,
            )
            if is_aa_djvu(data):
                try:
                    data = decrypt_aa_djvu(data)
                except ValueError as exc:
                    raise UnsupportedPayload(path, "aa-djvu") from exc
            elif not is_aa_jpeg(data):
                raise UnsupportedPayload(path, "encrypted-v2")
            else:
                try:
                    data = decrypt_aa_jpeg(data)
                except ValueError as exc:
                    raise UnsupportedPayload(path, "aa-jpeg") from exc
    kind = sniff(data[:16])
    if kind == "jpeg":
        return _attach_v2_layers(_jpeg_page(data), container)
    if kind == "png":
        w, h, dpi, cs, bits, raw = png_decode(data)
        if bits == 1:
            from .ccitt import encode_g4  # noqa: PLC0415
            g4 = encode_g4(raw, w, h)
            parms = f"<< /K -1 /Columns {w} /Rows {h} /BlackIs1 true >>"
            return _attach_v2_layers(
                Page(w, h, dpi, cs, 1, g4, "/CCITTFaxDecode",
                     decode_parms=parms), container)
        return _attach_v2_layers(
            Page(w, h, dpi, cs, bits, zlib.compress(raw), "/FlateDecode"), container)
    if kind == "tiff":
        return _attach_v2_layers(_tiff_page(data), container)
    if kind == "djvu":
        return _attach_v2_layers(_djvu_page(data), container)
    raise UnsupportedPayload(path, kind)




def _normalize_width(pages: list[Page]) -> None:
    """Scale per-page dpi so every page has the same width in points
    (the reference tool keeps one page width per book)."""
    if not pages:
        return
    max_w = max(pg.width_px * 72.0 / pg.dpi for pg in pages)
    for pg in pages:
        pg.dpi = pg.width_px * 72.0 / max_w


def book_supported(src_dir: Path) -> bool:
    """True for supported images and observed V2 00/02/03/04/05/11/1A/AA/AB payloads."""
    pages = list_pages(src_dir)
    if not pages:
        return False
    for page in pages:
        if sniff_file(page) in ("jpeg", "png", "tiff", "djvu"):
            continue
        with page.open("rb") as source:
            header = source.read(140)
        from .pdgdeal import is_aa_djvu, is_aa_jpeg
        from .pdgccitt import is_v2_bitonal
        from .pdgfrag import is_pdf_fragment
        if is_pdf_fragment(header):
            continue
        if is_aa_jpeg(header) or is_aa_djvu(header) or is_v2_bitonal(header):
            continue
        if (len(header) >= 140
                and ((header[0x0E] == 0x4A and header[0x0F] in (0x00, 0x03, 0x04))
                     or (header[0x0E] == 0x44 and header[0x0F] == 0x05)
                     or (header[0x0E] in (0x44, 0x4A)
                         and header[0x0F] == 0xAB))):
            continue
        return False
    return True




def _bookinfo_lines(src_dir: Path) -> list[str]:
    """BookInfo.dat rendered as plain text lines (GBK ini metadata)."""
    for name in ("BookInfo.dat", "bookinfo.dat"):
        p = src_dir / name
        if p.exists():
            try:
                text = p.read_bytes().decode("gb18030", "replace")
            except OSError:
                return []
            lines = [l.strip() for l in text.replace("\r", "").split("\n")]
            return [l for l in lines if l]
    return []


def _convert_pdf_fragments(src_dir: Path, out_pdf: Path,
                           pages_src: list[Path], ocr: bool) -> int:
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise UnsupportedPayload(src_dir, "pypdf-missing") from exc
    from .pdgfrag import decrypt_pdf_fragment
    from .pdfdoc import write_pdf

    writer = PdfWriter()
    sources = []
    for path in pages_src:
        try:
            pdf = decrypt_pdf_fragment(path.read_bytes())
            stream = io.BytesIO(pdf)
            reader = PdfReader(stream)
        except (PdfReadError, ValueError) as exc:
            raise UnsupportedPayload(path, "pdf-fragment") from exc
        if reader.is_encrypted:
            raise UnsupportedPayload(path, "encrypted-pdf-fragment")
        if not len(reader.pages):
            raise UnsupportedPayload(path, "empty-pdf-fragment")
        writer.append(reader, import_outline=True)
        sources.append((stream, reader))

    info = _bookinfo_lines(src_dir)
    if info:
        if len(writer.pages):
            first = writer.pages[0]
            width, height = float(first.mediabox.width), float(first.mediabox.height)
        else:
            width, height = 595.0, 842.0
        stream = io.BytesIO(write_pdf([
            TextPage(info, width_pt=width, height_pt=height)
        ]))
        reader = PdfReader(stream)
        writer.add_page(reader.pages[0])
        sources.append((stream, reader))

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    with out_pdf.open("wb") as output:
        writer.write(output)
    page_count = len(writer.pages)
    if ocr:
        from .ocr import ocr_pdf
        ocr_pdf(out_pdf)
    return page_count


def convert_book(src_dir: Path, out_pdf: Path,
                 ocr: bool | None = None) -> int:
    if ocr is None:
        ocr = os.environ.get("PDG2PDF_OCR", "") == "1"
    pages_src = list_pages(src_dir)
    if not pages_src:
        raise UnsupportedPayload(src_dir, None)
    from .pdgfrag import is_pdf_fragment
    fragment_flags = []
    for path in pages_src:
        with path.open("rb") as source:
            fragment_flags.append(is_pdf_fragment(source.read(140)))
    if any(fragment_flags):
        if not all(fragment_flags):
            path = pages_src[fragment_flags.index(False)]
            raise UnsupportedPayload(path, "mixed-pdf-fragments")
        return _convert_pdf_fragments(src_dir, out_pdf, pages_src, ocr)
    spool = sum(path.stat().st_size for path in pages_src) >= SPOOL_THRESHOLD
    with tempfile.TemporaryDirectory(prefix="pdg-spool-") as temp:
        pages: list[Page] = []
        for p in pages_src:
            pg = _load_page(p)
            if ocr:
                from .ocr import ocr_page  # noqa: PLC0415
                layer = ocr_page(pg)
                if layer:
                    pg.extra_content = layer
            if spool:
                spool_path = Path(temp) / f"{len(pages)}.page"
                with spool_path.open("wb") as output:
                    pickle.dump(pg, output, protocol=5)
                metadata = copy.copy(pg)
                metadata.stream = b""
                metadata.layers = None
                metadata.extra_content = None
                metadata._spool = str(spool_path)
                metadata._spool_cjk = bool(pg.extra_content)
                pg = metadata
            pages.append(pg)
        _normalize_width(pages)
        info = _bookinfo_lines(src_dir)
        if info and pages:
            pages.append(TextPage(info, width_pt=pages[0].width_px * 72.0 / pages[0].dpi,
                                  height_pt=pages[0].height_px * 72.0 / pages[0].dpi))
        outlines = []
        bc = None
        for name in ("bookcontents.dat", "catalog.dat"):
            cand = src_dir / name
            if cand.exists():
                bc = cand
                break
        if bc is not None:
            from .pdgspec import parse_bookcontents  # noqa: PLC0415
            outlines = parse_bookcontents(bc)
        if not outlines:
            outlines = [OutlineEntry(title, idx)
                        for title, idx in
                        default_bookmarks([p.name for p in pages_src])]
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        write_pdf_file(out_pdf, pages, outlines=outlines)
        return len(pages)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: python -m engine.convert <book_dir> <out.pdf>",
              file=sys.stderr)
        return 2
    try:
        n = convert_book(Path(argv[1]), Path(argv[2]))
    except (UnsupportedPayload, UnsupportedImage) as exc:
        print(f"engine: {exc}", file=sys.stderr)
        return 1
    print(f"engine: {n} pages -> {argv[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
