"""What a kit's installable icons are: their names, their sides, and how a PNG's header says so.

A portal added to a home screen or installed on a desktop needs raster icons (a web app manifest
names PNGs; an iPhone takes only an opaque 180 pixel one). A kit brings its own
(``assets.icons`` in ``brand.json``), or has them drawn from its mark by ``portalr brand icons``,
which is :mod:`portalr.brand.draw` and needs the ``icons`` extra. A running portal imports only
this module (portalr ADR-0119).
"""

import struct
from typing import Final

SIZES: Final = {"192": 192, "512": 512, "maskable": 512, "apple": 180}
"""Each icon a portal is installed with, by its name in ``assets.icons``, and its side in pixels."""


def header(data: bytes) -> tuple[int, int, int, int] | None:
    """A PNG's width, height, bit depth and colour type from its IHDR; None if it hasn't one."""
    if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n") or data[12:16] != b"IHDR":
        return None
    width, height, depth, colour_type = struct.unpack(">IIBB", data[16:26])
    return width, height, depth, colour_type
