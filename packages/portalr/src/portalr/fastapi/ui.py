"""Serving the two built UIs: their files, an index for client-side routes, and their headers."""

import hashlib
import html
import re
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from portalr.brand.icons import SIZES
from portalr.brand.kit import Kit
from portalr.fastapi import install
from portalr.fastapi.install import DEFAULT_ICONS, Look, head, look, manifest
from portalr.fastapi.site import Site

UIS: Final = ("app", "admin")
"""The two UIs, each built into a directory of its own name."""

HASHED: Final = "assets"
"""The directory Vite writes its hashed files to, which never change under a name."""

IMMUTABLE: Final = "public, max-age=31536000, immutable"
NO_CACHE: Final = "no-cache"


def policy(site: Site) -> str:
    """The policy both UIs share: their own origin, and Supabase Auth for signing in.

    It matters because supabase-js keeps the session in ``localStorage`` (lattice RFC-0002). A
    Supabase project on a path of the application's own origin is already ``'self'``.
    It compiles no WebAssembly and evaluates no string, so neither ``'wasm-unsafe-eval'`` nor
    ``'unsafe-eval'`` is in it, as ADR-0041's amendment of 2026-10-22 decides; and
    ``scripts/check_wasm.py`` holds each build to no module, as ``web/wasm-allowlist.json`` lists.
    Where the deployment runs mini apps, ``frame-src`` names their origin, and where it hosts
    native files' editors, each editor's origin, whose shim frames the app's build there (portalr
    ADR-0055); and, where the portal is reached at several origins, the apps' and editors'
    origins beside each of them (portalr ADR-0084), each once, in order, and no wildcard: the
    UIs frame nothing else, and their own pages are still framed by no one (lattice RFC-0005).
    """
    supabase = urlsplit(site.supabase_url)
    connect = " ".join(
        ["'self'", *([site.supabase_url] if supabase.scheme in ("http", "https") else [])]
    )
    places = [(site.apps, site.editors), *((a.apps, a.editors) for a in site.aliases.values())]
    named = [
        each for apps, editors in places for each in (*([apps] if apps else []), *_origins(editors))
    ]
    frames = list(dict.fromkeys(named))
    return "; ".join(
        (
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self'",
            "img-src 'self' data:",
            "font-src 'self'",
            "manifest-src 'self'",
            f"connect-src {connect}",
            *([f"frame-src {' '.join(frames)}"] if frames else []),
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        )
    )


def _origins(editors: dict[str, str]) -> list[str]:
    """Each editor's origin, once, in the order they are named."""
    return [f"{parts.scheme}://{parts.netloc}" for parts in map(urlsplit, editors.values())]


