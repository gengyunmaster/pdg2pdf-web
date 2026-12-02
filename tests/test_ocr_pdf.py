"""End-to-end OCR overlay test with real PDF and OCR tools."""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.imgdec import png_decode  # noqa: E402
from engine.ocr import ocr_pdf  # noqa: E402
from engine.pdfdoc import (  # noqa: E402
    OutlineEntry, Page, TextPage, write_pdf, write_pdf_file,
)
from scripts.pdfimg import extract_images  # noqa: E402

AVAILABLE = (
    importlib.util.find_spec("pypdf") is not None
    and all(shutil.which(name) for name in ("pdftoppm", "pdftotext", "tesseract"))
)


@unittest.skipUnless(AVAILABLE, "pypdf, poppler and tesseract are required")
class ExistingPdfOcrTest(unittest.TestCase):
    def test_overlay_preserves_images_and_outlines(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            visible = root / "visible.pdf"
            write_pdf_file(visible, [TextPage(["HELLO WORLD 12345"])])
            subprocess.run(
                ["pdftoppm", "-r", "150", "-singlefile", "-gray", "-png",
                 str(visible), str(root / "source")],
                check=True, capture_output=True,
            )
            width, height, _dpi, space, bits, pixels = png_decode(
                (root / "source.png").read_bytes()
            )
            page = Page(width, height, 150, space, bits,
                        zlib.compress(pixels), "/FlateDecode")
            image_pdf = root / "image-only.pdf"
            write_pdf_file(image_pdf, [page],
                           [OutlineEntry("Original bookmark", 0)])
            self.assertEqual(extract_images(image_pdf.read_bytes())[0].raw,
                             page.stream)
            original_text = subprocess.check_output(
                ["pdftotext", str(image_pdf), "-"]
            )
            self.assertNotIn(b"HELLO", original_text)

            output = root / "ocr.pdf"
            recognized = ocr_pdf(image_pdf, output, langs="eng", dpi=300)

            self.assertEqual(recognized, 1)
            text = subprocess.check_output(["pdftotext", str(output), "-"])
            self.assertIn(b"HELLO", text.upper())
            self.assertIn(b"12345", text)
            after = extract_images(output.read_bytes())
            self.assertEqual(len(after), 1)
            self.assertEqual(after[0].raw, page.stream)
            from pypdf import PdfReader
            reader = PdfReader(output)
            self.assertEqual(len(reader.pages), 1)
            self.assertTrue(reader.outline)


if __name__ == "__main__":
    unittest.main()
