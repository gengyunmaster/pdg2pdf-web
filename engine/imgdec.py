"""Minimal image decoding helpers (stdlib only).

PNG: non-interlaced grayscale, RGB and palette images with all filter types.
JPEG: dimensions, component count and JFIF density; the JPEG payload itself
is embedded into the PDF undecoded as DCTDecode.
"""
from __future__ import annotations

import struct
import zlib

DEFAULT_DPI = 300
MIN_DPI, MAX_DPI = 100, 1200


def sane_dpi(dpi: int) -> int:
    return dpi if MIN_DPI <= dpi <= MAX_DPI else DEFAULT_DPI


class UnsupportedImage(ValueError):
    pass


def _inflate_exact(data: bytes, expected: int) -> bytes:
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(data, expected + 1)
        if len(raw) > expected or decoder.unconsumed_tail:
            raise UnsupportedImage("png decompressed data exceeds IHDR dimensions")
        raw += decoder.flush()
    except zlib.error as exc:
        raise UnsupportedImage("invalid png compressed data") from exc
    if len(raw) != expected or not decoder.eof:
        raise UnsupportedImage("png decompressed data has the wrong length")
    return raw


def _expand_packed(
    packed: bytes, width: int, height: int, bitdepth: int, table: list[bytes]
) -> bytes:
    """Expand sub-byte samples and discard each row's padding bits."""
    stride = (width * bitdepth + 7) // 8
    samples_per_byte = 8 // bitdepth
    sample_size = len(table[0]) // samples_per_byte
    row_size = width * sample_size
    output = bytearray()
    for y in range(height):
        row = packed[y * stride:(y + 1) * stride]
        expanded = b"".join(table[value] for value in row)
        output += expanded[:row_size]
    return bytes(output)


