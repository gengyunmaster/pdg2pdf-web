"""Regression tests for V2 DEAL, TEA, CCITT and layered PDF output."""
from __future__ import annotations

import random
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.convert import _load_page, book_supported  # noqa: E402
from engine.pdfdoc import ImageLayer, Page, write_pdf  # noqa: E402
from engine.pdgccitt import (  # noqa: E402
    _decode_ccitt, _tea_decrypt, _v2_11_offsets, decode_v2_bitonal,
    decrypt_v2_11, decrypt_v2_tea, extract_v2_00_payload, is_v2_bitonal,
)
from engine.pdgdeal import (  # noqa: E402
    _AA, _AUX, _FIXED, _deal_decrypt, _deal_encrypt, _deal_schedules,
    decrypt_aa_djvu, decrypt_aa_jpeg, decrypt_ab_payload, is_aa_djvu,
)
from scripts.pdfimg import extract_images  # noqa: E402


class DealTest(unittest.TestCase):
    def test_known_auxiliary_and_aa_blocks(self):
        ciphertext = bytes.fromhex("ceca87942baf68ff7498629c6602f2dc")
        intermediate = bytes.fromhex("ba643423573d340817b19a9682066ab4")
        plaintext = bytes.fromhex("ffd8ffe000104a46494600010201012c")
        self.assertEqual(_deal_decrypt(ciphertext, _AUX), intermediate)
        self.assertEqual(_deal_decrypt(intermediate, _AA), plaintext)
        self.assertEqual(_deal_encrypt(intermediate, _AUX), ciphertext)
        self.assertEqual(_deal_encrypt(plaintext, _AA), intermediate)

    def test_aa_container_roundtrip(self):
        rng = random.Random(42)
        plaintext = b"\xff\xd8\xff\xe0" + bytes(
            rng.randrange(256) for _ in range(576 - 4)
        )
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0E], header[0x0F] = 0x4A, 0xAA
        header[0x38], header[0x39] = 2, 0x86
        struct.pack_into("<II", header, 0x18, 140, len(plaintext))
        encrypted = bytearray(plaintext)
        for position in range(0, 544, 32):
            block = _deal_encrypt(plaintext[position:position + 16], _AA)
            block = _deal_encrypt(block, _AUX)
            encrypted[position:position + 16] = block
        container = bytes(header + encrypted)
        self.assertEqual(decrypt_aa_jpeg(container), plaintext)
    def test_aa_djvu_roundtrip_and_dispatch(self):
        rng = random.Random(84)
        plaintext = b"AT&TFORM" + bytes(
            rng.randrange(256) for _ in range(576 - 8)
        )
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0E], header[0x0F], header[0x14] = 0x44, 0xAA, 1
        header[0x38], header[0x39] = 2, 0x86
        struct.pack_into("<II", header, 0x18, 140, len(plaintext))
        encrypted = bytearray(plaintext)
        for position in range(0, 544, 32):
            block = _deal_encrypt(plaintext[position:position + 16], _AA)
            block = _deal_encrypt(block, _AUX)
            encrypted[position:position + 16] = block
        container = bytes(header + encrypted)
        self.assertTrue(is_aa_djvu(container))
        self.assertFalse(is_v2_bitonal(container))
        self.assertEqual(decrypt_aa_djvu(container), plaintext)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "000003.pdg"
            path.write_bytes(container)
            self.assertTrue(book_supported(Path(temp)))
            image = Page(704, 1120, 150, "/DeviceGray", 1, b"", "/CCITTFaxDecode")
            with mock.patch("engine.convert._djvu_page", return_value=image) as decode:
                page = _load_page(path)
        decode.assert_called_once_with(plaintext)
        self.assertIs(page, image)

    def test_generic_deal_schedule_matches_aa(self):
        self.assertEqual(_deal_schedules(_FIXED), _AA)

    def test_ab_width_height_key_and_auxiliary_layer(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0C:0x1C] = bytes.fromhex(
            "80004aab26055803180000008c000000")
        header[0x38], header[0x39] = 2, 0x86
        struct.pack_into("<II", header, 0x18, 140, 544)
        ciphertext = bytes.fromhex("10d2987d9747935085b88c345886a719")
        payload = ciphertext + bytes(544 - len(ciphertext))
        decrypted = decrypt_ab_payload(bytes(header) + payload)
        self.assertEqual(
            decrypted[:16],
            bytes.fromhex("ffd8ffe000104a464946000101000001"),
        )


