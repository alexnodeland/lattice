"""What makes a portal installable: its web app manifest, and the page's head that points to it.

A browser adds a portal to a home screen, or installs it on a desktop, from a manifest and icons.
They are the deployment's: the name, the colours and the icons are its brand kit's, or portalr's
own where it has none (lattice RFC-0007, portalr ADR-0119). The manifest and the head say nothing
that the page's title, icon and theme colour don't already say to anyone who opens it, so both
are served to a visitor who hasn't signed in, as a browser asks for a manifest without credentials.
"""

import html
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from portalr.brand.icons import SIZES
from portalr.brand.kit import Kit, default_theme

MOUNT: Final = "/portalr"
"""Where an application mounts portalr's router, which the UIs' builds are made for."""

DEFAULT_ICONS: Final = Path(__file__).parents[1] / "brand" / "default" / "install"
"""portalr's own icons, which ``python -m portalr.brand`` draws: ``<ui>-<name>.png``."""

DEFAULTS: Final = {"app": ("portalr", "portalr"), "admin": ("portalr admin", "admin")}
"""What a portal with no kit is called, in full and on a home screen, by UI."""

SHORT: Final = 12
"""How long a name may be where a home screen has room for little."""

PURPOSES: Final = {"192": "any", "512": "any", "maskable": "maskable"}
"""Each icon the manifest lists, and what it is for. The Apple one is the page's, not its."""


@dataclass(frozen=True)
class Look:
    """What one UI of one deployment is installed as."""

    name: str
    short_name: str
    description: str | None
    light: str
    dark: str
    icons: dict[str, str]
    """Where each icon is, by its name in :data:`portalr.brand.icons.SIZES`; empty where the kit
    brings none."""
    favicon: str | None
    stylesheet: str | None


def short(name: str) -> str:
    """`name` as it fits under an icon: itself, or what of it fits, cut between words if it can."""
    if len(name) <= SHORT:
        return name
    cut = name[: SHORT + 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut else name[:SHORT]).rstrip()


def look(kit: Kit | None, ui: str) -> Look:
    """What `ui` of a deployment with `kit`, or none, is installed as."""
    if kit is None:
        name, short_name = DEFAULTS[ui]
        light, dark = default_theme()
        icons = {each: f"{MOUNT}/icons/{ui}-{each}.png" for each in SIZES}
        return Look(name, short_name, None, light, dark, icons, icons["192"], None)
    identity = kit.brand.identity
    name = identity.admin if ui == "admin" else identity.app
    app_short = identity.short or short(identity.app)
    # Admin's is the cut of its name, unless that is the app's too, as "Your product admin" cut is
    # "Your product": two icons of one name, so then admin's is its own word.
    cut = short(name)
    short_name = app_short if ui == "app" else "Admin" if cut == app_short else cut
    light, dark = kit.theme
    declared = kit.brand.assets.icons
    icons = (
        {}
        if declared is None
        else {k: f"{MOUNT}/{kit.base}{v}" for k, v in declared.paths().items()}
    )
    return Look(
        name,
        short_name,
        kit.brand.copy_.tagline,
        light,
        dark,
        icons,
        f"{MOUNT}/{kit.base}{kit.brand.assets.favicon}",
        f"{MOUNT}/{kit.base}brand.css",
    )


def manifest_url(ui: str) -> str:
    """Where `ui`'s manifest is served: beside the UI, not in it, which the UI's routes own."""
    return f"{MOUNT}/{ui}.webmanifest"


def scope(ui: str) -> str:
    """The pages a UI's installed window stays in: its own."""
    return f"{MOUNT}/{ui}/"


def manifest(installed: Look, ui: str) -> dict[str, object]:
    """The web app manifest of `ui`: standalone, in the deployment's name, colours and icons.

    Its ``id`` is the UI's own path, which no kit changes, so a portal that changes its brand is
    still the app people installed. A kit with no icons gives a manifest with none: a browser
    then won't offer to install it, which the kit's own check says.
    """
    return {
        "id": scope(ui),
        "name": installed.name,
        "short_name": installed.short_name,
        **({"description": installed.description} if installed.description else {}),
        "start_url": scope(ui),
        "scope": scope(ui),
        "display": "standalone",
        "background_color": installed.light,
        "theme_color": installed.light,
        "icons": [
            {
                "src": installed.icons[each],
                "sizes": f"{SIZES[each]}x{SIZES[each]}",
                "type": "image/png",
                "purpose": purpose,
            }
            for each, purpose in PURPOSES.items()
            if each in installed.icons
        ],
    }


def head(installed: Look, ui: str) -> str:
    """The tags that put a page's name, icon, colours and manifest in place, as lines of a head.

    The theme colour is one meta for each scheme (the paper, as the page draws it); iOS opens a
    page added to the home screen without the browser's chrome from the two ``apple-mobile`` metas
    and takes its icon from ``apple-touch-icon``; the same, for others, is the manifest.
    """

    def esc(text: str) -> str:
        return html.escape(text, quote=True)

    lines = [
        *([f'<link rel="icon" href="{esc(installed.favicon)}" />'] if installed.favicon else []),
        f'<link rel="manifest" href="{esc(manifest_url(ui))}" />',
        *(
            f'<meta name="theme-color" media="(prefers-color-scheme: {scheme})"'
            f' content="{esc(paper)}" />'
            for scheme, paper in (("light", installed.light), ("dark", installed.dark))
        ),
        '<meta name="mobile-web-app-capable" content="yes" />',
        '<meta name="apple-mobile-web-app-capable" content="yes" />',
        f'<meta name="apple-mobile-web-app-title" content="{esc(installed.short_name)}" />',
        '<meta name="apple-mobile-web-app-status-bar-style" content="default" />',
        *(
            [f'<link rel="apple-touch-icon" sizes="180x180" href="{esc(apple)}" />']
            if (apple := installed.icons.get("apple"))
            else []
        ),
        *(
            [f'<link rel="stylesheet" href="{esc(installed.stylesheet)}" />']
            if installed.stylesheet
            else []
        ),
    ]
    return "\n".join(f"    {line}" for line in lines)
