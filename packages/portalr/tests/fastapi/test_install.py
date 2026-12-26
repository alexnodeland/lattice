"""A portal that can be installed: its manifest, its head, its icons, for any deployment (#1425)."""

import html
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from grantr.grants import Grants
from portalr.brand.icons import SIZES, header
from portalr.fastapi import Site, install, ui
from portalr.fastapi.install import SHORT, head, look, manifest, short
from portalr.fastapi.ui import NO_CACHE, UnbrandableIndex, branded
from portalr.invites import Invite
from tests.fastapi.conftest import INDEX, Stack, app_for
from tests.kits import without_icons

BRAND = Path(__file__).parents[2] / "src" / "portalr" / "brand"
URL, KEY = "https://project.supabase.co", "sb_publishable_x"
OWN = Site(supabase_url=URL, supabase_key=KEY)
KIT = Site(supabase_url=URL, supabase_key=KEY, brand=BRAND / "template")


@pytest.fixture
def bare(tmp_path: Path) -> Site:
    """A kit with a mark and no installable icons."""
    kit = without_icons(tmp_path / "bare", "examples/calm")
    return Site(supabase_url=URL, supabase_key=KEY, brand=kit)


@pytest.fixture
def serving(
    grants: Grants, stack: Stack, invite: Invite, ui: Path
) -> Callable[[Site], httpx.AsyncClient]:
    """A client of the application for a site, with both UIs built, which sends no credentials."""
    for name in ("app", "admin"):
        (ui / name).mkdir(exist_ok=True)
        (ui / name / "index.html").write_text(INDEX)

    def client(site: Site) -> httpx.AsyncClient:
        app = app_for(grants, stack.readers(), invite, ui, site=site)
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://app/portalr"
        )

    return client


def head_of(text: str) -> str:
    return text[text.index("<head>") : text.index("</head>")]


