"""A kit's installable icons: drawn from a mark of plain shapes, and the sizes a browser needs."""

import math

import pytest

from portalr.brand import icons
from portalr.brand.__main__ import ICONS, MARKS, REPO
from portalr.brand.__main__ import icons as defaults
from portalr.brand.kit import default_theme
from portalr.brand.tokens import BrandError
from tests.png import decode

PAPER = (246, 246, 248)
SQUARE = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    b'<title>t</title><desc>d</desc><rect x="2" y="2" width="6" height="6" fill="#ff0000"/></svg>'
)


def shapes(body: str) -> list[icons.Shape]:
    return icons.shapes(f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>'.encode())


def refused(body: str) -> str:
    with pytest.raises(BrandError) as raised:
        shapes(body)
    return str(raised.value)


def test_a_colour_is_three_or_six_hex_digits() -> None:
    assert icons.rgb("#6B2FA0") == (0x6B, 0x2F, 0xA0)
    assert icons.rgb("#f0a") == (0xFF, 0x00, 0xAA)
    for bad in ("none", "red", "#12345", "6B2FA0", "url(#a)"):
        with pytest.raises(BrandError, match="a colour is #rgb or #rrggbb"):
            icons.rgb(bad)


def test_a_polygon_a_rect_and_a_circle_are_drawn_as_filled_outlines() -> None:
    drawn = shapes(
        '<polygon points="0,0 4,0 4,4" fill="#000"/>'
        '<rect x="1" y="2" width="3" height="4" fill="#ffffff"/>'
        '<circle cx="5" cy="5" r="2" fill="#00ff00"/>'
    )
    triangle, rect, circle = drawn
    assert triangle.points == ((0, 0), (4, 0), (4, 4))
    assert triangle.fill == (0, 0, 0)
    assert rect.fill == (255, 255, 255)
    assert min(x for x, _ in rect.points) == pytest.approx(1)
    assert max(y for _, y in rect.points) == pytest.approx(6)
    assert len(circle.points) == 64
    assert all(math.hypot(x - 5, y - 5) == pytest.approx(2) for x, y in circle.points)


def test_a_rects_origin_is_zero_and_its_corners_are_rounded_by_rx_never_past_half() -> None:
    (plain,) = shapes('<rect width="4" height="2" fill="#000"/>')
    assert min(x for x, _ in plain.points) == pytest.approx(0)
    (round_,) = shapes('<rect width="4" height="2" rx="9" fill="#000"/>')
    # rx is held to half the shorter side: the corner of the box isn't a point of the outline.
    assert (0.0, 0.0) not in [(round(x, 6), round(y, 6)) for x, y in round_.points]
    assert max(y for _, y in round_.points) == pytest.approx(2)


def test_the_titles_of_a_mark_are_skipped_and_an_empty_one_is_refused() -> None:
    assert icons.shapes(SQUARE)[0].fill == (255, 0, 0)
    assert "nothing in it" in refused("<title>t</title>")


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ('<path d="M0 0L1 1" fill="#000"/>', "a <path> can't be drawn"),
        ('<g><rect width="1" height="1" fill="#000"/></g>', "a <g> can't be drawn"),
        ('<rect width="1" height="1" fill="#000" transform="scale(2)"/>', "with transform"),
        ('<rect width="1" height="1" fill="#000" class="a"/>', "with class"),
        ('<rect width="1" height="1" fill="#000" fill-opacity=".5"/>', "with fill-opacity"),
        ('<rect width="1" height="1" fill="#000" stroke="#fff"/>', "with stroke"),
        ('<rect width="1" height="1"/>', "a colour is #rgb or #rrggbb"),
        ('<rect height="1" fill="#000"/>', "a <rect> with no width"),
        ('<rect width="wide" height="1" fill="#000"/>', "isn't a plain number"),
        ('<rect width="nan" height="1" fill="#000"/>', "isn't a plain number"),
        ('<polygon points="0,0 1,1" fill="#000"/>', "fewer than three points"),
        ('<polygon points="0,0 1,1 2" fill="#000"/>', "fewer than three points"),
        ('<polygon fill="#000"/>', "fewer than three points"),
    ],
)
def test_a_mark_that_cant_be_drawn_is_refused_with_the_reason(body: str, why: str) -> None:
    assert why in refused(body)


