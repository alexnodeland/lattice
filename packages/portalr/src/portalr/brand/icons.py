"""A kit's installable icons, drawn from its mark with nothing but the standard library.

A portal added to a home screen or installed on a desktop needs raster icons (a web app manifest
names PNGs; an iPhone takes only an opaque 180 pixel one). A kit may bring its own
(``assets.icons`` in ``brand.json``), or have them drawn here, once, when the kit is built:
``portalr brand icons``. Only a mark of plain shapes is drawn: ``polygon``, ``rect`` (square or
rounded) and ``circle``, each filled with a ``#rrggbb`` colour, which is what portalr's own marks
are. A mark with curves, a stylesheet or a gradient is refused with the reason, and the kit brings
its icons by hand (portalr ADR-0119).
"""

import math
import re
import struct
import xml.etree.ElementTree as ElementTree
import zlib
from dataclasses import dataclass
from typing import Final

from portalr.brand.tokens import BrandError

SIZES: Final = {"192": 192, "512": 512, "maskable": 512, "apple": 180}
"""Each icon a portal is installed with, by its name in ``assets.icons``, and its side in pixels."""

ANY_SHARE: Final = 0.7
"""How much of an icon's side the mark's longer side takes where the icon is shown whole."""

SAFE_RADIUS: Final = 0.4
"""A maskable icon's safe zone is a circle of 80% of its side: a mask may cut away all outside it
(the web app manifest specification), so the whole mark is inside the circle."""

SUBROWS: Final = 4
"""Rows sampled in each pixel row: a pixel's coverage is exact across and in quarters down."""

_SVG: Final = "{http://www.w3.org/2000/svg}"
_COLOUR = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_ARC: Final = 8
"""Segments in a rounded corner, and in each eighth of a circle's edge."""

type Point = tuple[float, float]
type Rgb = tuple[int, int, int]


@dataclass(frozen=True)
class Shape:
    """One filled polygon of a mark, in the mark's own coordinates."""

    points: tuple[Point, ...]
    fill: Rgb


def rgb(text: str) -> Rgb:
    """``#rgb`` or ``#rrggbb`` as its three bytes.

    Raises:
        BrandError: If `text` is neither.
    """
    if not _COLOUR.fullmatch(text):
        raise BrandError(f"{text!r}: a colour is #rgb or #rrggbb")
    digits = text[1:] if len(text) == 7 else "".join(each * 2 for each in text[1:])
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def _number(element: ElementTree.Element, name: str, default: float | None = None) -> float:
    text = element.get(name)
    if text is None:
        if default is None:
            raise BrandError(f"a <{element.tag.removeprefix(_SVG)}> with no {name}")
        return default
    try:
        value = float(text)
    except ValueError:
        raise BrandError(f"{name}={text!r} isn't a plain number") from None
    if not math.isfinite(value):
        raise BrandError(f"{name}={text!r} isn't a plain number")
    return value


def _rounded(x: float, y: float, w: float, h: float, r: float) -> tuple[Point, ...]:
    """A rectangle's outline with corners of radius `r`, clockwise from the top left's end."""
    r = min(r, w / 2, h / 2)
    points: list[Point] = []
    for cx, cy, start in (
        (x + w - r, y + r, -90),
        (x + w - r, y + h - r, 0),
        (x + r, y + h - r, 90),
        (x + r, y + r, 180),
    ):
        for step in range(_ARC + 1):
            angle = math.radians(start + 90 * step / _ARC)
            points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return tuple(points)


