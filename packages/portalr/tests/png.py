"""A reader for the PNGs portalr draws: 8-bit RGB, one unfiltered scanline after another."""

import struct
import zlib

type Pixel = tuple[int, int, int]


def decode(data: bytes) -> tuple[int, int, list[list[Pixel]]]:
    """A PNG's width, height and rows, as :func:`portalr.brand.icons.encode` writes one."""
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    at, idat = 8, b""
    width = height = 0
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind, body = data[at + 4 : at + 8], data[at + 8 : at + 8 + length]
        (crc,) = struct.unpack(">I", data[at + 8 + length : at + 12 + length])
        assert crc == zlib.crc32(kind + body), kind
        if kind == b"IHDR":
            width, height, depth, colour, *_ = struct.unpack(">IIBBBBB", body)
            assert (depth, colour) == (8, 2)
        elif kind == b"IDAT":
            idat += body
        at += 12 + length
    raw = zlib.decompress(idat)
    stride = 1 + width * 3
    rows: list[list[Pixel]] = []
    for row in range(height):
        line = raw[row * stride : (row + 1) * stride]
        assert line[0] == 0
        rows.append([(line[i], line[i + 1], line[i + 2]) for i in range(1, stride, 3)])
    return width, height, rows
