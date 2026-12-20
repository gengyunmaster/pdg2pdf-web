"""Tests for bitonal TIFF container decoding."""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.ccitt import decode_g4, encode_g4  # noqa: E402
from engine.convert import _load_page  # noqa: E402
from engine.imgdec import UnsupportedImage, tiff_decode  # noqa: E402


def make_tiff(pixels: bytes, width: int, height: int, rows_per_strip: int,
              photometric: int = 0, dpi: int = 300, compression: int = 4) -> bytes:
    stride = (width + 7) // 8
    strips = []
    source = pixels
    if photometric == 0:
        source = bytes(value ^ 0xFF for value in pixels)
    for row in range(0, height, rows_per_strip):
        rows = min(rows_per_strip, height - row)
        strips.append(encode_g4(
            source[row * stride:(row + rows) * stride], width, rows))
    offsets = []
    cursor = 8
    for strip in strips:
        offsets.append(cursor)
        cursor += len(strip)
    ifd_offset = cursor
    entries = {
        256: (4, (width,)), 257: (4, (height,)), 258: (3, (1,)),
        259: (3, (compression,)), 262: (3, (photometric,)),
        266: (3, (1,)), 273: (4, tuple(offsets)), 274: (3, (1,)),
        277: (3, (1,)), 278: (4, (rows_per_strip,)),
        279: (4, tuple(len(strip) for strip in strips)),
        282: (5, ((dpi, 1),)), 283: (5, ((dpi, 1),)),
        284: (3, (1,)), 296: (3, (2,)),
    }
    extra = bytearray()
    extra_offset = ifd_offset + 2 + len(entries) * 12 + 4
    encoded_entries = []
    for tag, (kind, values) in sorted(entries.items()):
        if kind == 3:
            body = struct.pack("<" + str(len(values)) + "H", *values)
        elif kind == 4:
            body = struct.pack("<" + str(len(values)) + "I", *values)
        else:
            body = b"".join(struct.pack("<II", *value) for value in values)
        if len(body) > 4:
            value = struct.pack("<I", extra_offset + len(extra))
            extra += body
        else:
            value = body.ljust(4, b"\x00")
        encoded_entries.append(struct.pack("<HHI", tag, kind, len(values)) + value)
    directory = struct.pack("<H", len(entries)) + b"".join(encoded_entries) + b"\x00" * 4
    return (struct.pack("<2sHI", b"II", 42, ifd_offset) + b"".join(strips)
            + directory + bytes(extra))


class TiffTest(unittest.TestCase):
    def setUp(self):
        self.width, self.height = 13, 5
        self.pixels = b"".join(struct.pack(">H", row) for row in (
            0b1010101010101000, 0b0101010101010000,
            0b1111000011110000, 0b0000111100001000, 0b1010010111100000,
        ))

    def test_multistrip_white_is_zero(self):
        tiff = make_tiff(self.pixels, self.width, self.height, 2, dpi=4)
        width, height, dpi, decoded = tiff_decode(tiff)
        self.assertEqual((width, height, dpi), (self.width, self.height, 300))
        self.assertEqual(decoded, self.pixels)

    def test_black_is_zero_is_normalized(self):
        tiff = make_tiff(self.pixels, self.width, self.height, 2, photometric=1)
        self.assertEqual(tiff_decode(tiff)[3], self.pixels)

    def test_pdf_page_contains_equivalent_g4(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "page.tif"
            path.write_bytes(make_tiff(self.pixels, self.width, self.height, 2))
            page = _load_page(path)
            self.assertEqual(decode_g4(page.stream, self.width, self.height), self.pixels)

    def test_other_compressions_are_rejected(self):
        tiff = make_tiff(self.pixels, self.width, self.height, 2, compression=5)
        with self.assertRaises(UnsupportedImage):
            tiff_decode(tiff)


if __name__ == "__main__":
    unittest.main()
