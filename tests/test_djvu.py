"""DjVu decoding and PNM normalization tests."""
from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.ccitt import decode_g4  # noqa: E402
from engine.convert import _djvu_page  # noqa: E402
from engine.djvu import djvu_decode, djvu_dpi, pnm_decode  # noqa: E402
from engine.imgdec import UnsupportedImage  # noqa: E402


class PnmTest(unittest.TestCase):
    def test_bitonal_pixels_are_normalized(self):
        pnm = b"P4\n5 2\n" + bytes((0xA0, 0xF0))
        self.assertEqual(
            pnm_decode(pnm, 150),
            (5, 2, 150, "/DeviceGray", 1, b"\x58\x08"),
        )

    def test_rgb_pixels_are_unchanged(self):
        pnm = b"P6\n1 1\n255\n\x01\x02\x03"
        self.assertEqual(
            pnm_decode(pnm, 100),
            (1, 1, 100, "/DeviceRGB", 8, b"\x01\x02\x03"),
        )

    def test_djvu_info_density(self):
        info = struct.pack(">HHBB", 800, 1181, 22, 0) + \
            struct.pack("<H", 150) + b"\x16\x01"
        data = (b"AT&TFORM" + struct.pack(">I", 18) + b"DJVU"
                + b"INFO" + struct.pack(">I", len(info)) + info)
        self.assertEqual(djvu_dpi(data), 150)

    def test_missing_decoder_is_a_clean_error(self):
        info = struct.pack(">HHBB", 8, 1, 22, 0) + struct.pack("<H", 300) + b"\x16\x01"
        data = (b"AT&TFORM" + struct.pack(">I", 18) + b"DJVU"
                + b"INFO" + struct.pack(">I", len(info)) + info)
        with mock.patch("engine.djvu.shutil.which", return_value=None):
            with self.assertRaises(UnsupportedImage):
                djvu_decode(data)


@unittest.skipUnless(shutil.which("cjb2") and shutil.which("ddjvu"),
                     "DjVuLibre tools are not installed")
class DjvuLibreIntegrationTest(unittest.TestCase):
    def test_bitonal_roundtrip(self):
        pbm = b"P4\n8 4\n" + bytes((0x00, 0x80, 0x55, 0xFF))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "page.pbm"
            encoded = root / "page.djvu"
            source.write_bytes(pbm)
            subprocess.run(["cjb2", str(source), str(encoded)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            decoded = djvu_decode(encoded.read_bytes())
            expected = pnm_decode(pbm, decoded[2])
            self.assertEqual(decoded, expected)
            page = _djvu_page(encoded.read_bytes())
            self.assertEqual(decode_g4(page.stream, 8, 4), expected[5])


if __name__ == "__main__":
    unittest.main()
