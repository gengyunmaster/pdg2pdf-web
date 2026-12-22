"""V2 TEA preprocessing and bitonal container decoding."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from hashlib import md5

from . import ccitt
from .pdgdeal import decrypt_aa_payload


@dataclass
class JpegLayer:
    x: int
    y: int
    width: int
    height: int
    data: bytes


@dataclass
class BitonalPage:
    width: int
    height: int
    pixels: bytes
    layers: list[JpegLayer]


def is_v2_bitonal(data: bytes) -> bool:
    return (len(data) >= 140 and data[:2] == b"HH" and data[0x0E] == 0x00
            and data[0x14] == 1 and data[0x0F] in (0x00, 0x02, 0x03, 0x11, 0xAA))


_TEA_DOMAINS = {
    0x02: b"",
    0x03: b"SUPERSTA",
    0x04: b"SSREADER",
    0x05: b"e#fgF%3*",
}


def _tea_decrypt(payload: bytes, key_data: bytes, domain: bytes = b"") -> bytes:
    digest = bytearray(md5(key_data).digest())
    for index, value in enumerate(domain):
        digest[index] ^= value
    key = struct.unpack("<4I", digest)
    output = bytearray(payload)

    def mix(value: int, a: int, b: int, total: int) -> int:
        return ((((value << 4) & 0xFFFFFFFF) + a)
                ^ ((value + total) & 0xFFFFFFFF) ^ ((value >> 5) + b)) & 0xFFFFFFFF

    for offset in range(0, len(payload) // 16 * 16, 16):
        words = list(struct.unpack_from("<4I", payload, offset))
        total = 0xE3779B90
        for _round in range(16):
            words[3] = (words[3] - mix(words[0], key[2], key[1], total)) & 0xFFFFFFFF
            words[2] = (words[2] - mix(words[3], key[0], key[3], total)) & 0xFFFFFFFF
            words[1] = (words[1] - mix(words[2], key[2], key[3], total)) & 0xFFFFFFFF
            words[0] = (words[0] - mix(words[1], key[0], key[1], total)) & 0xFFFFFFFF
            total = (total - 0x9E3779B9) & 0xFFFFFFFF
        struct.pack_into("<4I", output, offset, *words)
    return bytes(output)


def decrypt_v2_tea(data: bytes) -> bytes:
    if len(data) < 140 or not data.startswith(b"HH") or data[0x0F] not in _TEA_DOMAINS:
        raise ValueError("not a supported V2 TEA container")
    offset, length = struct.unpack_from("<II", data, 0x18)
    if offset < 140 or offset + length > len(data):
        raise ValueError("invalid V2 TEA payload bounds")
    payload = data[offset:offset + length]
    if payload.startswith(b"AT&TFORM"):
        return payload
    return _tea_decrypt(payload, data[0x40:0x70], _TEA_DOMAINS[data[0x0F]])


def extract_v2_00_payload(data: bytes) -> bytes:
    if len(data) < 140 or not data.startswith(b"HH") or data[0x0F] != 0x00:
        raise ValueError("not an unencrypted V2 PDG container")
    offset, length = struct.unpack_from("<II", data, 0x18)
    if offset < 140 or offset + length > len(data):
        raise ValueError("invalid V2 00 payload bounds")
    return data[offset:offset + length]


def _v2_11_offsets(width: int, height: int, length: int,
                   seed: int) -> tuple[int, int]:
    product = height * width & 0xFF
    high_byte = (length >> 8) & 0xFF
    scaled = (length >> 8) * width & 0xFF
    union = (height | width) & 0xFF
    combined = ((width + height + length) & 0xFF) * ((width - height) & 0xFF)
    initial = (product * (width & 0xFF) + seed) & 0xFF
    return (
        (250 + initial + scaled * high_byte + product * union - combined) & 0x1FF,
        (250 + union * union + combined * product - initial * scaled) & 0x1FF,
    )


def decrypt_v2_11(data: bytes) -> bytes:
    if len(data) < 140 or not data.startswith(b"HH") or data[0x0F] != 0x11:
        raise ValueError("not a V2 11 PDG container")
    offset, length = struct.unpack_from("<II", data, 0x18)
    if offset < 140 or offset + length > len(data):
        raise ValueError("invalid V2 11 payload bounds")
    width, height = struct.unpack_from("<HH", data, 0x10)
    (seed,) = struct.unpack_from("<H", data, 0x5E)
    first, second = _v2_11_offsets(width, height, length, seed)
    payload = bytearray(data[offset:offset + length])
    if first == second:
        return bytes(payload)
    if second > first:
        first, second = second, first
    step = 19 if first - second == 17 else 17
    if first + step >= length:
        raise ValueError("V2 11 recovery offsets exceed payload bounds")
    original_second = payload[second]
    payload[second] = payload[first] ^ payload[first + step]
    payload[first] = original_second ^ payload[second + step]
    return bytes(payload)


def _run(reader, color: int) -> int:
    table = ccitt._BLACK_DEC if color == 0 else ccitt._WHITE_DEC
    total = 0
    while True:
        code = ccitt._read_code(reader, table)
        if code is None:
            raise ValueError("invalid PDG CCITT run code")
        kind, value = code
        total += value
        if kind == "T":
            return total


def _fill(row: bytearray, start: int, end: int, width: int) -> None:
    start, end = max(0, start), min(width, end)
    if end <= start:
        return
    first, last = start // 8, (end - 1) // 8
    first_mask = 0xFF >> (start % 8)
    last_mask = (0xFF << (7 - (end - 1) % 8)) & 0xFF
    if first == last:
        row[first] |= first_mask & last_mask
        return
    row[first] |= first_mask
    if last > first + 1:
        row[first + 1:last] = b"\xFF" * (last - first - 1)
    row[last] |= last_mask


def _decode_ccitt(data: bytes, width: int, height: int) -> bytes:
    reader = ccitt._BitReader(data)
    stride = (width + 7) // 8
    reference = [0]
    image = bytearray()

    def ref(index: int) -> int:
        return reference[index] if index < len(reference) else width

    for _y in range(height):
        changes: list[int] = []
        position = 0
        color = 0
        index = 0
        while position < width:
            mode = ccitt._read_code(reader, ccitt._MODES, 7)
            if mode is None:
                raise ValueError("invalid PDG CCITT mode")
            kind, value = mode
            if kind == "V":
                base = ref(index)
                if value < 0:
                    base = max(-value, base)
                position = base + value
                changes.append(position)
                index += 1
                color ^= 1
            elif kind == "P":
                position = ref(index + 1)
                index += 2
            else:
                position += _run(reader, color)
                changes.append(position)
                position += _run(reader, color ^ 1)
                changes.append(position)
                if position < width and position >= ref(index):
                    index += 2
                    while ref(index) <= position:
                        index += 2
        changes += [position] * 4
        row = bytearray(stride)
        for start, end in zip(changes[::2], changes[1::2]):
            _fill(row, start, end, width)
        image += row
        reference = changes
    return bytes(image)


def _layers(data: bytes) -> list[JpegLayer]:
    layers = []
    for index in range(data[0x15]):
        offset = 0x8C + index * 20
        kind, x, y, right, bottom, payload_offset, length = \
            struct.unpack_from("<IHHHHII", data, offset)
        if kind != 1 or right <= x or bottom <= y:
            raise ValueError("unsupported PDG image layer")
        if payload_offset + length > len(data):
            raise ValueError("PDG image layer exceeds file bounds")
        payload = data[payload_offset:payload_offset + length]
        if not payload.startswith(b"\xff\xd8\xff"):
            raise ValueError("PDG image layer is not JPEG")
        layers.append(JpegLayer(x, y, right - x, bottom - y, payload))
    return layers


def decode_v2_bitonal(data: bytes) -> BitonalPage:
    if not is_v2_bitonal(data):
        raise ValueError("not a supported V2 bitonal PDG")
    offset, length = struct.unpack_from("<II", data, 0x18)
    width, height = struct.unpack_from("<HH", data, 0x10)
    if not width or not height or offset + length > len(data):
        raise ValueError("invalid V2 bitonal bounds")
    if data[0x0F] == 0x00:
        payload = extract_v2_00_payload(data)
    elif data[0x0F] in (0x02, 0x03):
        payload = _tea_decrypt(
            data[offset:offset + length], data[0x40:0x70], _TEA_DOMAINS[data[0x0F]])
    elif data[0x0F] == 0x11:
        payload = decrypt_v2_11(data)
    else:
        payload = decrypt_aa_payload(data)
        if data[0x38] and data[0x39] == 0x86:
            width -= 49
    if width <= 0:
        raise ValueError("invalid corrected V2 width")
    pixels = _decode_ccitt(payload, width, height)
    return BitonalPage(width, height, pixels, _layers(data))
