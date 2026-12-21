"""Recovery of Flate-compressed PDF fragments from V2 1A containers."""
from __future__ import annotations

import base64
import struct
import zlib

_TABLES = zlib.decompress(base64.b64decode(
    "eJwVUE1PwkAQ5eaf8EBTILWIbvej3bVqaCw9YaJy4EAC2WS7pR9ma5fakBh+u8NhMpM3896bvIDgqraqlD2hfV1Jq3RTV87SxYRK"
    "raoy4u4U5iTV49/bl8WNVXUlECcUPydp9vroDlN6Yob3Q2f6s+mPFReEIsJbwtDf/LBJM6mGzgGNQtr3+wfbatW0u+0qPxOlrS6s"
    "plyg/ZMAVxbOgM6piAC6FqOlybte7snFwTPfO8x9j6Nh1pfAFcURmhnyDhOx4OIk8+7NcyI5SjSYqdo0oDlhIY1ouNbyhHaiHGfp"
    "OpEWCRQQ7EyWrjvBhFHP30f84jMKCci6ib+buJF1XGF53VMMQgHmiy4vYrMDx5+P7erzqzRJuskCOIDfQsjlcMcYZdQZ/QNGVGNi"
))
_A = _TABLES[:215]
_B = _TABLES[215:]


def _make_mix_table() -> tuple[int, ...]:
    values = [2, 3]
    candidate = 5
    cycle = 1
    while len(values) < 64:
        if candidate not in {25, 49, 121, 169, 289}:
            values.append(candidate)
        cycle += 1
        if cycle == 3:
            cycle = 1
            candidate += 4
        else:
            candidate += 2
    return tuple(values)


_MIX = _make_mix_table()


def is_pdf_fragment(data: bytes) -> bool:
    return (len(data) >= 140 and data.startswith(b"HH")
            and data[0x0E] == 0x46 and data[0x0F] == 0x1A)


def _recovery_parameters(length: int) -> tuple[int, int]:
    low = length & 0xFF
    high = (length >> 8) & 0xFF
    value = (_A[(_A[0] + low + high) % len(_A)]
             * _B[(_B[0] + low + high) % len(_B)]) & 0x1FF
    other = (_A[((-high) & 0xFFFFFFFF) % len(_A)] * _B[0]) & 0x1FF
    position = ((250 * value - 250) & 0x1FF) + other
    position &= 0x1FF
    adjustment = _MIX[(position * value) & 0x3F]
    return position, adjustment


def decrypt_pdf_fragment(data: bytes) -> bytes:
    if not is_pdf_fragment(data):
        raise ValueError("not a V2 1A PDF fragment")
    offset, length = struct.unpack_from("<II", data, 0x18)
    if offset < 140 or not length or offset + length > len(data):
        raise ValueError("invalid V2 1A payload bounds")
    payload = bytearray(data[offset:offset + length])
    position, adjustment = _recovery_parameters(length)
    middle = position // 2 + adjustment // 2
    if position >= length or middle >= length:
        raise ValueError("V2 1A recovery offsets exceed payload bounds")
    if middle != position:
        payload[position] ^= payload[middle]
    payload[position] = (payload[position] - adjustment) & 0xFF
    try:
        pdf = zlib.decompress(payload)
    except zlib.error as exc:
        raise ValueError("invalid V2 1A compressed PDF stream") from exc
    if not pdf.startswith(b"%PDF-"):
        raise ValueError("V2 1A recovery did not produce a PDF")
    return pdf
