"""The nightly check of the images stackr runs (scripts/image_advisories.py), on fake advisories."""

import json
import re
import tomllib
import urllib.request
from datetime import date
from email.message import Message
from pathlib import Path
from typing import Any

import image_advisories as images
import pytest

TODAY = date(2027, 1, 1)
DIGEST = "@sha256:" + "a" * 64
AT_MOST, AT_LEAST = "\N{LESS-THAN OR EQUAL TO}", "\N{GREATER-THAN OR EQUAL TO}"


def current(tag: str) -> images.Version:
    found = images.version(tag)
    assert found
    return found


def advisory(
    number: int, *ranges: tuple[str | None, str | None], severity: str = "high"
) -> dict[str, Any]:
    return {
        "ghsa_id": f"GHSA-{number}",
        "cve_id": f"CVE-{number}",
        "severity": severity,
        "summary": f"flaw {number}",
        "vulnerabilities": [
            {
                "package": {"name": "it"},
                "vulnerable_version_range": vulnerable,
                "patched_versions": patched,
            }
            for vulnerable, patched in ranges
        ],
    }


def published(*advisories: dict[str, Any], osv: list[dict[str, Any]] | None = None) -> images.Fetch:
    """GitHub, with these advisories, and OSV, with these flaws."""

    def get(url: str, data: bytes | None) -> tuple[bytes, str | None]:
        if data is not None:
            return json.dumps({"vulns": osv} if osv else {}).encode(), None
        return json.dumps(advisories).encode(), None

    return get


def report(
    fetch: images.Fetch, tag: str = "1.2.0", today: date = TODAY, **config: Any
) -> tuple[list[str], bool]:
    sources = {"sources": {"app": ["github:owner/app"]}}
    return images.check({("app", tag): ["compose.yaml"]}, sources | config, fetch, today)


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("v1.108.33", ((1, 108, 33), True)),
        ("26.12.5.12-ubuntu", ((26, 12, 5, 12), True)),
        ("9.2.0-rc2", ((9, 2), False)),
        ("1.104.0rc2", ((1, 104), False)),
        ("1.2.0", ((1, 2), True)),
        ("latest", None),
    ],
)
def test_a_tag_names_a_version(tag: str, expected: images.Version | None) -> None:
    assert images.version(tag) == expected


@pytest.mark.parametrize(
    ("tag", "vulnerable", "expected"),
    [
        ("1.2.0", "< 1.2.0", False),
        ("1.2.0", "<= 1.2", True),
        ("1.2.0", "=< v1.2.0", True),
        ("1.3.0", ">= 1.2, < 1.4", True),
        ("1.4.0", ">= 1.2, < 1.4", False),
        ("1.4.0", "> 1.4.0", False),
        ("1.4.1", "=> 1.4.0", True),
        ("1.3.0", ">= 1.2.0 AND < 1.4.0", True),
        ("1.3.0", ">= 1.0, < 1.1, >= 1.2, < 1.4", True),
        ("1.1.5", ">= 1.0, < 1.1 || >= 1.2, < 1.4", False),
        # Each line's last version, as Valkey writes them.
        ("9.1.2", "<= 9.2.0-rc2, <= 9.1.3, <= 8.1.11", True),
        ("9.2.0", "<= 9.2.0-rc2, <= 9.1.3", False),
        ("3.1.4", f"{AT_MOST} v3.1.4", True),
        ("2.0.0", f"{AT_LEAST} 2.3.1", False),
        ("2.100.0", "v2.67.1-v2.163.0", True),
        ("2.164.0", "v2.67.1 - v2.163.0", False),
        ("1.2.0", "= 1.2.0", True),
        ("1.2.1", "== 1.2.0, 1.2.1", True),
        ("1.2.0", "= 1.1.0, >= 1.3", False),
        # A person must read these.
        ("1.2.0", "1.1.0", None),
        ("1.2.0", "", None),
        ("1.2.0", "<= 3.0.x", None),
        ("2.37.13", "V1 < 1.46.3; V2 < 2.39.2", None),
        ("3.5.1", f"current ({AT_LEAST} 2.3.1, latest)", None),
    ],
)
def test_a_range_is_read_as_projects_write_it(
    tag: str, vulnerable: str, expected: bool | None
) -> None:
    assert images.within(current(tag), vulnerable) is expected