def ui_router(site: Site, root: Path) -> APIRouter:
    """Serve each UI from ``root/<name>``, as Vite built it."""
    router = APIRouter(include_in_schema=False)
    headers = {
        "Content-Security-Policy": policy(site),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    for name in UIS:
        _installable(router, name, look(site.kit, name), headers)
        _serve(router, name, (root / name).resolve(), headers, site.kit)
    if site.kit is not None:
        _brand(router, site.kit)
    else:
        _own_icons(router)
    return router


MOUNT: Final = install.MOUNT
"""Where an application mounts portalr's router, which the UIs' builds are made for."""

TYPES: Final = {
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}

SVG_POLICY: Final = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
"""What an SVG of a kit may do opened on its own: draw itself, and nothing else."""


def _brand(router: APIRouter, kit: Kit) -> None:
    """Serve a kit's files under its hash, and nothing else: an unknown path or hash is 404."""

    @router.api_route("/brand/{version}/{path:path}", methods=["GET", "HEAD"])
    async def brand(version: str, path: str) -> Response:
        data = kit.files.get(path) if version == kit.hash else None
        if data is None:
            raise HTTPException(status_code=404, detail="no such file in the brand kit")
        suffix = Path(path).suffix
        headers = {
            "Cache-Control": IMMUTABLE,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            **({"Content-Security-Policy": SVG_POLICY} if suffix == ".svg" else {}),
        }
        return Response(data, media_type=TYPES[suffix], headers=headers)


MANIFEST: Final = "application/manifest+json"


def _installable(router: APIRouter, ui: str, installed: Look, headers: dict[str, str]) -> None:
    """Serve `ui`'s manifest, to anyone.

    A browser fetches it with no credentials, and it holds only what the page's head already
    shows a visitor who hasn't signed in.
    """
    body = manifest(installed, ui)

    @router.api_route(f"/{ui}.webmanifest", methods=["GET", "HEAD"])
    async def serve_manifest() -> Response:
        return JSONResponse(
            body, media_type=MANIFEST, headers={**headers, "Cache-Control": NO_CACHE}
        )


def _own_icons(router: APIRouter) -> None:
    """Serve portalr's own icons, by name, where the deployment has no kit of its own."""
    names = {f"{ui}-{each}.png" for ui in UIS for each in SIZES}

    @router.api_route("/icons/{name}", methods=["GET", "HEAD"])
    async def icon(name: str) -> Response:
        if name not in names:
            raise HTTPException(status_code=404, detail="no such icon")
        return FileResponse(
            DEFAULT_ICONS / name,
            media_type=TYPES[".png"],
            headers={"Cache-Control": NO_CACHE, "X-Content-Type-Options": "nosniff"},
        )


def _matches(asked: str | None, tag: str) -> bool:
    """Whether an ``If-None-Match`` names this tag: ``*``, or a list, weak tags compared weakly."""
    if asked is None:
        return False
    return any(each.strip().removeprefix("W/") in ("*", tag) for each in asked.split(","))


class UnbrandableIndex(ValueError):
    """A built UI's index the kit can't be put in: it has no ``<title>`` or no ``</head>``."""


def branded(index: str, kit: Kit | None, ui: str) -> str:
    """A UI's index with the deployment in place before the first paint.

    Its name in the tab, its icons, its manifest, its theme colour in each scheme and, with a
    kit, its stylesheet after the UI's own, so that the kit's tokens are the page's: what base.css
    declares again under a selector, colour-blind mode's palettes and admin's density, still wins
    there. Every word is escaped, and placed as text, never read as a pattern.

    An index that hasn't one ``<title>`` and one ``</head>`` can't be filled in, as a comment or a
    script holding either could put the deployment where the page never reads it. Without a kit it
    is left as it was built: it is portalr's own page still, which can't be installed.

    Raises:
        UnbrandableIndex: If such an index is to have a kit, whose name it wouldn't show.
    """
    title = re.search(r"<title>[^<]*</title>", index)
    if title is None or index.count("<title>") != 1 or index.count("</head>") != 1:
        if kit is None:
            return index
        raise UnbrandableIndex(f"the {ui} UI's index has no single <title> and </head>")
    installed = look(kit, ui)
    named = f"<title>{html.escape(installed.name)}</title>"
    index = f"{index[: title.start()]}{named}{index[title.end() :]}"
    # In place of the end tag and the indent before it, so the first line is indented as the rest.
    return re.sub(r"[ \t]*</head>", lambda _: f"{head(installed, ui)}\n  </head>", index, count=1)


def _serve(
    router: APIRouter, name: str, built: Path, headers: dict[str, str], kit: Kit | None
) -> None:
    def file(path: Path, cache: str) -> Response:
        return FileResponse(path, headers={**headers, "Cache-Control": cache})

    index = built / "index.html"
    # The index is read and branded once, as the application starts: a build a kit can't be put in
    # fails the start, as a kit with a fault does.
    page: tuple[str, str] | None = None
    if index.is_file():
        text = branded(index.read_text(encoding="utf-8"), kit, name)
        page = (text, '"' + hashlib.sha256(text.encode()).hexdigest()[:32] + '"')

    @router.get(f"/{name}")
    async def redirect() -> Response:
        return RedirectResponse(f"{name}/", status_code=308)

    @router.get(f"/{name}/{{path:path}}")
    async def serve(path: str, request: Request) -> Response:
        try:
            wanted = (built / path).resolve()
        except ValueError:  # a path no file can have, such as one with a NUL
            wanted = built
        hashed = wanted.is_relative_to(built / HASHED)
        if wanted != index and wanted.is_relative_to(built) and wanted.is_file():
            return file(wanted, IMMUTABLE if hashed else NO_CACHE)
        if hashed:
            # An asset that isn't there is missing, not a client-side route.
            raise HTTPException(status_code=404, detail="no such asset")
        if not index.is_file():
            raise HTTPException(status_code=404, detail="this UI isn't built")
        # A client-side route, or the index by its name: the index renders it, branded.
        if page is None:  # built since the application started: served as built
            return file(index, NO_CACHE)
        text, tag = page
        cached = {**headers, "Cache-Control": NO_CACHE, "ETag": tag}
        if _matches(request.headers.get("if-none-match"), tag):
            return Response(status_code=304, headers=cached)
        return Response(text, media_type="text/html; charset=utf-8", headers=cached)