def _polygon(element: ElementTree.Element) -> tuple[Point, ...]:
    numbers = re.findall(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?", element.get("points", ""))
    if len(numbers) < 6 or len(numbers) % 2:
        raise BrandError("a <polygon> with fewer than three points")
    values = [float(each) for each in numbers]
    return tuple(zip(values[0::2], values[1::2], strict=True))


def shapes(svg: bytes) -> list[Shape]:
    """A mark's shapes, in the order they are painted.

    Raises:
        BrandError: If the mark holds anything but ``polygon``, ``rect`` and ``circle`` filled with
            a ``#rrggbb`` colour, naming what it holds.
    """
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as error:
        raise BrandError(f"not well-formed XML ({error})") from None
    drawn: list[Shape] = []
    for element in root.iter():
        name = element.tag.removeprefix(_SVG)
        if name in {"svg", "title", "desc"}:
            continue
        if name not in {"polygon", "rect", "circle"}:
            raise BrandError(
                f"a <{name}> can't be drawn into an icon: only polygon, rect and circle can"
            )
        for refused in ("transform", "class", "style", "opacity", "fill-opacity", "stroke"):
            if refused in element.attrib:
                raise BrandError(f"a <{name}> with {refused} can't be drawn into an icon")
        fill = rgb(element.get("fill", "none"))
        if name == "polygon":
            points = _polygon(element)
        elif name == "rect":
            x, y = _number(element, "x", 0), _number(element, "y", 0)
            w, h = _number(element, "width"), _number(element, "height")
            points = _rounded(x, y, w, h, _number(element, "rx", 0))
        else:
            cx, cy, r = _number(element, "cx", 0), _number(element, "cy", 0), _number(element, "r")
            count = _ARC * 8
            points = tuple(
                (
                    cx + r * math.cos(2 * math.pi * i / count),
                    cy + r * math.sin(2 * math.pi * i / count),
                )
                for i in range(count)
            )
        drawn.append(Shape(points, fill))
    if not drawn:
        raise BrandError("a mark with nothing in it to draw")
    return drawn


def _scanline(points: tuple[Point, ...], y: float) -> list[tuple[float, float]]:
    """The runs of a polygon at height `y`, by the even-odd rule, as pairs of x."""
    crossings: list[float] = []
    for (x0, y0), (x1, y1) in zip(points, (*points[1:], points[0]), strict=True):
        if (y0 <= y < y1) or (y1 <= y < y0):
            crossings.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
    crossings.sort()
    return list(zip(crossings[0::2], crossings[1::2], strict=True))


def _coverage(points: tuple[Point, ...]) -> dict[int, dict[int, float]]:
    """For each pixel row a polygon touches, each pixel's covered share, 0 to 1.

    The polygon is inside the icon, as :func:`_place` puts every shape, so no pixel is off it.
    """
    rows: dict[int, dict[int, float]] = {}
    ys = [y for _, y in points]
    for row in range(math.floor(min(ys)), math.ceil(max(ys))):
        cover: dict[int, float] = {}
        for sub in range(SUBROWS):
            for start, end in _scanline(points, row + (sub + 0.5) / SUBROWS):
                for pixel in range(math.floor(start), math.floor(end) + 1):
                    across = min(end, pixel + 1) - max(start, pixel)
                    cover[pixel] = cover.get(pixel, 0.0) + across / SUBROWS
        rows[row] = cover
    return rows


def _place(drawn: list[Shape], size: int, *, maskable: bool) -> list[Shape]:
    """The mark moved and scaled onto an icon of `size`: centred, and as large as is safe."""
    xs = [x for shape in drawn for x, _ in shape.points]
    ys = [y for shape in drawn for _, y in shape.points]
    left, top, width, height = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    if maskable:
        # The corners of the mark's box are its farthest points: they are inside the safe circle.
        scale = SAFE_RADIUS * size / (math.hypot(width, height) / 2)
    else:
        scale = ANY_SHARE * size / max(width, height)
    dx = size / 2 - (left + width / 2) * scale
    dy = size / 2 - (top + height / 2) * scale
    return [
        Shape(tuple((x * scale + dx, y * scale + dy) for x, y in shape.points), shape.fill)
        for shape in drawn
    ]


def draw(svg: bytes, paper: Rgb, size: int, *, maskable: bool = False) -> bytes:
    """An opaque square PNG of `size`: the mark, large and centred, on `paper`.

    With `maskable`, the whole mark is inside the central 80% circle that a launcher's mask leaves.

    Raises:
        BrandError: If the mark can't be drawn (see :func:`shapes`).
    """
    placed = _place(shapes(svg), size, maskable=maskable)
    rows = [[paper] * size for _ in range(size)]
    for shape in placed:
        for row, cover in _coverage(shape.points).items():
            line = rows[row]
            for pixel, share in cover.items():
                share = min(share, 1.0)
                line[pixel] = _mixed(line[pixel], shape.fill, share)
    return encode(size, size, rows)


def _mixed(old: Rgb, new: Rgb, share: float) -> Rgb:
    """`new` over `old`, by the `share` of the pixel it covers."""
    return (
        round(old[0] + (new[0] - old[0]) * share),
        round(old[1] + (new[1] - old[1]) * share),
        round(old[2] + (new[2] - old[2]) * share),
    )


def encode(width: int, height: int, rows: list[list[Rgb]]) -> bytes:
    """A PNG of 8-bit RGB rows, with no filter, the smallest the standard library makes."""
    raw = b"".join(b"\0" + bytes(c for pixel in row for c in pixel) for row in rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def header(data: bytes) -> tuple[int, int, int, int] | None:
    """A PNG's width, height, bit depth and colour type from its IHDR; None if it hasn't one."""
    if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n") or data[12:16] != b"IHDR":
        return None
    width, height, depth, colour_type = struct.unpack(">IIBB", data[16:26])
    return width, height, depth, colour_type


def set_of(svg: bytes, paper: Rgb) -> dict[str, bytes]:
    """Every icon a portal is installed with, by its name in ``assets.icons``.

    Raises:
        BrandError: If the mark can't be drawn.
    """
    return {
        name: draw(svg, paper, size, maskable=name == "maskable") for name, size in SIZES.items()
    }
