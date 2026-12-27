"""Check the images stackr runs against the security advisories published for what is in them.

Usage: scripts/image_advisories.py        (GH_TOKEN, if set, raises GitHub's rate limit)

osv-scanner reads lattice's lockfiles, which say nothing of the services stackr runs. This finds
every image pinned by digest under packages/stackr, and asks whether its version has a published
flaw. ``image-advisories.toml`` names where each image's flaws are published: the project's own
advisories on GitHub, or a package in the OSV database. An image it doesn't name fails the check,
so a new service can't go unwatched, and one that can't be checked says why there.

A scan of the images' packages wouldn't do. Of the flaws that this was written after, it missed
most, since a service isn't a package of its own image, and it listed dozens in each base system.

It fails on a high or critical flaw, and says when a person must read its range, unless
``image-advisories.toml`` ignores that flaw, or waits for an update of that version of the image,
each with a reason and a date it lapses. The rest it counts.
"""

import json
import os
import re
import sys
import time
import tomllib
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final

ROOT: Final = Path(__file__).resolve().parent.parent
CONFIG: Final = ROOT / "image-advisories.toml"
STACK: Final = ROOT / "packages" / "stackr"
PINNED: Final = re.compile(r"(?<![\w./-])([a-z0-9][a-z0-9./_-]*):([\w][\w.-]*)@sha256:[0-9a-f]{64}")
"""An image pinned by tag and digest, as compose files, Dockerfiles and OpenTofu write it."""
UNREAD: Final = frozenset({".git", ".venv", "node_modules", "tests"})
"""Directories whose images nobody runs a deployment on."""
GRAVE: Final = frozenset({"high", "critical"})

Fetch = Callable[[str, bytes | None], tuple[bytes, str | None]]
"""Gets a URL's body, posting the data given if any, and the next page's URL if there is one."""
Version = tuple[tuple[int, ...], bool]
"""A version's numbers, and whether it is a release: 9.2.0-rc2 comes before 9.2.0."""


@dataclass(frozen=True)
class Flaw:
    """A published flaw that a version has, or may have."""

    id: str
    aliases: tuple[str, ...]
    severity: str
    summary: str
    fixed: str
    certain: bool
    """False if its range couldn't be read, so a person must."""


@dataclass(frozen=True)
class Ignored:
    """A flaw the configuration ignores for one image, until a date."""

    id: str
    image: str
    until: date
    reason: str
    fixed: str = ""
    """The versions that have the fix, one for each line, if the advisory doesn't say: the flaw
    is ignored in those alone, and still fails an older one."""

    def covers(self, tag: str) -> bool:
        """Whether the entry speaks of this version of the image."""
        current = version(tag)
        return not self.fixed or (current is not None and fixed_in(current, self.fixed))


@dataclass(frozen=True)
class Updating:
    """A version of an image, ``name:tag``, whose update is being prepared, until a date."""

    image: str
    until: date
    reason: str


def version(text: str) -> Version | None:
    """The version a tag or a range's bound names, or None if it names none."""
    match = re.match(r"^[^\d]{0,3}(\d+(?:\.\d+)*)(.*)$", text.strip())
    if match is None:
        return None
    numbers = [int(part) for part in match[1].split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers), re.match(r"[-.]?(?:rc|alpha|beta|dev)", match[2].lower()) is None


