"""Fail on a break in a package's public API that a change adds, unless the change marks it.

Usage: scripts/breaks.py BASE   (TITLE and BODY are the pull request's, when there is one)

Each package (`packages/<name>`, whose module is in `src/`, named as its build backend says) is
compared with its last release (its newest `<name>-v*` tag in BASE) by griffe, as `griffe check`
does: once as the working tree has it, and once as BASE has it. A break the working tree has
and BASE doesn't is the change's own, and it must be marked as release-please reads it: `!`
after the title's type or scope, or a `BREAKING CHANGE:` footer in the body. A package with no
release yet has no public API to keep, and is skipped.

griffe compares an attribute's value as text, so a union with a new member, or an edited
string, reads as a break. Those (`Attribute value was changed`) aren't counted.

The package's checked-in `schemas/*.json` are compared the same way, as scripts/schema_breaks.py
reads them: a file at the last release that the working tree changes in a way that breaks a
client, or removes, is a break; a file the release didn't have is new, and passes (lattice
ADR-0047).
"""

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import griffe
import schema_breaks

ROOT = Path(__file__).resolve().parent.parent
MARKED_TITLE = re.compile(r"^\w+(\([^)]*\))?!: ")
MARKED_BODY = re.compile(r"^BREAKING[ -]CHANGE: ", re.MULTILINE)
UNCOUNTED = {griffe.BreakageKind.ATTRIBUTE_CHANGED_VALUE}

type Key = tuple[griffe.BreakageKind, str, str, str]


def _last_release(name: str, base: str) -> str | None:
    """The package's newest release tag that BASE contains, if it has one."""
    tags = subprocess.run(
        ["git", "tag", "--merged", base, "--list", f"{name}-v*", "--sort=-version:refname"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return tags[0] if tags else None


def _breaks(
    old: griffe.Object | griffe.Alias, new: griffe.Object | griffe.Alias
) -> dict[Key, griffe.Breakage]:
    """The breaks griffe finds from old to new, keyed by what broke rather than by line."""
    return {
        (b.kind, b.obj.path, str(b.old_value), str(b.new_value)): b
        for b in griffe.find_breaking_changes(old, new)
        if b.kind not in UNCOUNTED
    }


def _module(package: Path) -> str | None:
    """The module a package ships, as its build backend names it, if it ships one from src/."""
    config = tomllib.loads((package / "pyproject.toml").read_text())
    backend = config.get("tool", {}).get("uv", {}).get("build-backend", {})
    module: str = backend.get("module-name", package.name)
    return module if (package / "src" / module).is_dir() else None


def _added(name: str, module: str, base: str) -> list[griffe.Breakage]:
    """The breaks against the package's last release that the working tree adds to BASE's."""
    release = _last_release(name, base)
    if release is None:
        sys.stdout.write(f"breaks: {name} has no release yet, so it has no public API to keep\n")
        return []
    # load_git finds the package in a checkout of the ref, so its search path is relative.
    source = Path("packages", name, "src")
    released = griffe.load_git(module, ref=release, repo=ROOT, search_paths=[source])
    before = _breaks(released, griffe.load_git(module, ref=base, repo=ROOT, search_paths=[source]))
    after = _breaks(released, griffe.load(module, search_paths=[ROOT / source]))
    added = [breakage for key, breakage in after.items() if key not in before]
    sys.stdout.write(f"breaks: {name} against {release}: {len(added)} new break(s)\n")
    return added


def _show(ref: str, path: str) -> object | None:
    """A file as a ref has it, parsed, or None if the ref doesn't have it."""
    shown = subprocess.run(
        ["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    return json.loads(shown.stdout) if shown.returncode == 0 else None


def _schema_breaks(name: str, release: str, ref: str | None) -> dict[tuple[str, str], str]:
    """What a ref's schemas break of the release's, keyed by break; the tree's if no ref."""
    prefix = f"packages/{name}/schemas/"
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", release, prefix],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    found: dict[tuple[str, str], str] = {}
    for path in (p for p in listed if p.endswith(".json")):
        old = _show(release, path)
        if not schema_breaks.is_contract(old):
            continue
        if ref is None:
            new = json.loads((ROOT / path).read_text()) if (ROOT / path).is_file() else None
        else:
            new = _show(ref, path)
        if new is None:
            found[(path, "file removed")] = f"{path}: the file was removed"
            continue
        for item in schema_breaks.diff(old, new):
            found[(path, str(item))] = f"{path}: {item}"
    return found


def _schemas_added(name: str, base: str) -> list[tuple[str, str]]:
    """The schema breaks against the package's last release that the working tree adds to BASE's."""
    release = _last_release(name, base)
    if release is None:
        return []
    before = _schema_breaks(name, release, base)
    after = _schema_breaks(name, release, None)
    added = [(key[0], text) for key, text in after.items() if key not in before]
    sys.stdout.write(f"breaks: {name}'s schemas against {release}: {len(added)} new break(s)\n")
    return added


def main() -> int:
    """Report the change's breaks, and fail if any is unmarked."""
    base = sys.argv[1]
    packages = sorted(path.parent for path in ROOT.glob("packages/*/pyproject.toml"))
    shipped = {package.name: module for package in packages if (module := _module(package))}
    added = [
        breakage for name, module in shipped.items() for breakage in _added(name, module, base)
    ]
    for breakage in added:
        sys.stdout.write(breakage.explain(style=griffe.ExplanationStyle.GITHUB) + "\n")
    schemas = [item for package in packages for item in _schemas_added(package.name, base)]
    for file, text in schemas:
        sys.stdout.write(f"::error file={file}::schema break, {text}\n")
    if not added and not schemas:
        return 0
    if MARKED_TITLE.match(os.environ.get("TITLE", "")) or MARKED_BODY.search(
        os.environ.get("BODY", "")
    ):
        sys.stdout.write("breaks: the change is marked as breaking\n")
        return 0
    sys.stdout.write(
        "breaks: mark the break with `!` in the title, as in `feat(core)!: ...`, "
        "or a `BREAKING CHANGE:` footer in the description\n"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
