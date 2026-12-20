"""DjVu payload decoding through the open-source DjVuLibre CLI."""
from __future__ import annotations

import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from .imgdec import UnsupportedImage, sane_dpi


def djvu_dpi(data: bytes) -> int:
    if len(data) < 30 or not data.startswith(b"AT&TFORM") or data[12:16] != b"DJVU":
        raise UnsupportedImage("only single-page DjVu documents are supported")
    position = 16
    while position + 8 <= len(data):
        kind = data[position:position + 4]
        length = struct.unpack_from(">I", data, position + 4)[0]
        body = position + 8
        if body + length > len(data):
            raise UnsupportedImage("truncated DjVu chunk")
        if kind == b"INFO":
            if length < 10:
                raise UnsupportedImage("truncated DjVu INFO chunk")
            return sane_dpi(struct.unpack_from("<H", data, body + 6)[0])
        position = body + length + (length & 1)
    raise UnsupportedImage("DjVu INFO chunk is missing")


def _pnm_token(data: bytes, position: int) -> tuple[bytes, int]:
    while True:
        while position < len(data) and data[position] in b" \t\r\n":
            position += 1
        if position < len(data) and data[position] == 0x23:
            end = data.find(b"\n", position)
            if end < 0:
                raise UnsupportedImage("invalid PNM comment")
            position = end + 1
            continue
        break
    end = position
    while end < len(data) and data[end] not in b" \t\r\n#":
        end += 1
    if end == position:
        raise UnsupportedImage("truncated PNM header")
    return data[position:end], end


def pnm_decode(data: bytes, dpi: int) -> tuple[int, int, int, str, int, bytes]:
    position = 0
    magic, position = _pnm_token(data, position)
    if magic not in (b"P4", b"P5", b"P6"):
        raise UnsupportedImage("unsupported DjVuLibre PNM output")
    width_token, position = _pnm_token(data, position)
    height_token, position = _pnm_token(data, position)
    try:
        width, height = int(width_token), int(height_token)
    except ValueError as exc:
        raise UnsupportedImage("invalid PNM dimensions") from exc
    if magic == b"P4":
        maxval = 1
    else:
        token, position = _pnm_token(data, position)
        try:
            maxval = int(token)
        except ValueError as exc:
            raise UnsupportedImage("invalid PNM maximum sample") from exc
    if not width or not height or maxval != (1 if magic == b"P4" else 255):
        raise UnsupportedImage("unsupported PNM geometry or sample range")
    if position >= len(data) or data[position] not in b" \t\r\n":
        raise UnsupportedImage("PNM header has no pixel separator")
    if data[position:position + 2] == b"\r\n":
        position += 2
    else:
        position += 1
    pixels = data[position:]
    if magic == b"P4":
        stride = (width + 7) // 8
        expected = stride * height
        colorspace, bits = "/DeviceGray", 1
    else:
        channels = 1 if magic == b"P5" else 3
        expected = width * height * channels
        stride = 0
        colorspace = "/DeviceGray" if channels == 1 else "/DeviceRGB"
        bits = 8
    if len(pixels) != expected:
        raise UnsupportedImage("PNM pixel data has the wrong length")
    if bits == 1:
        pixels = bytes(value ^ 0xFF for value in pixels)
        padding = stride * 8 - width
        if padding:
            keep = (0xFF << padding) & 0xFF
            pixels = bytearray(pixels)
            for row in range(height):
                pixels[row * stride + stride - 1] &= keep
            pixels = bytes(pixels)
    return width, height, dpi, colorspace, bits, pixels


def djvu_decode(data: bytes) -> tuple[int, int, int, str, int, bytes]:
    dpi = djvu_dpi(data)
    decoder = shutil.which("ddjvu")
    if not decoder:
        raise UnsupportedImage("DjVuLibre ddjvu is not installed")
    with tempfile.TemporaryDirectory(prefix="pdg-djvu-") as temp:
        root = Path(temp)
        source = root / "page.djvu"
        output = root / "page.pnm"
        source.write_bytes(data)
        try:
            proc = subprocess.run(
                [decoder, "-format=pnm", str(source), str(output)],
                capture_output=True, timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise UnsupportedImage(f"DjVu decoding failed: {exc}") from exc
        if proc.returncode or not output.is_file():
            detail = proc.stderr.decode("utf-8", "replace")[-500:]
            raise UnsupportedImage(f"DjVuLibre failed (rc={proc.returncode}): {detail}")
        return pnm_decode(output.read_bytes(), dpi)