def within(current: Version, text: str) -> bool | None:
    """Whether a version is in a range GitHub's advisories give, or None if it can't be read.

    Projects write them by hand. A comma joins two bounds of one interval (``>= 1.2, < 1.4``) or
    starts another (``<= 9.1.3, <= 8.1.11``): a bound that the interval so far already has on that
    side starts another. A version alone may mean only that one or every one up to it, so it is
    read only when it is the current one.
    """
    text = text.replace("\N{LESS-THAN OR EQUAL TO}", "<=").replace(
        "\N{GREATER-THAN OR EQUAL TO}", ">="
    )
    text = re.sub(r"(v?\d[\d.]*)\s*-\s*(v?\d+\.[\d.]*)", r">= \1, <= \2", text)
    intervals: list[dict[str, bool]] = [{}]
    for part in re.split(r"\s*(?:,|;|\|\||\band\b)\s*", text.strip(), flags=re.IGNORECASE):
        match = re.match(r"^(<=|=<|>=|=>|<|>|==?)?\s*(v?\d[\w.+-]*)$", part)
        bound = version(match[2]) if match and not re.search(r"\.x\b", match[2]) else None
        if match is None or bound is None or (match[1] is None and bound != current):
            return None
        sign = "".join(sorted(match[1] or "=", reverse=True))
        side = {"<": "upper", ">": "lower"}.get(sign.strip("=") or "=", "exact")
        if side in intervals[-1] or "exact" in intervals[-1] or (side != "upper" and intervals[-1]):
            intervals.append({})
        intervals[-1][side] = (
            ("=" in sign and current == bound)
            or ("<" in sign and current < bound)
            or (">" in sign and current > bound)
        )
    return any(all(interval.values()) for interval in intervals)


def fixed_in(current: Version, patched: str) -> bool:
    """Whether the versions an advisory names as having the fix say that a version has it.

    A project that keeps several lines names a fix in each: 9.1.4 has it though 9.2.0 does too.
    """
    if re.search(r">(?!=)", patched):
        return False
    versions = [found for part in re.split(r"[,;\s]+", patched) if (found := version(part))]
    line = [found for found in versions if _line(found) == _line(current)]
    return bool(versions) and current >= max(line or versions)


def _line(of: Version) -> tuple[int, ...]:
    return (*of[0], 0)[:2]


def on_github(repository: str, current: Version, fetch: Fetch) -> list[Flaw]:
    """The flaws a version has, by the advisories its project published on GitHub."""
    flaws: list[Flaw] = []
    url: str | None = (
        f"https://api.github.com/repos/{repository}/security-advisories?state=published&per_page=100"
    )
    while url is not None:
        body, url = fetch(url, None)
        for advisory in json.loads(body):
            parts: list[dict[str, Any]] = advisory["vulnerabilities"] or []
            patched: dict[str, list[str]] = {}
            for part in parts:
                patched.setdefault(_package(part), []).append(part["patched_versions"] or "")
            found = [
                not fixed_in(current, ", ".join(patched[_package(part)]))
                and within(current, part["vulnerable_version_range"] or "")
                for part in parts
            ] or [None]
            if not any(affected is not False for affected in found):
                continue
            flaws.append(
                Flaw(
                    id=advisory["ghsa_id"],
                    aliases=(advisory["cve_id"],) if advisory["cve_id"] else (),
                    severity=(advisory["severity"] or "unrated").lower(),
                    summary=advisory["summary"],
                    fixed=", ".join(sorted({p["patched_versions"] or "?" for p in parts})) or "?",
                    certain=True in found,
                )
            )
    return flaws


def _package(part: Mapping[str, Any]) -> str:
    package: Mapping[str, Any] | None = part.get("package")
    return str(package["name"] or "") if package else ""


def in_osv(package: str, tag: str, fetch: Fetch) -> list[Flaw]:
    """The flaws a version of an ``ecosystem/name`` package has, by the OSV database."""
    ecosystem, _, name = package.partition("/")
    numbers = re.match(r"^\D{0,3}(\d+(?:\.\d+)*)", tag)
    assert numbers, tag
    asked = numbers[1] if ecosystem != "Bitnami" else ".".join([*numbers[1].split("."), "0"][:3])
    query = {"package": {"ecosystem": ecosystem, "name": name}, "version": asked}
    body, _ = fetch("https://api.osv.dev/v1/query", json.dumps(query).encode())
    flaws: list[Flaw] = []
    for flaw in json.loads(body).get("vulns", []):
        events = [
            event
            for affected in flaw["affected"]
            for given in affected.get("ranges", [])
            for event in given["events"]
        ]
        flaws.append(
            Flaw(
                id=flaw["id"],
                aliases=tuple(flaw.get("aliases", [])),
                severity=str(
                    flaw.get("database_specific", {}).get("severity") or "unrated"
                ).lower(),
                summary=flaw.get("summary") or flaw.get("details", "").strip().split("\n")[0],
                fixed=", ".join(event["fixed"] for event in events if "fixed" in event) or "?",
                certain=True,
            )
        )
    return flaws


