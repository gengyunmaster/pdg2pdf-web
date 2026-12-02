"""Optional integration tests using Poppler as an independent decoder."""
from __future__ import annotations

import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.ccitt import encode_g4  # noqa: E402
from engine.imgdec import png_decode  # noqa: E402
from engine.pdfdoc import Page, TextPage, write_pdf_file  # noqa: E402


@unittest.skipUnless(shutil.which("pdfimages"), "pdfimages is not installed")
class PopplerG4Test(unittest.TestCase):
    def test_random_g4_pixels_with_independent_decoder(self):
        width, height = 65, 6
        stride = (width + 7) // 8
        rng = random.Random(7)
        pixels = bytes(rng.randrange(256) for _ in range(stride * height))
        page = Page(
            width, height, 150, "/DeviceGray", 1,
            encode_g4(pixels, width, height), "/CCITTFaxDecode",
            f"<< /K -1 /Columns {width} /Rows {height} /BlackIs1 true >>",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pdf = root / "book.pdf"
            write_pdf_file(pdf, [page])
            subprocess.run(
                ["pdfimages", "-png", str(pdf), str(root / "image")],
                check=True, capture_output=True,
            )
            outputs = sorted(root.glob("image-*.png"))
            self.assertEqual(len(outputs), 1)
            decoded_width, decoded_height, _dpi, space, bits, decoded = \
                png_decode(outputs[0].read_bytes())
            self.assertEqual((decoded_width, decoded_height, space, bits),
                             (width, height, "/DeviceGray", 1))
            for y in range(height):
                for x in range(width):
                    expected = (pixels[y * stride + x // 8] >> (7 - x % 8)) & 1
                    actual = (decoded[y * stride + x // 8] >> (7 - x % 8)) & 1
                    self.assertEqual(actual, expected, (x, y))


@unittest.skipUnless(shutil.which("pdftotext"), "pdftotext is not installed")
class PopplerTextTest(unittest.TestCase):
    def test_cjk_appendix_text_is_extractable(self):
        with tempfile.TemporaryDirectory() as temp:
            pdf = Path(temp) / "book.pdf"
            write_pdf_file(pdf, [TextPage(["[Book Info]", "书名=转换验证"])])
            text = subprocess.check_output(["pdftotext", str(pdf), "-"])
            self.assertIn("转换验证".encode("utf-8"), text)


if __name__ == "__main__":
    unittest.main()