def png_decode(data: bytes, packed_1bit: bool = True):
    """Return (width, height, dpi, colorspace, bits, samples).

    colorspace is "/DeviceGray" or "/DeviceRGB". 1-bit grayscale may be
    returned packed (bits=1, MSB first, 0=black) or expanded to 8-bit.
    """
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise UnsupportedImage("not a PNG")
    pos = 8
    width = height = bitdepth = colortype = None
    idat = bytearray()
    dpi = DEFAULT_DPI
    palette = None
    seen_ihdr = False
    while pos + 12 <= len(data):
        length = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4:pos + 8]
        end = pos + 12 + length
        if end > len(data):
            raise UnsupportedImage("truncated png chunk")
        body = data[pos + 8:pos + 8 + length]
        if ctype == b"IHDR":
            if seen_ihdr or length != 13:
                raise UnsupportedImage("invalid png IHDR")
            seen_ihdr = True
            width, height, bitdepth, colortype, compression, filtering, interlace = \
                struct.unpack(">IIBBBBB", body)
            if (not width or not height or compression or filtering or interlace
                    or bitdepth not in (1, 2, 4, 8)):
                raise UnsupportedImage(
                    f"unsupported png bitdepth={bitdepth} interlace={interlace}"
                )
        elif ctype == b"PLTE":
            if not body or len(body) % 3:
                raise UnsupportedImage("invalid png palette")
            palette = [bytes(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif ctype == b"pHYs" and len(body) == 9:
            ppm_x, _ppm_y, unit = struct.unpack(">IIB", body)
            if unit == 1 and ppm_x > 0:
                candidate = round(ppm_x * 0.0254)
                if MIN_DPI <= candidate <= MAX_DPI:
                    dpi = candidate
        elif ctype == b"IDAT":
            idat += body
        elif ctype == b"IEND":
            break
        pos = end
    if not seen_ihdr:
        raise UnsupportedImage("png missing IHDR")
    channels = {0: 1, 2: 3, 3: 1}.get(colortype)
    valid_depths = {0: {1, 2, 4, 8}, 2: {8}, 3: {1, 2, 4, 8}}
    if channels is None or bitdepth not in valid_depths.get(colortype, set()):
        raise UnsupportedImage(f"png colortype={colortype} bitdepth={bitdepth}")
    if colortype == 3 and not palette:
        raise UnsupportedImage("png palette missing PLTE")

    bits_per_pixel = channels * bitdepth
    stride = (width * bits_per_pixel + 7) // 8
    raw = _inflate_exact(bytes(idat), height * (stride + 1))
    packed = bytearray()
    previous = bytearray(stride)
    position = 0
    filter_bpp = max(1, (bits_per_pixel + 7) // 8)
    for _y in range(height):
        filter_type = raw[position]
        position += 1
        line = bytearray(raw[position:position + stride])
        position += stride
        _unfilter(filter_type, line, previous, filter_bpp)
        packed += line
        previous = line
    packed_bytes = bytes(packed)

    if colortype == 0:
        if bitdepth == 1:
            if packed_1bit:
                return width, height, dpi, "/DeviceGray", 1, packed_bytes
            table = [
                bytes(((value >> (7 - bit)) & 1) * 255 for bit in range(8))
                for value in range(256)
            ]
            samples = _expand_packed(packed_bytes, width, height, 1, table)
            return width, height, dpi, "/DeviceGray", 8, samples
        if bitdepth == 8:
            return width, height, dpi, "/DeviceGray", 8, packed_bytes
        scale = 255 // ((1 << bitdepth) - 1)
        table = []
        for value in range(256):
            row = bytearray()
            for shift in range(8 - bitdepth, -1, -bitdepth):
                row.append(((value >> shift) & ((1 << bitdepth) - 1)) * scale)
            table.append(bytes(row))
        samples = _expand_packed(packed_bytes, width, height, bitdepth, table)
        return width, height, dpi, "/DeviceGray", 8, samples

    if colortype == 2:
        return width, height, dpi, "/DeviceRGB", 8, packed_bytes

    if bitdepth == 1 and len(palette) >= 2:
        first_two = palette[:2]
        if all(red == green == blue for red, green, blue in first_two):
            if first_two[0][0] >= 128:
                packed_bytes = packed_bytes.translate(bytes(i ^ 0xFF for i in range(256)))
            return width, height, dpi, "/DeviceGray", 1, packed_bytes

    per_byte = 8 // bitdepth
    mask = (1 << bitdepth) - 1
    table = []
    for value in range(256):
        indices = [
            (value >> (8 - bitdepth * (offset + 1))) & mask
            for offset in range(per_byte)
        ]
        table.append(b"".join(
            palette[index] if index < len(palette) else b"\x00\x00\x00"
            for index in indices
        ))
    samples = _expand_packed(packed_bytes, width, height, bitdepth, table)
    return width, height, dpi, "/DeviceRGB", 8, samples


def _unfilter(filter_type: int, line: bytearray, previous: bytearray,
              bpp: int) -> None:
    if filter_type == 0:
        return
    if filter_type == 1:
        for i in range(bpp, len(line)):
            line[i] = (line[i] + line[i - bpp]) & 0xFF
    elif filter_type == 2:
        for i in range(len(line)):
            line[i] = (line[i] + previous[i]) & 0xFF
    elif filter_type == 3:
        for i in range(len(line)):
            left = line[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + (left + previous[i]) // 2) & 0xFF
    elif filter_type == 4:
        for i in range(len(line)):
            left = line[i - bpp] if i >= bpp else 0
            above = previous[i]
            upper_left = previous[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + _paeth(left, above, upper_left)) & 0xFF
    else:
        raise UnsupportedImage(f"png filter {filter_type}")


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _tiff_ifd(data: bytes) -> tuple[str, dict[int, tuple]]:
    if len(data) < 8:
        raise UnsupportedImage("truncated TIFF header")
    if data[:2] == b"II":
        endian = "<"
    elif data[:2] == b"MM":
        endian = ">"
    else:
        raise UnsupportedImage("invalid TIFF byte order")
    try:
        if struct.unpack_from(endian + "H", data, 2)[0] != 42:
            raise UnsupportedImage("unsupported TIFF header")
        ifd = struct.unpack_from(endian + "I", data, 4)[0]
        count = struct.unpack_from(endian + "H", data, ifd)[0]
        tags = {}
        sizes = {1: 1, 3: 2, 4: 4, 5: 8}
        for index in range(count):
            position = ifd + 2 + index * 12
            tag, kind, items = struct.unpack_from(endian + "HHI", data, position)
            if kind not in sizes:
                continue
            size = sizes[kind] * items
            value_pos = position + 8
            if size > 4:
                value_pos = struct.unpack_from(endian + "I", data, value_pos)[0]
            if value_pos + size > len(data):
                raise UnsupportedImage("TIFF tag exceeds file bounds")
            if kind == 5:
                values = tuple(
                    struct.unpack_from(endian + "II", data, value_pos + item * 8)
                    for item in range(items)
                )
            else:
                code = {1: "B", 3: "H", 4: "I"}[kind]
                values = struct.unpack_from(endian + str(items) + code, data, value_pos)
            tags[tag] = values
        return endian, tags
    except (IndexError, struct.error) as exc:
        raise UnsupportedImage("truncated TIFF directory") from exc


def tiff_decode(data: bytes) -> tuple[int, int, int, bytes]:
    """Decode a single-page bitonal CCITT G4 TIFF into packed rows (0=black)."""
    _endian, tags = _tiff_ifd(data)

    def scalar(tag: int, default=None):
        values = tags.get(tag)
        return values[0] if values else default

    width, height = scalar(256), scalar(257)
    if not width or not height:
        raise UnsupportedImage("TIFF has invalid dimensions")
    if (scalar(258, 1), scalar(259), scalar(277, 1), scalar(284, 1)) != (1, 4, 1, 1):
        raise UnsupportedImage("only bitonal CCITT G4 TIFF is supported")
    if scalar(266, 1) != 1 or scalar(274, 1) != 1:
        raise UnsupportedImage("unsupported TIFF bit order or orientation")
    photometric = scalar(262, 0)
    if photometric not in (0, 1):
        raise UnsupportedImage("unsupported TIFF photometric interpretation")
    offsets, counts = tags.get(273), tags.get(279)
    rows_per_strip = scalar(278, height)
    if not offsets or not counts or len(offsets) != len(counts) or not rows_per_strip:
        raise UnsupportedImage("TIFF strip information is missing")
    expected_strips = (height + rows_per_strip - 1) // rows_per_strip
    if len(offsets) != expected_strips:
        raise UnsupportedImage("TIFF strip count does not match image height")

    dpi = 300
    resolution = scalar(282)
    unit = scalar(296, 2)
    if resolution and resolution[1]:
        value = resolution[0] / resolution[1]
        candidate = round(value * (1 if unit == 2 else 2.54)) if unit in (2, 3) else 300
        dpi = sane_dpi(candidate)

    from .ccitt import decode_g4
    stride = (width + 7) // 8
    pixels = bytearray()
    try:
        for index, (offset, count) in enumerate(zip(offsets, counts)):
            if offset + count > len(data):
                raise UnsupportedImage("TIFF strip exceeds file bounds")
            rows = min(rows_per_strip, height - index * rows_per_strip)
            pixels += decode_g4(data[offset:offset + count], width, rows)
    except ValueError as exc:
        raise UnsupportedImage("invalid CCITT data in TIFF") from exc
    if len(pixels) != stride * height:
        raise UnsupportedImage("TIFF decoded to an invalid size")
    if photometric == 0:
        pixels = bytearray(value ^ 0xFF for value in pixels)
    padding = stride * 8 - width
    if padding:
        keep = (0xFF << padding) & 0xFF
        for row in range(height):
            pixels[row * stride + stride - 1] &= keep
    return width, height, dpi, bytes(pixels)


def jpeg_details(data: bytes) -> tuple[int, int, int, int]:
    """Return (width, height, dpi, component_count) from a JPEG stream."""
    if not data.startswith(b"\xff\xd8"):
        raise UnsupportedImage("not a JPEG")
    dpi = DEFAULT_DPI
    pos = 2
    try:
        while pos + 4 <= len(data):
            if data[pos] != 0xFF:
                pos += 1
                continue
            marker = data[pos + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                pos += 2
                continue
            length = struct.unpack_from(">H", data, pos + 2)[0]
            if length < 2 or pos + 2 + length > len(data):
                raise UnsupportedImage("invalid JPEG segment")
            segment = data[pos + 4:pos + 2 + length]
            if marker == 0xE0 and segment.startswith(b"JFIF\x00") and len(segment) >= 12:
                units, x_density, _y_density = struct.unpack_from(">BHH", segment, 7)
                if units == 1 and x_density:
                    dpi = sane_dpi(x_density)
                elif units == 2 and x_density:
                    dpi = sane_dpi(round(x_density * 2.54))
            elif marker in (
                0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
            ):
                if len(segment) < 6:
                    raise UnsupportedImage("truncated JPEG frame header")
                height, width = struct.unpack_from(">HH", segment, 1)
                components = segment[5]
                if not width or not height:
                    raise UnsupportedImage("JPEG has zero dimensions")
                return width, height, dpi, components
            pos += 2 + length
    except (IndexError, struct.error) as exc:
        raise UnsupportedImage("truncated JPEG") from exc
    raise UnsupportedImage("jpeg missing SOF")


def jpeg_info(data: bytes) -> tuple[int, int, int]:
    width, height, dpi, _components = jpeg_details(data)
    return width, height, dpi
