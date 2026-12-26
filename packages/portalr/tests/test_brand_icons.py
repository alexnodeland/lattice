"""A kit's installable icons: drawn by resvg from the mark, opaque, at the sizes a browser needs."""

import math
import struct
import zlib
from pathlib import Path

import pytest

from portalr.brand import draw, icons
from portalr.brand.__main__ import ICONS, MARKS, REPO
from portalr.brand.__main__ import icons as defaults
from portalr.brand.kit import default_theme
from portalr.brand.tokens import BrandError
from tests.png import Pixel, decode

PAPER = "#f6f6f8"
PAPER_RGB = (246, 246, 248)
SQUARE = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    b'<title>t</title><rect x="2" y="2" width="6" height="6" fill="#ff0000"/></svg>'
)
TOLERANCE = 2
"""How far a channel of resvg's drawing may differ between platforms and versions."""


def test_an_icon_is_a_square_rgb_png_of_its_side_with_the_mark_on_paper() -> None:
    for side in (192, 180):
        width, height, rows = decode(draw.draw(SQUARE, PAPER, side))
        assert (width, height) == (side, side)
        assert rows[0][0] == PAPER_RGB
        assert rows[side // 2][side // 2] == (255, 0, 0)


def test_the_four_icons_are_the_sizes_a_manifest_and_an_iphone_need() -> None:
    made = draw.set_of(SQUARE, PAPER)
    assert {name: icons.header(data) for name, data in made.items()} == {
        "192": (192, 192, 8, 2),
        "512": (512, 512, 8, 2),
        "maskable": (512, 512, 8, 2),
        "apple": (180, 180, 8, 2),
    }


def test_the_marks_box_is_seven_tenths_of_the_side_and_inside_the_safe_circle_if_maskable() -> None:
    side = 500
    _, _, whole = decode(draw.draw(SQUARE, PAPER, side))
    _, _, safe = decode(draw.draw(SQUARE, PAPER, side, maskable=True))

    def red(rows: list[list[Pixel]]) -> list[tuple[int, int]]:
        return [(x, y) for y, row in enumerate(rows) for x, p in enumerate(row) if p == (255, 0, 0)]

    # The 6-unit square in a 10-unit box: 0.7 of the side is 350, so the square is 210 across.
    xs = [x for x, _ in red(whole)]
    assert max(xs) - min(xs) + 1 == pytest.approx(210, abs=2)
    # Maskable: the box's corners are in the circle, so the square's are well inside it.
    farthest = max(math.hypot(x + 0.5 - side / 2, y + 0.5 - side / 2) for x, y in red(safe))
    assert farthest <= icons_safe(side)
    assert len(red(safe)) < len(red(whole))


def icons_safe(side: int) -> float:
    return draw.SAFE_RADIUS * side


def test_a_marks_whole_box_is_inside_the_safe_circle_whatever_it_draws() -> None:
    corners = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        b'<rect width="10" height="10" fill="#00ff00"/></svg>'
    )
    side = 512
    _, _, rows = decode(draw.draw(corners, PAPER, side, maskable=True))
    drawn = [(x, y) for y, row in enumerate(rows) for x, p in enumerate(row) if p != PAPER_RGB]
    farthest = max(math.hypot(x + 0.5 - side / 2, y + 0.5 - side / 2) for x, y in drawn)
    assert farthest <= icons_safe(side) + 1


@pytest.mark.parametrize(
    ("mark", "why"),
    [
        (b"<svg", "not well-formed XML"),
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>', "isn't allowed in a mark"),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:x="http://www.w3.org/1999/xlink"'
            b' viewBox="0 0 4 4"><image width="4" height="4" x:href="/etc/hosts"/></svg>',
            "isn't allowed",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 4"><text>hi</text></svg>',
            "isn't allowed in a mark",
        ),
        (b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>', "no viewBox"),
    ],
)
def test_a_mark_that_breaks_the_allow_list_is_refused_before_resvg_sees_it(
    mark: bytes, why: str
) -> None:
    with pytest.raises(BrandError, match=why):
        draw.draw(mark, PAPER, 64)


def test_a_mark_that_names_a_file_never_has_it_read(tmp_path: Path) -> None:
    """resvg itself reads a file an <image> names by its path: the allow-list is what stops it."""
    secret = tmp_path / "secret.png"
    secret.write_bytes(draw.draw(SQUARE, "#00ff00", 16))
    hostile = (
        b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
        b' viewBox="0 0 16 16"><image width="16" height="16" xlink:href="%s"/></svg>'
        % str(secret).encode()
    )
    with pytest.raises(BrandError):
        draw.set_of(hostile, PAPER)
    # Without the gate resvg would draw the file: its green paper, over this page's own.
    bypassed = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
        f' width="16" height="16"><rect width="16" height="16" fill="{PAPER}"/>'
        f'<image width="16" height="16" xlink:href="{secret}"/></svg>'
    )
    assert decode(draw.opaque_rgb(draw._render(bypassed)))[2][1][1] == (0, 255, 0)