class BitonalTest(unittest.TestCase):
    def test_tea_known_block(self):
        ciphertext = bytes.fromhex("3e8cc00bb834b811a1c35621a39aa943")
        plaintext = bytes.fromhex("ffe5b63765b66078ffffffffffffffff")
        key_data = bytes.fromhex(
            "000000000000000000000000000000000000000000000000000000000000"
            "2f2900000000000000000000000000000000"
        )
        self.assertEqual(_tea_decrypt(ciphertext, key_data), plaintext)

    def test_v2_03_domain_key_decrypts_jpeg(self):
        key_data = b"SUPER STAR SSREADER".ljust(48, b"\x00")
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F] = 0x03
        struct.pack_into("<II", header, 0x18, 140, 16)
        header[0x40:0x70] = key_data
        ciphertext = bytes.fromhex("6d94d424ec32079e55e0e4cb4961b900")
        self.assertEqual(
            decrypt_v2_tea(bytes(header) + ciphertext),
            bytes.fromhex("ffd8ffe000104a464946000101000001"),
        )

    def test_v2_05_raw_djvu_passthrough(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F] = 0x05
        payload = b"AT&TFORM" + bytes(16)
        struct.pack_into("<II", header, 0x18, 140, len(payload))
        self.assertEqual(decrypt_v2_tea(bytes(header) + payload), payload)

    def test_v2_00_bitonal_container(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F], header[0x14] = 0x00, 1
        struct.pack_into("<HH", header, 0x10, 8, 8)
        struct.pack_into("<II", header, 0x18, 140, 8)
        decoded = decode_v2_bitonal(bytes(header) + b"\xff" * 8)
        self.assertEqual(decoded.pixels, b"\xff" * 8)

    def test_v2_00_payload_passthrough(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F] = 0x00
        struct.pack_into("<II", header, 0x18, 140, 4)
        self.assertEqual(
            extract_v2_00_payload(bytes(header) + b"\xff\xd8\xff\xe0"),
            b"\xff\xd8\xff\xe0",
        )

    def test_v2_03_bitonal_container(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F], header[0x14] = 0x03, 1
        struct.pack_into("<HH", header, 0x10, 8, 8)
        struct.pack_into("<II", header, 0x18, 140, 8)
        with mock.patch("engine.pdgccitt._tea_decrypt", return_value=b"\xff" * 8) as decrypt:
            decoded = decode_v2_bitonal(bytes(header) + bytes(8))
        decrypt.assert_called_once_with(bytes(8), bytes(48), b"SUPERSTA")
        self.assertEqual(decoded.pixels, b"\xff" * 8)

    def test_v2_11_offsets(self):
        cases = (
            (64512, 0x1E76, (140, 302)),
            (50176, 0x1E77, (141, 70)),
            (55296, 0x1E77, (237, 430)),
            (92160, 0x1E77, (237, 206)),
            (116736, 0x1E77, (237, 142)),
            (62464, 0x1E77, (397, 422)),
            (92160, 0xC9, (63, 46)),
        )
        for length, seed, expected in cases:
            with self.subTest(length=length, seed=seed):
                self.assertEqual(_v2_11_offsets(2114, 3040, length, seed), expected)

    def test_v2_11_recovers_only_two_bytes(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F] = 0x11
        struct.pack_into("<HH", header, 0x10, 2114, 3040)
        struct.pack_into("<II", header, 0x18, 140, 64512)
        struct.pack_into("<H", header, 0x5E, 0x1E76)
        payload = bytes(range(256)) * 252
        expected = bytearray(payload)
        expected[140] = payload[302] ^ payload[319]
        expected[302] = payload[157] ^ payload[140]
        self.assertEqual(decrypt_v2_11(bytes(header) + payload), bytes(expected))

    def test_v2_11_reversed_offsets(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F] = 0x11
        struct.pack_into("<HH", header, 0x10, 2114, 3040)
        struct.pack_into("<II", header, 0x18, 140, 50176)
        struct.pack_into("<H", header, 0x5E, 0x1E77)
        payload = bytes(range(256)) * 196
        expected = bytearray(payload)
        expected[70] = payload[141] ^ payload[158]
        expected[141] = payload[87] ^ payload[70]
        self.assertEqual(decrypt_v2_11(bytes(header) + payload), bytes(expected))

    def test_v2_11_close_offsets_use_wider_step(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F] = 0x11
        struct.pack_into("<HH", header, 0x10, 2114, 3040)
        struct.pack_into("<II", header, 0x18, 140, 92160)
        struct.pack_into("<H", header, 0x5E, 0xC9)
        payload = bytes(range(256)) * 360
        expected = bytearray(payload)
        expected[46] = payload[63] ^ payload[82]
        expected[63] = payload[65] ^ payload[46]
        self.assertEqual(decrypt_v2_11(bytes(header) + payload), bytes(expected))

    def test_v2_11_decodes_bitonal_container(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F], header[0x14] = 0x11, 1
        struct.pack_into("<HH", header, 0x10, 8, 8)
        struct.pack_into("<II", header, 0x18, 140, 512)
        payload = bytearray(b"\xff" * 512)
        payload[282] = payload[314] = 0
        decoded = decode_v2_bitonal(bytes(header) + payload)
        self.assertEqual((decoded.width, decoded.height), (8, 8))
        self.assertEqual(decoded.pixels, b"\xff" * 8)
        self.assertEqual(decoded.layers, [])

    def test_v2_11_rejects_short_payload(self):
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0F] = 0x11
        struct.pack_into("<HH", header, 0x10, 2114, 3040)
        struct.pack_into("<II", header, 0x18, 140, 16)
        with self.assertRaisesRegex(ValueError, "recovery offsets"):
            decrypt_v2_11(bytes(header) + bytes(16))

    def test_blank_ccitt_rows(self):
        self.assertEqual(_decode_ccitt(b"\xff\xff", 8, 8), b"\xff" * 8)