def names_a_line(tag: str, flaws: Iterable[Flaw]) -> bool:
    """Whether a tag names a line of versions, as ``3.12-slim`` does, and not one of them.

    It is read as the line's first version, which has every flaw fixed since. A fix in a longer
    version of the same line gives it away: 3.12.6 for 3.12, but not 17.12 for 17.11.
    """
    match = re.match(r"^\D{0,3}(\d+(?:\.\d+)*)", tag)
    assert match, tag
    numbers = tuple(int(part) for part in match[1].split("."))
    return any(
        len(found[0]) > len(numbers) and found[0][: len(numbers)] == numbers
        for flaw in flaws
        for part in re.split(r"[,;\s]+", flaw.fixed)
        if (found := version(part))
    )


def pinned(directory: Path) -> dict[tuple[str, str], list[str]]:
    """Every image pinned by digest under a directory, by name and tag, and the files it is in."""
    images: dict[tuple[str, str], list[str]] = {}
    for path in sorted(directory.rglob("*")):
        parts = path.relative_to(directory).parts
        secret = path.name == ".env" or path.name.startswith(".env.")
        if secret or UNREAD.intersection(parts) or path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for name, tag in {(match[1], match[2]) for match in PINNED.finditer(text)}:
            images.setdefault((name, tag), []).append(str(path.relative_to(directory)))
    return images


def raw_fetch(url: str, data: bytes | None) -> tuple[bytes, str | None]:
    """Get a URL's body, or post to it, and the next page's URL from its Link header."""
    headers = {"Content-Type": "application/json"} if data else {}
    if url.startswith("https://api.github.com/") and (token := os.environ.get("GH_TOKEN")):
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as answer:
        following = re.search(r'<([^>]+)>;\s*rel="next"', answer.headers.get("Link") or "")
        return answer.read(), following[1] if following else None


def retried(get: Fetch, attempts: int = 3, sleep: Callable[[float], None] = time.sleep) -> Fetch:
    """A fetch that tries again, a little later each time, when a server errs or isn't reached."""

    def retrying(url: str, data: bytes | None) -> tuple[bytes, str | None]:
        for attempt in range(attempts):
            try:
                return get(url, data)
            except OSError:
                if attempt + 1 == attempts:
                    raise
                sleep(2.0 * (attempt + 1))
        raise AssertionError("attempts is at least 1")

    return retrying


def flaws_of(sources: Sequence[str], tag: str, fetch: Fetch) -> list[Flaw]:
    """The flaws an image's tag has by each of its sources, a flaw that two of them have once."""
    current = version(tag)
    assert current, tag
    flaws: list[Flaw] = []
    known: set[str] = set()
    for source in sources:
        kind, _, where = source.partition(":")
        found = on_github(where, current, fetch) if kind == "github" else in_osv(where, tag, fetch)
        flaws.extend(flaw for flaw in found if known.isdisjoint((flaw.id, *flaw.aliases)))
        known.update(name for flaw in found for name in (flaw.id, *flaw.aliases))
    return flaws


