"""PDF writer regression and differential-helper tests."""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.ccitt import encode_g4  # noqa: E402
from engine.pdfdoc import OutlineEntry, Page, write_pdf, write_pdf_file  # noqa: E402
from scripts.diff_corpus import compare  # noqa: E402
from scripts.pdfimg import extract_images  # noqa: E402


def image_page(payload: bytes = b"image-data") -> Page:
    return Page(8, 4, 150, "/DeviceGray", 8, zlib.compress(payload), "/FlateDecode")


class PdfWriterTest(unittest.TestCase):
    def test_streaming_file_is_identical_to_bytes(self):
        pages = [image_page(b"first"), image_page(b"second")]
        outlines = [OutlineEntry("Cover", 0)]
        expected = write_pdf(pages, outlines)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "book.pdf"
            write_pdf_file(path, pages, outlines)
            self.assertEqual(path.read_bytes(), expected)

    def test_nested_outlines_have_real_parent_links(self):
        pages = [image_page(), image_page(b"other")]
        outlines = [OutlineEntry("Parent (A) \\ B", 0, [
            OutlineEntry("Child", 1),
        ])]
        pdf = write_pdf(pages, outlines)
        root_id = int(re.search(rb"/Outlines (\d+) 0 R", pdf).group(1))
        parent_match = re.search(
            rb"(\d+) 0 obj\n<< /Parent " + str(root_id).encode()
            + rb" 0 R /Title \(\xfe\xff", pdf,
        )
        self.assertIsNotNone(parent_match)
        parent_id = int(parent_match.group(1))
        self.assertNotEqual(parent_id, root_id)
        child_title = "Child".encode("utf-16-be")
        child = re.search(
            rb"(\d+) 0 obj\n<< /Parent (\d+) 0 R /Title \(\xfe\xff"
            + re.escape(child_title) + rb"\)", pdf,
        )
        self.assertIsNotNone(child)
        self.assertEqual(int(child.group(2)), parent_id)
        self.assertIn(b"\x00\\\x28\x00A\x00\\\x29", pdf)
        self.assertIn(b"\x00\\\x5c\x00 \x00B", pdf)
        self.assertIn(b" /First ", pdf)

    def test_invalid_outline_destination_is_skipped(self):
        pdf = write_pdf([image_page()], [OutlineEntry("Missing", 4)])
        self.assertNotIn(b"/Outlines", pdf)

    def test_image_stream_uses_declared_length_with_trailing_newline(self):
        page = Page(8, 4, 150, "/DeviceGray", 8, b"payload\n", "/FlateDecode")
        images = extract_images(write_pdf([page]))
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].raw, b"payload\n")


class DifferentialHelperTest(unittest.TestCase):
    def test_compare_rejects_same_page_count_with_different_images(self):
        good = write_pdf([image_page(b"good")])
        bad = write_pdf([image_page(b"bad")])
        result = compare(good, bad)
        self.assertEqual(result["streams_identical"], 0)
        self.assertFalse(result["match"])

    def test_compare_checks_order_not_just_dimensions(self):
        first = write_pdf([image_page(b"one"), image_page(b"two")])
        reversed_pdf = write_pdf([image_page(b"two"), image_page(b"one")])
        self.assertFalse(compare(first, reversed_pdf)["match"])

    def test_compare_rejects_different_page_boxes(self):
        first = image_page()
        second = image_page()
        second.dpi = 75
        result = compare(write_pdf([first]), write_pdf([second]))
        self.assertFalse(result["pages_match"])
        self.assertFalse(result["match"])

    def test_compare_normalizes_ccitt_black_is_one(self):
        pixels = bytes((0b10101010, 0b01010101))
        inverted = pixels.translate(bytes(value ^ 0xFF for value in range(256)))
        current = Page(16, 1, 150, "/DeviceGray", 1,
                       encode_g4(pixels, 16, 1), "/CCITTFaxDecode",
                       "<< /K -1 /Columns 16 /Rows 1 /BlackIs1 true >>")
        reference = Page(16, 1, 150, "/DeviceGray", 1,
                         encode_g4(inverted, 16, 1), "/CCITTFaxDecode",
                         "<< /K -1 /Columns 16 /Rows 1 >>")
        self.assertTrue(compare(write_pdf([current]), write_pdf([reference]))["match"])


if __name__ == "__main__":
    unittest.main()