@pytest.mark.parametrize(
    ("tag", "patched", "expected"),
    [
        ("9.1.5", "9.2.0, 9.1.4, 9.0.8", True),
        ("9.1.3", "9.2.0, 9.1.4, 9.0.8", False),
        ("9.3.0", "9.2.0, 9.1.4", True),
        ("9.0.5", "9.0.0, 10.1", True),
        ("0.35.2", "v0.35.2+", True),
        ("0.33.0", ">= v0.33.1", False),
        ("3.1.4", "> v3.1.4", False),
        ("1.2.0", "none", False),
        ("1.2.0", "", False),
    ],
)
def test_a_fix_is_read_in_the_versions_own_line(tag: str, patched: str, expected: bool) -> None:
    assert images.fixed_in(current(tag), patched) is expected


def test_a_fix_in_another_entry_of_the_same_package_counts() -> None:
    lines = advisory(1, ("< 1.106.9", "1.106.9"), ("< 1.108.6", "1.108.6"), ("< 1.110", "1.110"))
    fetch = published(lines)
    assert images.on_github("o/r", current("1.108.33"), fetch) == []
    (flaw,) = images.on_github("o/r", current("1.108.5"), fetch)
    assert (flaw.fixed, flaw.certain) == ("1.106.9, 1.108.6, 1.110", True)


def test_an_advisory_that_names_no_version_is_for_a_person_to_read() -> None:
    bare = advisory(1) | {"cve_id": None, "severity": None, "vulnerabilities": None}
    nameless = advisory(2, (None, None))
    nameless["vulnerabilities"][0]["package"] = None
    first, second = images.on_github("o/r", current("1.0"), published(bare, nameless))
    assert first == images.Flaw("GHSA-1", (), "unrated", "flaw 1", "?", certain=False)
    assert (second.id, second.certain, second.fixed) == ("GHSA-2", False, "?")


def test_every_page_of_advisories_is_read() -> None:
    def get(url: str, data: bytes | None) -> tuple[bytes, str | None]:
        first = "page=2" not in url
        body = [advisory(1 if first else 2, ("< 2", "2"))]
        return json.dumps(body).encode(), url + "&page=2" if first else None

    found = images.on_github("o/r", current("1.0"), get)
    assert [flaw.id for flaw in found] == ["GHSA-1", "GHSA-2"]


@pytest.mark.parametrize(
    ("package", "tag", "asked"),
    [
        ("Bitnami/postgresql", "17.11-alpine", "17.11.0"),
        ("Bitnami/rabbitmq", "4.1.4-alpine", "4.1.4"),
        ("npm/playwright", "v1.64.0-noble", "1.64.0"),
    ],
)
def test_osv_is_asked_for_the_version_as_its_ecosystem_writes_it(
    package: str, tag: str, asked: str
) -> None:
    queries: list[Any] = []

    def get(url: str, data: bytes | None) -> tuple[bytes, str | None]:
        assert url == "https://api.osv.dev/v1/query"
        queries.append(json.loads(data or b""))
        return b"{}", None

    ecosystem, name = package.split("/")
    assert images.in_osv(package, tag, get) == []
    assert queries == [{"package": {"ecosystem": ecosystem, "name": name}, "version": asked}]


def test_a_flaw_in_osv_says_where_it_is_fixed() -> None:
    fixed = {
        "id": "BIT-1",
        "aliases": ["CVE-1"],
        "summary": "bad",
        "database_specific": {"severity": "High"},
        "affected": [{"ranges": [{"events": [{"introduced": "0"}, {"fixed": "17.12.0"}]}]}],
    }
    bare = {"id": "GO-1", "details": "Long.\nMore.", "affected": [{}]}
    assert images.in_osv("Bitnami/postgresql", "17.11", published(osv=[fixed, bare])) == [
        images.Flaw("BIT-1", ("CVE-1",), "high", "bad", "17.12.0", certain=True),
        images.Flaw("GO-1", (), "unrated", "Long.", "?", certain=True),
    ]