def check(
    images: Mapping[tuple[str, str], Sequence[str]],
    config: Mapping[str, Any],
    fetch: Fetch,
    today: date,
) -> tuple[list[str], bool]:
    """The report's lines, and whether every image passes. A project's images are one line."""
    sources: dict[str, list[str]] = config.get("sources", {})
    unchecked: dict[str, str] = config.get("unchecked", {})
    entries = [Ignored(**entry) for entry in config.get("ignored", [])]
    waits = {entry["image"]: Updating(**entry) for entry in config.get("updating", [])}
    lines: list[str] = []
    passes = True
    groups: dict[tuple[tuple[str, ...], str], list[str]] = {}
    for (name, tag), files in sorted(images.items()):
        if name in sources and version(tag):
            groups.setdefault((tuple(sources[name]), tag), []).append(name)
        elif name not in unchecked:
            passes = False
            why = "its tag names no version" if name in sources else "nothing says where to look"
            lines.append(f"FAIL {name}:{tag} can't be checked: {why} ({', '.join(files)})")

    def read(group: tuple[tuple[str, ...], str]) -> list[Flaw] | OSError:
        try:
            return flaws_of(group[0], group[1], fetch)
        except OSError as error:
            return error

    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(read, groups))
    used: set[Ignored] = set()
    for ((_, tag), names), flaws in zip(groups.items(), answers, strict=True):
        shown = ", ".join(f"{name}:{tag}" for name in names)
        if isinstance(flaws, OSError):
            passes = False
            lines.append(f"FAIL {shown}: its advisories couldn't be read: {flaws}")
            continue
        if names_a_line(tag, flaws):
            passes = False
            lines.append(f"FAIL {shown}: its tag names a line of versions: name the one it is")
            continue
        grave: list[str] = []
        for flaw in sorted(flaws, key=lambda flaw: (flaw.severity != "critical", flaw.id)):
            matching = [
                entry
                for entry in entries
                if entry.image in names
                and entry.id in (flaw.id, *flaw.aliases)
                and entry.covers(tag)
            ]
            used.update(matching)
            if flaw.severity in GRAVE and not any(today <= entry.until for entry in matching):
                fix = f"fixed in {flaw.fixed}" if flaw.certain else "a person must read its range"
                lapsed = "".join(f"; ignored until {entry.until}" for entry in matching)
                grave.append(f"     {flaw.severity} {flaw.id}: {flaw.summary} ({fix}{lapsed})")
        others = sum(flaw.severity not in GRAVE for flaw in flaws)
        waiting = [
            wait
            for name in names
            if (wait := waits.get(f"{name}:{tag}")) is not None and today <= wait.until
        ]
        held = bool(grave) and len(waiting) == len(names)
        passes = passes and (held or not grave)
        verdict = "wait" if held else "FAIL" if grave else "ok  "
        lines.append(f"{verdict} {shown}: {len(grave)} high or critical, {others} less severe")
        if held:
            lines.append(f"     until {waiting[0].until}: {waiting[0].reason}")
        else:
            lines.extend(grave)
    pins = {name for name, _ in images}
    tags = {f"{name}:{tag}" for name, tag in images}
    lines.extend(_stale({*sources, *unchecked} - pins, waits.keys() - tags, set(entries) - used))
    return lines, passes


def _stale(names: Iterable[str], tags: Iterable[str], entries: Iterable[Ignored]) -> list[str]:
    """What the configuration names that nothing needs any more: said, but no reason to fail."""
    return [
        *(f"note {name}: no longer pinned, so take it off" for name in sorted(names)),
        *(f"note {tag}: updated, so take its wait off" for tag in sorted(tags)),
        *sorted(f"note {e.id} for {e.image}: not found any more, so take it off" for e in entries),
    ]


def main() -> int:
    """Check every image and print the report; return 1 if one fails."""
    config = tomllib.loads(CONFIG.read_text())
    lines, passes = check(pinned(STACK), config, retried(raw_fetch), datetime.now(UTC).date())
    sys.stdout.write("\n".join(lines) + "\n")
    return 0 if passes else 1


if __name__ == "__main__":
    sys.exit(main())
