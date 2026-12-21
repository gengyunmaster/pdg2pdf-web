"""Regression tests for V2 1A PDF fragment recovery and merging."""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.convert import book_supported, convert_book  # noqa: E402
from engine.pdfdoc import TextPage, write_pdf  # noqa: E402
from engine.pdgfrag import (  # noqa: E402
    _recovery_parameters, decrypt_pdf_fragment,
)

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None


def make_fragment(pdf: bytes) -> bytes:
    payload = bytearray(zlib.compress(pdf))
    position, adjustment = _recovery_parameters(len(payload))
    middle = position // 2 + adjustment // 2
    if middle == position:
        payload[position] = (payload[position] + adjustment) & 0xFF
    else:
        payload[position] = (
            ((payload[position] + adjustment) & 0xFF) ^ payload[middle]
        )
    header = bytearray(140)
    header[:2] = b"HH"
    header[0x0E], header[0x0F] = 0x46, 0x1A
    struct.pack_into("<II", header, 0x18, 140, len(payload))
    return bytes(header) + payload


class PdfFragmentTest(unittest.TestCase):
    def test_recovery_parameters(self):
        self.assertEqual(_recovery_parameters(386440), (268, 77))
        self.assertEqual(_recovery_parameters(669566), (53, 23))
        self.assertEqual(_recovery_parameters(44427), (216, 2))

    def test_fragment_roundtrip(self):
        pdf = b"%PDF-1.4\n" + bytes(range(256)) * 4
        self.assertEqual(decrypt_pdf_fragment(make_fragment(pdf)), pdf)

    def test_short_fragment_is_rejected(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0E], header[0x0F] = 0x46, 0x1A
        struct.pack_into("<II", header, 0x18, 140, 16)
        with self.assertRaisesRegex(ValueError, "recovery offsets"):
            decrypt_pdf_fragment(bytes(header) + bytes(16))

    @unittest.skipUnless(PdfReader, "pypdf is not installed")
    def test_convert_merges_fragment_pages_and_bookinfo(self):
        first = write_pdf([
            TextPage(["one"], width_pt=400, height_pt=500),
            TextPage(["two"], width_pt=400, height_pt=500),
        ])
        second = write_pdf([TextPage(["three"], width_pt=300, height_pt=400)])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "1_2.pdg").write_bytes(make_fragment(first))
            (root / "3_1.pdg").write_bytes(make_fragment(second))
            (root / "BookInfo.dat").write_text("title=test\n", encoding="utf-8")
            output = root / "book.pdf"
            self.assertTrue(book_supported(root))
            count = convert_book(root, output, ocr=False)
            reader = PdfReader(output)
            self.assertEqual(count, 4)
            self.assertEqual(len(reader.pages), 4)
            self.assertEqual(float(reader.pages[0].mediabox.width), 400)
            self.assertEqual(float(reader.pages[2].mediabox.width), 300)
            self.assertEqual(float(reader.pages[3].mediabox.height), 500)


if __name__ == "__main__":
    unittest.main()