@pytest.mark.parametrize("which", ["app", "admin"])
async def test_the_manifest_of_a_portal_with_no_kit_is_portalrs_own(
    serving: Callable[[Site], httpx.AsyncClient], which: str
) -> None:
    async with serving(OWN) as client:
        response = await client.get(f"/{which}.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/manifest+json"
    assert response.headers["cache-control"] == NO_CACHE
    assert response.headers["x-content-type-options"] == "nosniff"
    body = response.json()
    assert body["id"] == body["start_url"] == body["scope"] == f"/portalr/{which}/"
    assert body["display"] == "standalone"
    assert body["name"] == ("portalr" if which == "app" else "portalr admin")
    assert body["short_name"] == ("portalr" if which == "app" else "admin")
    assert re.fullmatch(r"#[0-9a-f]{6}", body["theme_color"])
    assert body["background_color"] == body["theme_color"]
    assert [(i["sizes"], i["purpose"]) for i in body["icons"]] == [
        ("192x192", "any"),
        ("512x512", "any"),
        ("512x512", "maskable"),
    ]
    assert "description" not in body


async def test_every_icon_a_manifest_names_is_there_at_the_size_it_says(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    """A browser fetches each icon: one missing or of the wrong size fails the manifest."""
    for site in (OWN, KIT):
        async with serving(site) as client:
            for ui in ("app", "admin"):
                body = (await client.get(f"/{ui}.webmanifest")).json()
                for icon in body["icons"]:
                    src = icon["src"].removeprefix("/portalr")
                    response = await client.get(src)
                    assert response.status_code == 200, icon
                    assert response.headers["content-type"] == "image/png"
                    side = int(icon["sizes"].split("x")[0])
                    assert header(response.content) == (side, side, 8, 2), icon


async def test_the_two_uis_are_two_installs_with_two_marks(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    async with serving(OWN) as client:
        app = (await client.get("/app.webmanifest")).json()
        admin = (await client.get("/admin.webmanifest")).json()
        icons = [
            (await client.get(m["icons"][0]["src"].removeprefix("/portalr"))).content
            for m in (app, admin)
        ]
    assert app["id"] != admin["id"]
    assert icons[0] != icons[1], "admin's mark opens the other way"


async def test_a_manifest_is_served_to_a_visitor_with_no_session(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    """A browser asks for it with no credentials; the application's other routes refuse that."""
    async with serving(KIT) as client:
        assert (await client.get("/v1/logs")).status_code == 401, "a read needs a caller"
        for path in ("/app.webmanifest", "/admin.webmanifest", "/app/"):
            assert (await client.get(path)).status_code == 200, path
        assert (await client.head("/app.webmanifest")).status_code == 200


async def test_the_manifest_gives_away_what_the_page_shows_and_no_more(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    async with serving(KIT) as client:
        manifest_ = (await client.get("/app.webmanifest")).json()
        page = (await client.get("/app/")).text
    names = {"id", "name", "short_name", "start_url", "scope", "display", "background_color"}
    assert set(manifest_) == names | {"theme_color", "icons"}
    assert f"<title>{manifest_['name']}</title>" in page
    for colour in (manifest_["theme_color"], manifest_["background_color"]):
        assert f'content="{colour}"' in page
    assert KIT.supabase_key not in str(manifest_)
    assert KIT.supabase_url not in str(manifest_)


async def test_a_kits_manifest_is_its_own_name_colours_and_icons(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    kit = KIT.kit
    assert kit is not None
    async with serving(KIT) as client:
        app = (await client.get("/app.webmanifest")).json()
        admin = (await client.get("/admin.webmanifest")).json()
    assert (app["name"], admin["name"]) == ("Your product", "Your product admin")
    assert (app["short_name"], admin["short_name"]) == ("Your product", "Admin")
    assert app["theme_color"] == kit.theme[0]
    assert {i["src"] for i in app["icons"]} == {
        f"/portalr/{kit.base}assets/icon-{name}.png" for name in ("192", "512", "maskable")
    }
    assert "portalr" not in {app["name"], admin["name"]}


async def test_a_kit_with_a_tagline_gives_a_description(
    serving: Callable[[Site], httpx.AsyncClient], tmp_path: Path
) -> None:
    copied = tmp_path / "kit"
    shutil.copytree(BRAND / "template", copied)
    data = json.loads((copied / "brand.json").read_text())
    data["copy"]["tagline"] = "Say it & ship it"
    (copied / "brand.json").write_text(json.dumps(data))
    async with serving(Site(supabase_url=URL, supabase_key=KEY, brand=copied)) as client:
        body = (await client.get("/app.webmanifest")).json()
    assert body["description"] == "Say it & ship it"


async def test_a_kit_with_no_icons_gives_a_manifest_with_none_and_never_portalrs(
    serving: Callable[[Site], httpx.AsyncClient], bare: Site
) -> None:
    async with serving(bare) as client:
        body = (await client.get("/app.webmanifest")).json()
        page = (await client.get("/app/")).text
        own = await client.get("/icons/app-192.png")
    assert body["name"] == "Calm"
    assert body["icons"] == []
    assert "apple-touch-icon" not in page
    assert own.status_code == 404, "portalr's icons aren't served under another product's name"


async def test_the_head_points_to_the_manifest_the_colours_and_the_home_screen_icon(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    for site, name in ((OWN, "portalr"), (KIT, "Your product")):
        async with serving(site) as client:
            page = (await client.get("/app/")).text
        head = head_of(page)
        assert f"<title>{name}</title>" in head
        assert '<link rel="manifest" href="/portalr/app.webmanifest" />' in head
        for scheme in ("light", "dark"):
            assert re.search(
                rf'<meta name="theme-color" media="\(prefers-color-scheme: {scheme}\)"'
                r' content="#[0-9a-f]{6}" />',
                head,
            )
        assert '<meta name="apple-mobile-web-app-capable" content="yes" />' in head
        assert '<meta name="mobile-web-app-capable" content="yes" />' in head
        assert f'<meta name="apple-mobile-web-app-title" content="{html.escape(name)}" />' in head
        assert re.search(
            r'<link rel="apple-touch-icon" sizes="180x180" href="/portalr/[^"]+apple[^"]*\.png" />',
            head,
        )
        assert '<link rel="icon" href="/portalr/' in head


async def test_the_admin_page_points_to_the_admin_manifest(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    async with serving(OWN) as client:
        head = head_of((await client.get("/admin/")).text)
    assert 'href="/portalr/admin.webmanifest"' in head
    assert "<title>portalr admin</title>" in head
    assert "admin-180" not in head
    assert "/portalr/icons/admin-apple.png" in head


async def test_the_policy_allows_the_manifest_and_its_icons_and_nothing_wider(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    async with serving(KIT) as client:
        policy = (await client.get("/app/")).headers["content-security-policy"].split("; ")
        served = (await client.get("/app.webmanifest")).headers["content-security-policy"]
    assert "manifest-src 'self'" in policy
    assert "img-src 'self' data:" in policy, "the icons are fetched from the portal's own origin"
    assert served.split("; ") == policy
    assert not [d for d in policy if d.startswith("manifest-src") and "*" in d]


async def test_a_ui_built_after_the_application_started_is_served_as_built(
    grants: Grants, stack: Stack, invite: Invite, ui: Path
) -> None:
    app = app_for(grants, stack.readers(), invite, ui)  # admin isn't built yet
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://app/portalr"
    ) as client:
        assert (await client.get("/admin/")).status_code == 404
        (ui / "admin").mkdir()
        (ui / "admin" / "index.html").write_text(INDEX)
        later = await client.get("/admin/")
    assert later.status_code == 200
    assert later.text == INDEX


async def test_an_icon_of_portalrs_own_is_found_by_its_name_alone(
    serving: Callable[[Site], httpx.AsyncClient],
) -> None:
    async with serving(OWN) as client:
        for name in ("app-192.png", "admin-maskable.png", "app-apple.png"):
            response = await client.get(f"/icons/{name}")
            assert response.status_code == 200, name
            assert (await client.head(f"/icons/{name}")).status_code == 200
        for name in ("secret.txt", "app-193.png", "..%2Fapp-192.png", "app-192.PNG"):
            assert (await client.get(f"/icons/{name}")).status_code == 404, name


def test_a_name_is_cut_between_words_to_fit_under_an_icon() -> None:
    assert short("Calm") == "Calm"
    assert short("x" * SHORT) == "x" * SHORT
    assert short("Your product admin") == "Your product"
    assert short("Acme Analytics Cloud") == "Acme"
    assert short("Supercalifragilistic") == "Supercalifrag"[:SHORT]
    assert short("a" * SHORT + " b") == "a" * SHORT


def test_a_look_has_a_manifest_that_is_valid_with_no_icons(bare: Site) -> None:
    installed = look(bare.kit, "app")
    assert installed.icons == {}
    assert manifest(installed, "app")["icons"] == []
    assert set(SIZES) == {"192", "512", "maskable", "apple"}


def test_every_word_of_the_head_is_escaped() -> None:
    hostile = '"><script>alert(1)</script>'
    installed = look(KIT.kit, "app")
    text = head(replace(installed, short_name=hostile, favicon=hostile, stylesheet=hostile), "app")
    assert "<script>" not in text
    assert html.escape(hostile) in text


def test_an_index_that_has_no_head_is_left_as_it_was_built_for_a_portal_with_no_kit() -> None:
    assert branded("<title>x</title>", None, "app") == "<title>x</title>"
    with pytest.raises(UnbrandableIndex):
        branded("<title>x</title>", KIT.kit, "app")


def test_the_uis_module_still_names_where_the_portal_is_mounted() -> None:
    assert ui.MOUNT == install.MOUNT


async def test_a_kit_says_its_own_short_name_for_the_app_and_admin_keeps_its_cut(
    serving: Callable[[Site], httpx.AsyncClient], tmp_path: Path
) -> None:
    copied = tmp_path / "kit"
    shutil.copytree(BRAND / "template", copied)
    data = json.loads((copied / "brand.json").read_text())
    data["identity"]["short"] = "Acme"
    data["identity"]["admin"] = "Acme control room"
    (copied / "brand.json").write_text(json.dumps(data))
    async with serving(Site(supabase_url=URL, supabase_key=KEY, brand=copied)) as client:
        app = (await client.get("/app.webmanifest")).json()
        admin = (await client.get("/admin.webmanifest")).json()
        page = (await client.get("/app/")).text
    assert app["short_name"] == "Acme"
    assert admin["short_name"] == "Acme control"
    assert 'name="apple-mobile-web-app-title" content="Acme"' in page


def test_admins_short_name_is_never_the_apps() -> None:
    kit = KIT.kit
    assert kit is not None
    assert look(kit, "app").short_name != look(kit, "admin").short_name


def test_every_line_of_the_head_is_indented_alike() -> None:
    page = branded(
        INDEX.replace("<head>", "<head>\n  ").replace("</head>", "\n  </head>"), None, "app"
    )
    lines = page[page.index('<link rel="icon"') - 4 : page.index("</head>")].splitlines()[:-1]
    assert lines
    assert all(line.startswith("    <") and not line.startswith("     ") for line in lines), lines