def test_a_flaw_that_two_sources_have_counts_once() -> None:
    twin = {"id": "BIT-1", "aliases": ["CVE-1"], "affected": []}
    other = {"id": "BIT-2", "affected": []}
    fetch = published(advisory(1, ("< 2", "2")), osv=[twin, other])
    found = images.flaws_of(["github:o/r", "osv:Bitnami/r"], "1.0", fetch)
    assert [flaw.id for flaw in found] == ["GHSA-1", "BIT-2"]


def test_a_high_flaw_fails_and_a_lesser_one_is_counted() -> None:
    lines, passes = report(
        published(
            advisory(1, ("< 2", "2")),
            advisory(2, ("< 2", "2"), severity="critical"),
            advisory(3, ("< 2", "2"), severity="medium"),
            advisory(4, ("odd", None)),
            advisory(5, ("< 1.2", "1.2")),
        )
    )
    assert not passes
    assert lines == [
        "FAIL app:1.2.0: 3 high or critical, 1 less severe",
        "     critical GHSA-2: flaw 2 (fixed in 2)",
        "     high GHSA-1: flaw 1 (fixed in 2)",
        "     high GHSA-4: flaw 4 (a person must read its range)",
    ]


@pytest.mark.parametrize(
    ("tag", "fixed", "expected"),
    [
        ("3.12-slim", "3.10.15, 3.11.10, 3.12.6", True),
        ("3", "3.12.6", True),
        ("3.12.16-slim-trixie", "3.12.6, 3.12.17", False),
        ("3.15.0-slim", "3.15.1", False),
        ("17.11-alpine", "17.12.0", False),
        ("3.1-slim", "3.12.6", False),
        ("3.12-slim", "?", False),
    ],
)
def test_a_tag_names_a_line_where_a_fix_is_a_longer_version_of_it(
    tag: str, fixed: str, expected: bool
) -> None:
    flaw = images.Flaw("BIT-1", (), "high", "bad", fixed, certain=True)
    assert images.names_a_line(tag, [flaw]) is expected
    assert not images.names_a_line(tag, [])


def test_a_tag_that_names_a_line_fails_by_itself_and_not_by_the_lines_old_flaws() -> None:
    lines, passes = report(published(advisory(1, ("< 1.2.0.4", "1.2.0.4"))))
    assert not passes
    assert lines == ["FAIL app:1.2.0: its tag names a line of versions: name the one it is"]


def test_an_image_without_a_grave_flaw_passes() -> None:
    lines, passes = report(published(advisory(1, ("< 2", "2"), severity="low")))
    assert (lines, passes) == (["ok   app:1.2.0: 0 high or critical, 1 less severe"], True)


@pytest.mark.parametrize("name", ["GHSA-1", "CVE-1"])
def test_an_ignored_flaw_lapses_after_its_date(name: str) -> None:
    entry = {"id": name, "image": "app", "until": TODAY, "reason": "not here"}
    fetch = published(advisory(1, ("< 2", "2")))
    lines, passes = report(fetch, ignored=[entry])
    assert (lines, passes) == (["ok   app:1.2.0: 0 high or critical, 0 less severe"], True)
    lines, passes = report(fetch, today=date(2027, 1, 2), ignored=[entry])
    assert not passes
    assert lines[1].endswith("(fixed in 2; ignored until 2027-01-01)")


def test_an_ignored_flaw_is_ignored_for_its_image_alone() -> None:
    entry = {"id": "GHSA-1", "image": "other", "until": TODAY, "reason": "not here"}
    lines, passes = report(published(advisory(1, ("< 2", "2"))), ignored=[entry])
    assert not passes
    assert lines[-1] == "note GHSA-1 for other: not found any more, so take it off"


