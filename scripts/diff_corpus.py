"""Differential test: the self-developed engine vs the reference (oracle)
PDFs produced by the wrapper backend.

For every archive in <inbox> with a matching oracle PDF in <oracle_dir>
(match by the original filename recorded in the run log mapping):
  - engine-supported book: convert natively and compare page count, page
    boxes (1 pt decimal-rounding tolerance), and image content in order;
  - unsupported book: report as fallback (Wine handles it).

Usage:
    python3 -m scripts.diff_corpus <inbox> <oracle_dir> <map.json>
"""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.archives import extract_any, load_passwords  # noqa: E402
from app.workers_support import book_root_or_raise  # noqa: E402
from engine.convert import book_supported, convert_book  # noqa: E402
from scripts.pdfimg import extract_images  # noqa: E402

WORDLIST = Path(__file__).resolve().parent.parent / "wordlists" / "archive-passwords.txt"


def page_boxes(pdf: bytes) -> list[tuple[float, float]]:
    return [(float(w), float(h)) for w, h in re.findall(
        rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", pdf)]


def _jpeg_normalize(raw: bytes) -> bytes:
    """Drop APP14 (Adobe) segments; the reference tool adds/removes them."""
    out = bytearray(raw[:2])
    pos = 2
    while pos + 4 <= len(raw) and raw[pos] == 0xFF:
        marker = raw[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            out += raw[pos:pos + 2]
            pos += 2
            continue
        (length,) = struct.unpack(">H", raw[pos + 2:pos + 4])
        if marker != 0xEE:
            out += raw[pos:pos + 2 + length]
        pos += 2 + length
        if marker == 0xDA:
            out += raw[pos:]
            break
    return bytes(out)


def _mask_padding(px: bytes, w: int, h: int) -> bytes:
    stride = (w + 7) // 8
    out = bytearray(px)
    pad = stride * 8 - w
    if pad:
        keep = (0xFF << pad) & 0xFF
        for y in range(h):
            out[y * stride + stride - 1] &= keep
    return bytes(out)


def _decode_ccitt(im):
    from engine.ccitt import decode_g4  # noqa: PLC0415
    w = int(im.params.get("Columns") or im.width)
    h = int(im.params.get("Rows") or im.height)
    try:
        decoded = decode_g4(im.raw, w, h)
        if im.params.get("BlackIs1") != "true":
            decoded = bytes(value ^ 0xFF for value in decoded)
        return _mask_padding(decoded, w, h)
    except (TypeError, ValueError):
        return None


def _same_image(a, b) -> bool:
    if ((a.width, a.height, a.colorspace, a.bits)
            != (b.width, b.height, b.colorspace, b.bits)):
        return False
    if "DCT" in a.filter and "DCT" in b.filter:
        return _jpeg_normalize(a.raw) == _jpeg_normalize(b.raw)
    if a.raw == b.raw:
        return True
    if "CCITT" in a.filter and "CCITT" in b.filter:
        da, db = _decode_ccitt(a), _decode_ccitt(b)
        return da is not None and da == db
    return False


def _poppler_image(pdf: Path, root: Path, page_number: int) -> tuple | None:
    """Decode one image without page scaling using Poppler's C decoder."""
    from engine.imgdec import png_decode  # noqa: PLC0415

    root.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["pdfimages", "-f", str(page_number), "-l", str(page_number),
         "-png", str(pdf), str(root / "image")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    outputs = list(root.glob("image-*.png"))
    if proc.returncode or len(outputs) != 1:
        return None
    width, height, _dpi, space, bits, pixels = png_decode(outputs[0].read_bytes())
    if bits == 1:
        pixels = _mask_padding(pixels, width, height)
    return width, height, space, bits, pixels


def compare(engine_pdf: bytes, oracle_pdf: bytes) -> dict:
    engine_boxes, oracle_boxes = page_boxes(engine_pdf), page_boxes(oracle_pdf)
    engine_images = extract_images(engine_pdf)
    oracle_images = extract_images(oracle_pdf)
    matches: list[bool] = []
    deferred: list[int] = []
    for index, (engine, oracle) in enumerate(zip(engine_images, oracle_images)):
        if "CCITT" in engine.filter and "CCITT" in oracle.filter:
            same_polarity = ((engine.params.get("BlackIs1") == "true")
                             == (oracle.params.get("BlackIs1") == "true"))
            if engine.raw == oracle.raw and same_polarity:
                matches.append(True)
            else:
                matches.append(False)
                deferred.append(index)
        else:
            matches.append(_same_image(engine, oracle))
    if deferred and shutil.which("pdfimages"):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            engine_pdf_path = root / "engine.pdf"
            oracle_pdf_path = root / "oracle.pdf"
            engine_pdf_path.write_bytes(engine_pdf)
            oracle_pdf_path.write_bytes(oracle_pdf)
            for index in deferred:
                # Both writers place one image on each image-bearing page;
                # BookInfo is a text-only appendix after all images.
                engine = _poppler_image(
                    engine_pdf_path, root / f"engine-{index}", index + 1
                )
                oracle = _poppler_image(
                    oracle_pdf_path, root / f"oracle-{index}", index + 1
                )
                matches[index] = engine is not None and engine == oracle
    elif deferred:
        for index in deferred:
            matches[index] = _same_image(engine_images[index], oracle_images[index])
    matched = sum(matches)
    streams_match = (len(engine_images) == len(oracle_images)
                     and matched == len(engine_images))
    box_deltas = [
        max(abs(engine[0] - oracle[0]), abs(engine[1] - oracle[1]))
        for engine, oracle in zip(engine_boxes, oracle_boxes)
    ]
    max_box_delta = max(box_deltas, default=0.0)
    pages_match = (len(engine_boxes) == len(oracle_boxes)
                   and max_box_delta <= 1.0)  # allow decimal rounding only
    return {
        "engine_pages": len(engine_boxes), "oracle_pages": len(oracle_boxes),
        "pages_match": pages_match,
        "boxes_exact": engine_boxes == oracle_boxes,
        "max_box_delta": max_box_delta,
        "engine_boxes": sorted(set(engine_boxes))[:3],
        "oracle_boxes": sorted(set(oracle_boxes))[:3],
        "streams_engine": len(engine_images), "streams_oracle": len(oracle_images),
        "streams_identical": matched,
        "streams_match": streams_match,
        "match": pages_match and streams_match,
    }



def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print(__doc__)
        return 2
    inbox, oracle_dir, map_path = Path(argv[1]), Path(argv[2]), Path(argv[3])
    mapping = json.loads(Path(map_path).read_text(encoding="utf-8"))
    passwords = load_passwords(WORDLIST)

    stats = Counter()

    def report(name: str, tag: str, detail: str) -> None:
        print(f"{tag:14s} {name}: {detail}", flush=True)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for arch in sorted(inbox.iterdir()):
            if not arch.is_file():
                continue
            job = mapping.get(arch.name)
            oracle = oracle_dir / f"result_{job}.pdf" if job else None
            if oracle is None or not oracle.exists():
                report(arch.name, "missing-oracle", "no reference PDF/mapping")
                stats["missing-oracle"] += 1
                continue
            dest = tmp / arch.stem
            try:
                extracted = extract_any(arch, dest, passwords)
                book_dir = book_root_or_raise(extracted)
            except Exception as exc:  # noqa: BLE001
                report(arch.name, "extract-failed", str(exc)[:120])
                stats["extract-failed"] += 1
                continue
            if not book_supported(book_dir):
                report(arch.name, "fallback-wine", "unsupported native payload")
                stats["fallback"] += 1
                continue
            out = tmp / f"{arch.stem}.engine.pdf"
            try:
                n = convert_book(book_dir, out)
            except Exception as exc:  # noqa: BLE001
                report(arch.name, "engine-error", str(exc)[:120])
                stats["engine-error"] += 1
                continue
            r = compare(out.read_bytes(), oracle.read_bytes())
            tag = "OK" if r["match"] else "MISMATCH"
            report(arch.name, tag,
                   f"pages {r['engine_pages']}/{r['oracle_pages']} "
                   f"matched-streams {r['streams_identical']}"
                   f"/{r['streams_engine']} (oracle {r['streams_oracle']})")
            stats["ok" if r["match"] else "mismatch"] += 1
    print(f"\nsummary: {dict(stats)}")
    failures = ("mismatch", "engine-error", "extract-failed", "missing-oracle")
    return 1 if any(stats[kind] for kind in failures) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
