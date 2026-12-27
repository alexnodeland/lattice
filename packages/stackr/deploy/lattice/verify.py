"""Check an environment against the versions uv.lock pins: the build's last word on what it holds.

Usage: python verify.py CONSTRAINTS [WHEELS]

CONSTRAINTS is `uv export`'s `name==version ; marker` lines for every package of lattice's workspace
and every extra; the pins whose marker this interpreter fails are another fork's. Run by the
interpreter of the environment to check. It exits 1, naming each distribution installed that the
lock doesn't pin, or pins at another version, so that no version is one the build chose.

lattice's own libraries and the application are the only ones the lock has no pin for, and each
must be installed from a wheel in WHEELS (default /wheels), which the build made from this
checkout: one that came from an index, or is an editable install of a directory, fails, and so
does one of them missing.
"""

import json
import re
import sys
from collections.abc import Iterable
from importlib.metadata import distributions
from pathlib import Path
from typing import NamedTuple

from packaging.markers import Marker

CHECKOUT = frozenset(
    {
        "artifactr-ai",
        "reflexr",
        "evalr",
        "grantr",
        "relayr-ai",
        "portalr",
        "lattice-core-ai",
        "lattice",
    }
)
"""What is installed from lattice's own sources: lattice's libraries, and the application."""

PIN = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[^\s;]+)\s*(?:;\s*(?P<marker>.+))?$"
)


class Installed(NamedTuple):
    """A distribution of the environment."""

    name: str
    version: str
    source: str
    """Where it was installed from, as its `direct_url.json` says: empty for an index's."""
    editable: bool


def normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(constraints: str, applies: bool | None = None) -> dict[str, str]:
    """The versions the constraints pin for this interpreter: the pins whose marker holds."""
    pinned: dict[str, str] = {}
    for line in constraints.splitlines():
        if match := PIN.match(line):
            if match["marker"] and not (
                Marker(match["marker"]).evaluate() if applies is None else applies
            ):
                continue
            pinned[normal(match["name"])] = match["version"]
    return pinned


def problems(installed: Iterable[Installed], pinned: dict[str, str], wheels: str) -> list[str]:
    """What is wrong with the distributions, one line each."""
    found: list[str] = []
    seen: set[str] = set()
    for dist in installed:
        name = normal(dist.name)
        seen.add(name)
        if name in CHECKOUT:
            if dist.editable or not dist.source.startswith(f"file://{wheels}/"):
                found.append(f"{name} isn't a wheel of {wheels}, the checkout's: {dist.source!r}")
        elif name not in pinned:
            found.append(f"{name} {dist.version} is installed, and uv.lock has no pin")
        elif pinned[name] != dist.version:
            found.append(f"{name} is {dist.version}; uv.lock pins {pinned[name]}")
    found += [f"{name} isn't installed" for name in sorted(CHECKOUT - seen)]
    return sorted(found)


def environment() -> list[Installed]:
    """The distributions of this interpreter's environment."""
    found: list[Installed] = []
    for dist in distributions():
        direct = json.loads(dist.read_text("direct_url.json") or "{}")
        editable = bool(direct.get("dir_info", {}).get("editable"))
        found.append(
            Installed(dist.metadata["Name"], dist.version, direct.get("url", ""), editable)
        )
    return found


def main() -> int:
    pinned = pins(Path(sys.argv[1]).read_text())
    wheels = sys.argv[2] if len(sys.argv) > 2 else "/wheels"
    found = problems(environment(), pinned, wheels)
    for problem in found:
        print(f"verify: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