def test_a_mark_that_isnt_xml_is_refused() -> None:
    with pytest.raises(BrandError, match="not well-formed XML"):
        icons.shapes(b"<svg")


def test_an_icon_is_a_square_png_of_its_side_with_the_mark_on_paper() -> None:
    for side in (192, 180):
        width, height, rows = decode(icons.draw(SQUARE, PAPER, side))
        assert (width, height) == (side, side)
        assert rows[0][0] == PAPER
        assert rows[side // 2][side // 2] == (255, 0, 0)


def test_a_marks_edge_is_blended_by_what_it_covers_of_a_pixel() -> None:
    # A 6-unit square scaled so its side is 0.7 of 100 pixels: an edge falls inside a pixel.
    _, _, rows = decode(icons.draw(SQUARE, (0, 0, 0), 100))
    edge = rows[50][14]  # the left edge is at x = 15: pixel 14 is empty, 15 full
    assert edge == (0, 0, 0)
    assert rows[50][15] == (255, 0, 0)
    _, _, rows = decode(icons.draw(SQUARE, (0, 0, 0), 101))
    blended = rows[50][15]  # the left edge is at 15.15: a pixel whose 85% is red
    assert 0 < blended[0] < 255
    assert blended[1:] == (0, 0)


def test_a_maskable_icons_mark_is_inside_its_safe_circle_and_an_any_icon_is_larger() -> None:
    svg = (REPO / "docs" / "portalr" / "assets" / "brand" / "mark-light.svg").read_bytes()
    size = 512
    _, _, rows = decode(icons.draw(svg, PAPER, size, maskable=True))
    drawn = [(x, y) for y, row in enumerate(rows) for x, pixel in enumerate(row) if pixel != PAPER]
    assert drawn
    farthest = max(math.hypot(x + 0.5 - size / 2, y + 0.5 - size / 2) for x, y in drawn)
    assert farthest <= icons.SAFE_RADIUS * size + 1, "the mark stays in the 80% circle"
    _, _, whole = decode(icons.draw(svg, PAPER, size))
    marked = sum(pixel != PAPER for row in whole for pixel in row)
    assert marked > len(drawn), "an icon shown whole takes more of its side"


def test_the_icons_of_a_kit_are_the_four_a_manifest_and_an_iphone_need() -> None:
    made = icons.set_of(SQUARE, PAPER)
    assert {name: icons.header(data) for name, data in made.items()} == {
        "192": (192, 192, 8, 2),
        "512": (512, 512, 8, 2),
        "maskable": (512, 512, 8, 2),
        "apple": (180, 180, 8, 2),
    }


def test_a_header_is_read_only_from_a_png() -> None:
    good = icons.draw(SQUARE, PAPER, 16)
    assert icons.header(good) == (16, 16, 8, 2)
    assert icons.header(good[:20]) is None
    assert icons.header(b"\x00" + good[1:]) is None
    assert icons.header(good[:12] + b"IDAT" + good[16:]) is None


def test_portalrs_own_icons_are_the_ones_its_marks_are_drawn_to() -> None:
    """The committed files are what ``python -m portalr.brand`` draws: same size, same pixels."""
    wanted = defaults()
    assert set(wanted) == {f"{ui}-{name}.png" for ui in MARKS for name in icons.SIZES}
    assert sorted(path.name for path in ICONS.iterdir()) == sorted(wanted)
    for name, data in wanted.items():
        assert decode((ICONS / name).read_bytes()) == decode(data), name
    paper = icons.rgb(default_theme()[0])
    assert decode((ICONS / "app-192.png").read_bytes())[2][0][0] == paper, "on its light paper"
