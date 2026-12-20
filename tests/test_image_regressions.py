"""Regression tests for image decoding and CCITT encoding."""
from __future__ import annotations

import random
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.ccitt import decode_g4, encode_g4  # noqa: E402
from engine.convert import _load_page  # noqa: E402
from engine.imgdec import (  # noqa: E402
    UnsupportedImage, jpeg_details, png_decode,
)


def chunk(kind: bytes, body: bytes) -> bytes:
    data = struct.pack(">I", len(body)) + kind + body
    return data + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def paeth(a: int, b: int, c: int) -> int:
    estimate = a + b - c
    distances = (abs(estimate - a), abs(estimate - b), abs(estimate - c))
    return (a, b, c)[distances.index(min(distances))]


def filter_row(kind: int, row: bytes, previous: bytes, bpp: int) -> bytes:
    output = bytearray()
    for index, value in enumerate(row):
        left = row[index - bpp] if index >= bpp else 0
        above = previous[index]
        upper_left = previous[index - bpp] if index >= bpp else 0
        predictor = (0, left, above, (left + above) // 2,
                     paeth(left, above, upper_left))[kind]
        output.append((value - predictor) & 0xFF)
    return bytes(output)


def make_png(width: int, height: int, depth: int, color_type: int,
             rows: list[bytes], filters: list[int] | None = None,
             palette: bytes | None = None) -> bytes:
    channels = {0: 1, 2: 3, 3: 1}[color_type]
    stride = (width * channels * depth + 7) // 8
    bpp = max(1, (channels * depth + 7) // 8)
    filters = filters or [0] * height
    filtered = bytearray()
    previous = bytes(stride)
    for row, kind in zip(rows, filters):
        assert len(row) == stride
        filtered.append(kind)
        filtered += filter_row(kind, row, previous, bpp)
        previous = row
    ihdr = struct.pack(">IIBBBBB", width, height, depth, color_type, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", ihdr)]
    if palette is not None:
        parts.append(chunk(b"PLTE", palette))
    parts += [chunk(b"IDAT", zlib.compress(bytes(filtered))), chunk(b"IEND", b"")]
    return b"".join(parts)


def pack_indices(values: list[int], depth: int) -> bytes:
    per_byte = 8 // depth
    output = bytearray()
    for start in range(0, len(values), per_byte):
        value = 0
        group = values[start:start + per_byte]
        for index in range(per_byte):
            sample = group[index] if index < len(group) else 0
            value |= sample << (8 - depth * (index + 1))
        output.append(value)
    return bytes(output)


class PngRegressionTest(unittest.TestCase):
    def test_rgb_stride_and_all_filters(self):
        rows = [
            bytes((10, 20, 30, 40, 50, 60)),
            bytes((15, 18, 35, 45, 70, 62)),
            bytes((25, 28, 30, 50, 60, 90)),
            bytes((20, 50, 80, 100, 120, 140)),
        ]
        png = make_png(2, 4, 8, 2, rows, filters=[0, 1, 2, 4])
        width, height, _dpi, space, bits, decoded = png_decode(png)
        self.assertEqual((width, height, space, bits), (2, 4, "/DeviceRGB", 8))
        self.assertEqual(decoded, b"".join(rows))

    def test_palette_padding_is_removed(self):
        palette = bytes((255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0))
        values = [0, 1, 2, 3, 2]
        rows = [pack_indices(values, 2), pack_indices(list(reversed(values)), 2)]
        png = make_png(5, 2, 2, 3, rows, palette=palette)
        _w, _h, _dpi, space, bits, decoded = png_decode(png)
        self.assertEqual((space, bits), ("/DeviceRGB", 8))
        self.assertEqual(len(decoded), 5 * 2 * 3)
        self.assertEqual(decoded[:3], palette[:3])
        self.assertEqual(decoded[-3:], palette[0:3])

    def test_low_bit_depth_grayscale_expands_and_crops(self):
        values = [0, 1, 2, 3, 2]
        png = make_png(5, 1, 2, 0, [pack_indices(values, 2)])
        _w, _h, _dpi, space, bits, decoded = png_decode(png)
        self.assertEqual((space, bits), ("/DeviceGray", 8))
        self.assertEqual(decoded, bytes(value * 85 for value in values))

    def test_one_bit_expansion_crops_padding(self):
        values = [0, 1, 1, 0, 1]
        png = make_png(5, 1, 1, 0, [pack_indices(values, 1)])
        _w, _h, dpi, _space, _bits, decoded = png_decode(png, packed_1bit=False)
        self.assertEqual(decoded, bytes(value * 255 for value in values))
        self.assertEqual(dpi, 300)

    def test_valid_bitonal_density_is_preserved(self):
        base = make_png(8, 1, 1, 0, [b"\xaa"])
        density = chunk(b"pHYs", struct.pack(">IIB", 5906, 5906, 1))
        valid = base[:33] + density + base[33:]
        self.assertEqual(png_decode(valid)[2], 150)
        low_density = chunk(b"pHYs", struct.pack(">IIB", 2835, 2835, 1))
        low = base[:33] + low_density + base[33:]
        self.assertEqual(png_decode(low)[2], 300)

    def test_truncated_png_raises_clean_error(self):
        png = make_png(2, 2, 8, 0, [b"12", b"34"])
        with self.assertRaises(UnsupportedImage):
            png_decode(png[:-14])


class JpegRegressionTest(unittest.TestCase):
    def make_jpeg(self, components: int) -> bytes:
        body = struct.pack(">BHHB", 8, 16, 32, components)
        body += b"".join(bytes((index + 1, 0x11, 0)) for index in range(components))
        return b"\xff\xd8\xff\xc0" + struct.pack(">H", len(body) + 2) + body

    def test_dimensions_and_components(self):
        self.assertEqual(jpeg_details(self.make_jpeg(1)), (32, 16, 300, 1))

    def test_grayscale_jpeg_uses_device_gray(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "000001.pdg"
            path.write_bytes(self.make_jpeg(1))
            page = _load_page(path)
            self.assertEqual(page.colorspace, "/DeviceGray")

    def test_unsupported_components_raise_clean_error(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "000001.pdg"
            path.write_bytes(self.make_jpeg(4))
            with self.assertRaises(UnsupportedImage):
                _load_page(path)


class G4RegressionTest(unittest.TestCase):
    def test_random_rows_roundtrip_across_byte_boundaries(self):
        rng = random.Random(42)
        for width in (1, 5, 8, 9, 63, 64, 65, 127):
            with self.subTest(width=width):
                stride = (width + 7) // 8
                pixels = bytes(rng.randrange(256) for _ in range(stride * 4))
                decoded = decode_g4(encode_g4(pixels, width, 4), width, 4)
                mask = (0xFF << (stride * 8 - width)) & 0xFF if width % 8 else 0xFF
                expected = bytearray(pixels)
                for row in range(4):
                    expected[row * stride + stride - 1] &= mask
                self.assertEqual(decoded, bytes(expected))
    def test_extended_makeup_roundtrip_for_solid_rows(self):
        for width in (1792, 1793, 1856, 2240, 2242, 2560, 2562, 2624, 3000, 5120):
            for value in (0x00, 0xFF):
                with self.subTest(width=width, value=value):
                    stride = (width + 7) // 8
                    pixels = bytes([value]) * stride
                    decoded = decode_g4(encode_g4(pixels, width, 1), width, 1)
                    padding = stride * 8 - width
                    if padding:
                        mask = (0xFF << padding) & 0xFF
                        pixels = pixels[:-1] + bytes([pixels[-1] & mask])
                    self.assertEqual(decoded, pixels)


if __name__ == "__main__":
    unittest.main()