def test_a_flaw_ignored_where_it_is_fixed_still_fails_an_older_version() -> None:
    entry = {"id": "GHSA-1", "image": "app", "until": TODAY, "reason": "", "fixed": "1.2.5, 2.1.3"}
    fetch = published(advisory(1, ("> 1", "")))
    assert [
        tag
        for tag in ("1.2.4", "1.2.5", "2.1.2", "2.1.3")
        if report(fetch, tag=tag, ignored=[entry])[1]
    ] == ["1.2.5", "2.1.3"]


def test_an_image_waits_for_its_update_until_a_date() -> None:
    entry = {"image": "app:1.2.0", "until": TODAY, "reason": "2 is #1."}
    fetch = published(advisory(1, ("< 2", "2")))
    lines, passes = report(fetch, updating=[entry])
    assert passes
    assert lines == [
        "wait app:1.2.0: 1 high or critical, 0 less severe",
        "     until 2027-01-01: 2 is #1.",
    ]
    assert not report(fetch, today=date(2027, 1, 2), updating=[entry])[1]


def test_a_wait_covers_only_the_version_it_names() -> None:
    entry = {"image": "app:1.2.0", "until": TODAY, "reason": "2 is #1."}
    lines, passes = report(published(advisory(1, ("< 2", "2"))), tag="1.3.0", updating=[entry])
    assert not passes
    assert lines[-1] == "note app:1.2.0: updated, so take its wait off"


def test_a_projects_images_are_one_line_and_wait_together() -> None:
    pins = {("app", "1.2.0"): ["a"], ("web", "1.2.0"): ["a"]}
    waits = [{"image": "app:1.2.0", "until": TODAY, "reason": "2 is #1."}]
    config = {"sources": {"app": ["github:o/r"], "web": ["github:o/r"]}, "updating": waits}
    fetch = published(advisory(1, ("< 2", "2")))
    lines, passes = images.check(pins, config, fetch, TODAY)
    assert lines[0] == "FAIL app:1.2.0, web:1.2.0: 1 high or critical, 0 less severe"
    assert not passes
    waits.append({"image": "web:1.2.0", "until": TODAY, "reason": "2 is #1."})
    assert images.check(pins, config, fetch, TODAY)[1]


def test_an_image_nothing_says_where_to_look_for_fails() -> None:
    pins = {("new", "1.0"): ["compose.yaml"], ("app", "latest"): ["a", "b"], ("tool", "x"): ["c"]}
    config = {"sources": {"app": ["github:o/r"], "gone": []}, "unchecked": {"tool": "a test's"}}
    lines, passes = images.check(pins, config, published(), TODAY)
    assert not passes
    assert lines == [
        "FAIL app:latest can't be checked: its tag names no version (a, b)",
        "FAIL new:1.0 can't be checked: nothing says where to look (compose.yaml)",
        "note gone: no longer pinned, so take it off",
    ]


def test_an_image_whose_advisories_cant_be_read_fails() -> None:
    def get(url: str, data: bytes | None) -> tuple[bytes, str | None]:
        raise OSError("no route")

    lines, passes = report(get)
    assert not passes
    assert lines == ["FAIL app:1.2.0: its advisories couldn't be read: no route"]