class LayeredPdfTest(unittest.TestCase):
    def test_djvu_container_preserves_jpeg_layer(self):
        base = b"AT&TFORM" + bytes(10)
        body = struct.pack(">BHHB", 8, 16, 32, 1) + bytes((1, 0x11, 0))
        jpeg = b"\xff\xd8\xff\xc0" + struct.pack(">H", len(body) + 2) + body
        header = bytearray(140)
        header[:2] = b"HH"
        header[0x0E], header[0x0F], header[0x14], header[0x15] = \
            0x44, 0x05, 1, 1
        struct.pack_into("<II", header, 0x18, 160, len(base))
        record = struct.pack(
            "<IHHHHII", 1, 1, 2, 3, 6, 160 + len(base), len(jpeg))
        container = bytes(header) + record + base + jpeg
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cov001.pdg"
            path.write_bytes(container)
            image = Page(32, 16, 300, "/DeviceGray", 1, b"", "/CCITTFaxDecode")
            with mock.patch("engine.pdgccitt.decrypt_v2_tea", return_value=base), \
                    mock.patch("engine.convert._djvu_page", return_value=image):
                page = _load_page(path)
        self.assertEqual(len(page.layers), 1)
        layer = page.layers[0]
        self.assertEqual((layer.x, layer.y, layer.width, layer.height), (1, 2, 2, 4))
        self.assertEqual(layer.image.width_px, 32)

    def test_overlay_is_a_separate_image(self):
        base = Page(8, 8, 300, "/DeviceGray", 8,
                    zlib.compress(bytes(64)), "/FlateDecode")
        overlay = Page(2, 2, 300, "/DeviceGray", 8,
                       zlib.compress(bytes(4)), "/FlateDecode")
        base.layers = [ImageLayer(overlay, 1, 2, 2, 2)]
        pdf = write_pdf([base])
        self.assertEqual(len(extract_images(pdf)), 2)
        self.assertIn(b"/Im1 Do", pdf)
        self.assertIn(b" /Im1 ", pdf)


if __name__ == "__main__":
    unittest.main()
