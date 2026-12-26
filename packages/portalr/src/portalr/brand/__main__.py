"""Write what the default kit generates: ``python -m portalr.brand <tokens.css>``.

The UIs' stylesheet, to the path given; and portalr's own installable icons, from its marks in
``docs/portalr/assets/brand/``, over the default kit's paper, to ``default/install/``.
"""

import sys
from pathlib import Path

from portalr.brand import compile_kit
from portalr.brand.draw import set_of
from portalr.brand.kit import default_theme

REPO = Path(__file__).parents[5]
"""The checkout: the marks are in its docs, which the wheel doesn't carry."""

MARKS = {"app": "mark-light.svg", "admin": "mark-admin-light.svg"}
"""The mark each UI's icons are drawn from, which is on light paper."""

ICONS = Path(__file__).parent / "default" / "install"


def icons(marks: Path = REPO / "docs" / "portalr" / "assets" / "brand") -> dict[str, bytes]:
    """Each of portalr's own icons, by file name, drawn from the marks in `marks`."""
    return {
        f"{ui}-{name}.png": data
        for ui, mark in MARKS.items()
        for name, data in set_of(_plain((marks / mark).read_bytes()), default_theme()[0]).items()
    }


def _plain(mark: bytes) -> bytes:
    """A docs mark as a kit's loader reads one.

    Without ``aria-labelledby``, which the docs' marks carry for the page they sit in and the
    kit's SVG allow-list doesn't take.
    """
    return mark.replace(b' aria-labelledby="title"', b"")


def main(argv: list[str]) -> None:
    """Write the default kit's stylesheet to the one path given, and its icons."""
    if len(argv) != 2:
        sys.exit("usage: python -m portalr.brand <tokens.css>")
    Path(argv[1]).write_text(compile_kit())
    ICONS.mkdir(exist_ok=True)
    for name, data in icons().items():
        (ICONS / name).write_bytes(data)


if __name__ == "__main__":
    main(sys.argv)