def test_a_paper_that_isnt_a_colour_is_refused() -> None:
    for bad in ("red", "#fff", 'url(" onload="x)'):
        with pytest.raises(BrandError, match="the paper is #rrggbb"):
            draw.draw(SQUARE, bad, 64)


def test_without_the_extra_the_command_says_which_to_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(__import__("sys").modules, "resvg_py", None)
    with pytest.raises(BrandError) as raised:
        draw.draw(SQUARE, PAPER, 64)
    assert str(raised.value) == (
        "drawing icons needs resvg: install portalr's extra, `pip install 'portalr[icons]'`"
    )


def test_resvg_refusing_a_drawing_is_a_fault_of_the_mark() -> None:
    with pytest.raises(BrandError, match="resvg can't draw the mark"):
        draw._render("<not-svg/>")


def png_of(rows: list[bytes], width: int, depth_colour: tuple[int, int] = (8, 6)) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    ihdr = struct.pack(">IIBBBBB", width, len(rows), *depth_colour, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + chunk(b"IEND", b"")
    )


def filtered(kind: int, line: bytes, above: bytes, bpp: int = 4) -> bytes:
    """One scanline as a PNG encoder filters it: the specification's five, written independently."""
    out = bytearray([kind])
    for x, byte in enumerate(line):
        a = line[x - bpp] if x >= bpp else 0
        b = above[x]
        c = above[x - bpp] if x >= bpp else 0
        if kind == 0:
            guess = 0
        elif kind == 1:
            guess = a
        elif kind == 2:
            guess = b
        elif kind == 3:
            guess = (a + b) // 2
        else:
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            guess = a if pa <= pb and pa <= pc else b if pb <= pc else c
        out.append((byte - guess) & 255)
    return bytes(out)


def test_every_png_filter_is_undone_to_the_rows_that_were_filtered() -> None:
    width = 5

    def pixel_line(y: int) -> bytes:
        return b"".join(
            bytes([(x * 37 + y * 91) % 256, (x * y) % 256, (x + y * 53) % 256, 255])
            for x in range(width)
        )

    lines = [pixel_line(y) for y in range(6)]
    for kind in range(5):
        raw, above = [], bytes(width * 4)
        for line in lines:
            raw.append(filtered(kind, line, above))
            above = line
        png = png_of(raw, width)
        rgb = decode(draw.opaque_rgb(png))[2]
        expected = [
            [(line[i], line[i + 1], line[i + 2]) for i in range(0, len(line), 4)] for line in lines
        ]
        assert rgb == expected, kind


def test_a_png_that_isnt_8_bit_rgba_or_has_a_see_through_pixel_is_refused() -> None:
    with pytest.raises(BrandError, match="isn't 8-bit RGBA"):
        draw.opaque_rgb(png_of([b"\0" + bytes(3)], 1, (8, 2)))
    clear = b"\0" + bytes([1, 2, 3, 254])
    with pytest.raises(BrandError, match="see-through pixel"):
        draw.opaque_rgb(png_of([clear], 1))


def test_a_header_is_read_only_from_a_png() -> None:
    good = draw.draw(SQUARE, PAPER, 16)
    assert icons.header(good) == (16, 16, 8, 2)
    assert icons.header(good[:20]) is None
    assert icons.header(b"\x00" + good[1:]) is None
    assert icons.header(good[:12] + b"IDAT" + good[16:]) is None


def test_portalrs_own_icons_are_the_ones_its_marks_are_drawn_to() -> None:
    """The committed files are what ``python -m portalr.brand`` draws, within resvg's tolerance.

    resvg draws with tiny-skia in floating point, and its anti-aliased edges may differ by a step
    between a Mac and a Linux CI runner or between releases, so pixels are compared, each channel
    within :data:`TOLERANCE`, not bytes.
    """
    wanted = defaults()
    assert set(wanted) == {f"{ui}-{name}.png" for ui in MARKS for name in icons.SIZES}
    assert sorted(path.name for path in ICONS.iterdir()) == sorted(wanted)
    for name, data in wanted.items():
        kept, drawn = decode((ICONS / name).read_bytes()), decode(data)
        assert kept[:2] == drawn[:2], name
        worst = max(
            abs(a - b)
            for kept_row, drawn_row in zip(kept[2], drawn[2], strict=True)
            for kept_pixel, drawn_pixel in zip(kept_row, drawn_row, strict=True)
            for a, b in zip(kept_pixel, drawn_pixel, strict=True)
        )
        assert worst <= TOLERANCE, name
    assert decode((ICONS / "app-192.png").read_bytes())[2][0][0] == tuple(
        int(default_theme()[0][i : i + 2], 16) for i in (1, 3, 5)
    )
    assert (REPO / "docs" / "portalr" / "assets" / "brand" / "mark-light.svg").is_file()
