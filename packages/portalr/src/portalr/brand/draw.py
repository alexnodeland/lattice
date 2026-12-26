"""Draw a kit's installable icons from its mark, with resvg (portalr ADR-0119).

Only ``portalr brand icons`` and ``python -m portalr.brand`` import this module, and it needs the
``icons`` extra (``resvg-py``); a running portal never does. The mark goes through the allow-list
a kit's loader applies to every SVG first (no script, link, outside file or text), since resvg
itself would read a file an ``<image>`` named by its path. It is then nested in an outer SVG of
the icon's own side, over a full rectangle of the kit's paper, and resvg draws all of it: the
mark at 0.7 of the side, or, for the maskable icon, whole inside the central circle of 80% of the
side that a launcher's mask leaves.
"""

import math
import re
import struct
import xml.etree.ElementTree as ElementTree
import zlib
from typing import Final

from portalr.brand.icons import SIZES
from portalr.brand.kit import SVG, svg_faults
from portalr.brand.tokens import BrandError

EXTRA: Final = "icons"
"""The extra that brings resvg."""

ANY_SHARE: Final = 0.7
"""How much of an icon's side the mark's box takes where the icon is shown whole."""

SAFE_RADIUS: Final = 0.4
"""A maskable icon's safe zone is a circle of 80% of its side."""

MASKABLE_SHARE: Final = SAFE_RADIUS * 2 / math.sqrt(2)
"""The side of the largest square inside the safe circle, as a share of the icon's: the mark's
whole box, corners included, then stays inside it."""

_PAPER = re.compile(r"^#[0-9a-fA-F]{6}$")
_VIEW_BOX = re.compile(r"^\s*-?[\d.]+[\s,]+-?[\d.]+[\s,]+[\d.]+[\s,]+[\d.]+\s*$")


def _render(svg: str) -> bytes:
    """Resvg's PNG of `svg`, with no system fonts; or, without the extra, what to install.

    Raises:
        BrandError: If resvg isn't installed, or can't draw it.
    """
    try:
        import resvg_py
    except ImportError:
        raise BrandError(
            f"drawing icons needs resvg: install portalr's extra, `pip install 'portalr[{EXTRA}]'`"
        ) from None
    try:
        return resvg_py.svg_to_bytes(svg_string=svg, skip_system_fonts=True)
    except ValueError as error:
        raise BrandError(f"resvg can't draw the mark: {error}") from None


def outer(mark: bytes, paper: str, side: int, *, maskable: bool) -> str:
    """The SVG of one icon: `paper`, and `mark` nested in it, centred.

    Raises:
        BrandError: If the mark breaks the kit's SVG allow-list or has no ``viewBox``, or `paper`
            isn't ``#rrggbb``.
    """
    if not _PAPER.fullmatch(paper):
        raise BrandError(f"{paper!r}: the paper is #rrggbb")
    if faults := svg_faults("the mark", mark):
        raise BrandError("\n".join(faults))
    root = ElementTree.fromstring(mark)
    box = root.get("viewBox", "")
    if not _VIEW_BOX.fullmatch(box):
        raise BrandError("the mark has no viewBox of four numbers to place it by")
    share = MASKABLE_SHARE if maskable else ANY_SHARE
    inner = side * share
    for name in ("width", "height", "x", "y"):
        root.attrib.pop(name, None)
    root.set("x", f"{(side - inner) / 2:.4f}")
    root.set("y", f"{(side - inner) / 2:.4f}")
    root.set("width", f"{inner:.4f}")
    root.set("height", f"{inner:.4f}")
    ElementTree.register_namespace("", SVG[1:-1])
    nested = ElementTree.tostring(root, encoding="unicode")
    return (
        f'<svg xmlns="{SVG[1:-1]}" width="{side}" height="{side}" viewBox="0 0 {side} {side}">'
        f'<rect width="{side}" height="{side}" fill="{paper}"/>{nested}</svg>'
    )


def _unfiltered(raw: bytes, width: int, height: int, bpp: int) -> list[bytearray]:
    """A PNG's scanlines with their filters undone (the PNG specification's five)."""
    stride = width * bpp
    rows: list[bytearray] = []
    for y in range(height):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1 :][:stride])
        above = rows[-1] if rows else bytearray(stride)
        for x in range(stride):
            left = line[x - bpp] if x >= bpp else 0
            up_left = above[x - bpp] if x >= bpp else 0
            if kind == 1:
                line[x] = (line[x] + left) & 255
            elif kind == 2:
                line[x] = (line[x] + above[x]) & 255
            elif kind == 3:
                line[x] = (line[x] + (left + above[x]) // 2) & 255
            elif kind == 4:
                guess = left + above[x] - up_left
                near = [abs(guess - each) for each in (left, above[x], up_left)]
                best = (left, above[x], up_left)[near.index(min(near))]
                line[x] = (line[x] + best) & 255
        rows.append(line)
    return rows


def _chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def opaque_rgb(png: bytes) -> bytes:
    """Resvg's 8-bit RGBA PNG as an RGB one, which has no alpha channel to be see-through by.

    The icon is a full rectangle of paper with the mark over it, so every pixel is opaque.

    Raises:
        BrandError: If it isn't an 8-bit RGBA PNG, or a pixel of it isn't opaque.
    """
    width, height, depth, colour = struct.unpack(">IIBB", png[16:26])
    if (depth, colour) != (8, 6):
        raise BrandError("resvg wrote a PNG that isn't 8-bit RGBA")
    at, data = 8, b""
    while at < len(png):
        (length,) = struct.unpack(">I", png[at : at + 4])
        if png[at + 4 : at + 8] == b"IDAT":
            data += png[at + 8 : at + 8 + length]
        at += 12 + length
    rows = _unfiltered(zlib.decompress(data), width, height, 4)
    if any(row[3::4].count(255) != width for row in rows):
        raise BrandError("an icon has a see-through pixel")
    raw = b"".join(
        b"\0" + b"".join(bytes(row[i : i + 3]) for i in range(0, len(row), 4)) for row in rows
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw, 9))
        + _chunk(b"IEND", b"")
    )


def draw(mark: bytes, paper: str, side: int, *, maskable: bool = False) -> bytes:
    """An opaque RGB PNG of `side` pixels: the mark on `paper`.

    Raises:
        BrandError: If resvg isn't installed, the mark can't be placed, or resvg can't draw it.
    """
    return opaque_rgb(_render(outer(mark, paper, side, maskable=maskable)))


def set_of(mark: bytes, paper: str) -> dict[str, bytes]:
    """Every icon a portal is installed with, by its name in ``assets.icons``.

    Raises:
        BrandError: As :func:`draw` does.
    """
    return {
        name: draw(mark, paper, side, maskable=name == "maskable") for name, side in SIZES.items()
    }