def test_images_are_found_wherever_they_are_pinned(tmp_path: Path) -> None:
    for name, text in {
        "compose.yaml": f"image: caddy:2.1-alpine{DIGEST}\nimage: 'ghcr.io/o/app:v1{DIGEST}'",
        "deploy/Dockerfile": f"FROM caddy:2.1-alpine{DIGEST} AS base\nFROM scratch:1",
        "deploy/main.tf": f'image = "caddy:2.2{DIGEST}"',
        "tests/fixture.yaml": f"image: fixture:1{DIGEST}",
        ".env": f"IMAGE=secret:1{DIGEST}",
        ".env.local": f"IMAGE=secret:1{DIGEST}",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
    (tmp_path / "logo.png").write_bytes(b"\x89\xff")
    (tmp_path / "link").symlink_to(tmp_path / "compose.yaml")
    assert images.pinned(tmp_path) == {
        ("caddy", "2.1-alpine"): ["compose.yaml", "deploy/Dockerfile"],
        ("ghcr.io/o/app", "v1"): ["compose.yaml"],
        ("caddy", "2.2"): ["deploy/main.tf"],
    }


def test_a_fetch_is_tried_again_and_then_gives_up() -> None:
    waits: list[float] = []
    failures = [OSError("busy")]

    def get(url: str, data: bytes | None) -> tuple[bytes, str | None]:
        if failures:
            raise failures.pop(0)
        return b"ok", None

    assert images.retried(get, sleep=waits.append)("https://x", None) == (b"ok", None)
    assert waits == [2.0]
    failures.extend(OSError(f"busy {n}") for n in range(3))
    with pytest.raises(OSError, match="busy 2"):
        images.retried(get, sleep=waits.append)("https://x", None)
    assert waits == [2.0, 2.0, 4.0]
    with pytest.raises(AssertionError, match="at least 1"):
        images.retried(get, attempts=0)("https://x", None)


@pytest.mark.parametrize(
    ("url", "token", "sent"),
    [
        ("https://api.github.com/repos/o/r", "t", "Bearer t"),
        ("https://api.github.com/repos/o/r", None, None),
        ("https://api.osv.dev/v1/query", "t", None),
    ],
)
def test_the_token_goes_to_github_alone(
    monkeypatch: pytest.MonkeyPatch, url: str, token: str | None, sent: str | None
) -> None:
    links = Message()

    class Answer:
        headers = links

        def __enter__(self) -> "Answer":
            return self

        def __exit__(self, *_: object) -> None: ...

        def read(self) -> bytes:
            return b"[]"

    asked: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> Answer:
        asked.append(request)
        return Answer()

    monkeypatch.delenv("GH_TOKEN", raising=False)
    if token:
        monkeypatch.setenv("GH_TOKEN", token)
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert images.raw_fetch(url, None) == (b"[]", None)
    links["Link"] = '<https://x?page=1>; rel="prev", <https://x?page=3>; rel="next"'
    assert images.raw_fetch(url, b"{}") == (b"[]", "https://x?page=3")
    assert [request.get_header("Authorization") for request in asked] == [sent, sent]


def test_the_report_is_printed_and_decides_the_exit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(images, "raw_fetch", published())
    assert images.main() == 0
    assert "ok   caddy:" in capsys.readouterr().out
    monkeypatch.setattr(images, "raw_fetch", published(advisory(1, (">= 0", None))))
    assert images.main() == 1
    assert "GHSA-1" in capsys.readouterr().out


def test_every_digest_under_stackr_is_read_with_its_image() -> None:
    """A pin written in two halves would go unwatched: neither Nightly nor Renovate reads it."""
    unread: list[str] = []
    for path in sorted(images.STACK.rglob("*")):
        parts = path.relative_to(images.STACK).parts
        secret = path.name == ".env" or path.name.startswith(".env.")
        if secret or images.UNREAD.intersection(parts) or path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        read = {match.end() for match in images.PINNED.finditer(text)}
        digests = re.finditer(r"@sha256:[0-9a-f]{64}", text)
        unread += [f"{path}: {match[0]}" for match in digests if match.end() not in read]
    assert not unread, unread


def test_every_image_stackr_pins_has_a_source_or_a_reason() -> None:
    """A new image fails here, on its own pull request, not that night."""
    config = tomllib.loads(images.CONFIG.read_text())
    pins = images.pinned(images.STACK)
    assert {name for name, _ in pins} == {*config["sources"], *config["unchecked"]}
    assert {name for name, tag in pins if not images.version(tag)} <= set(config["unchecked"])
    assert all(config["unchecked"].values())
