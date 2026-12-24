"""`setup`'s work: write the published Compose file's folder, and add, remove, list and check parts.

A folder holds `compose.yaml`, `config/`, and `.env`. Nothing here talks to Docker: it changes
those files, and says the commands the person runs. The file and `config/` come from
`_published.py`, and `.env` from `_setup_env.py`, which `setup-env` runs too.
"""

from __future__ import annotations

import difflib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from _env import ROOT, read_env
from _published import APPS, PARTS, Part, Published, generate, required, write
from _setup_env import Resolved, resolve, write_private

ENV_BLOCK = """
# --- set by `setup`: the parts that are on, and what follows from them ---------
# `setup add` and `setup remove` write these (STACKR_DATABASE is above). Don't edit them.
COMPOSE_PROFILES=
STACKR_TRACES_EXPORTERS=
STACKR_GATEWAY_TELEMETRY=
"""
"""Where the three settings that follow from the parts go in `.env`."""

EXPORTERS = ("otlp_grpc/tempo", "otlp_http/langfuse")
"""The Collector's trace exporters: Tempo always, and Langfuse when it runs. stackr's Makefile
(`TRACES_EXPORTERS`) chooses the same way, since Compose can't."""


GATEWAY_RESTART = (
    "the model gateway (litellm) restarts at the next `up`: monitoring decides whether it sends "
    "its traces to the Collector"
)


class SetupError(Exception):
    """Something `setup` refuses, in words for the person."""


@dataclass
class Report:
    """What a command did, for the person: lines to say, and the commands they run next."""

    said: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def known() -> dict[str, Part]:
    return {part.name: part for part in PARTS}


def parts_named(names: list[str]) -> list[Part]:
    """The parts that a part's or an app's names mean, or the nearest name and all of them."""
    parts = known()
    found: list[Part] = []
    for name in names:
        key = name.lower()
        if key in APPS:
            key = APPS[key]
        if key not in parts:
            choices = [*parts, *APPS]
            near = difflib.get_close_matches(name.lower(), choices, n=1)
            hint = f" Did you mean {near[0]}?" if near else ""
            listing = ", ".join(parts)
            raise SetupError(f"{name!r} is not a part.{hint} The parts are: {listing}.")
        if parts[key] not in found:
            found.append(parts[key])
    return found


def available(parts: list[Part], asked: list[str]) -> None:
    """Refuse a part that can't be added yet, naming it as it was asked for."""
    for name, part in zip(asked, parts, strict=False):
        if part.blocked:
            alias = f", the part {name} is in," if name.lower() != part.name else ""
            raise SetupError(f"{part.name}{alias} can't be added yet: {part.blocked}.")


def profiles_on(env: dict[str, str]) -> list[str]:
    """The parts COMPOSE_PROFILES names, in the order the parts are listed."""
    named = {name.strip() for name in env.get("COMPOSE_PROFILES", "").split(",") if name.strip()}
    return [part.name for part in PARTS if part.name in named] + sorted(
        named - {part.name for part in PARTS}
    )


def follows_from(profiles: list[str]) -> dict[str, str]:
    """The settings that follow from which parts are on, as `make up` sets them."""
    exporters = EXPORTERS if "model-traces" in profiles else EXPORTERS[:1]
    return {
        # The file runs on plain PostgreSQL, never local Supabase: what reads .env
        # (scripts/wire-app) takes the adapter from here.
        "STACKR_DATABASE": "postgres",
        "COMPOSE_PROFILES": ",".join(profiles),
        "STACKR_TRACES_EXPORTERS": f"[{', '.join(exporters)}]",
        "STACKR_GATEWAY_TELEMETRY": "true" if "monitoring" in profiles else "false",
    }


def make_env(folder: Path, stackr: Path, profiles: list[str]) -> Resolved:
    """`.env`'s next text: `.env.example`'s, with every secret made once and kept after, and the
    settings that follow from the parts."""
    existing = read_env(folder / ".env") | follows_from(profiles)
    return resolve((stackr / ".env.example").read_text() + ENV_BLOCK, existing)


def write_all(folder: Path, stackr: Path = ROOT) -> Report:
    """Write `compose.yaml` and `config/` again, and make `.env`, keeping what it has."""
    report = Report()
    profiles = profiles_on(read_env(folder / ".env"))
    write(generate(stackr), folder)
    result = make_env(folder, stackr, profiles)
    created = not (folder / ".env").exists()
    write_private(folder / ".env", result.text)
    report.said.append(f"wrote {folder / 'compose.yaml'} and {folder / 'config'}")
    report.said.append(f"{'made' if created else 'kept'} {folder / '.env'}, mode 0600")
    if result.generated:
        report.said.append(f"made {len(result.generated)} secrets")
    report.said.append(f"parts on: {', '.join(profiles) or 'none'}")
    report.said.append("next: docker compose up --detach --wait")
    return report


def _folder_ready(folder: Path) -> dict[str, str]:
    if not (folder / ".env").is_file() or not (folder / "compose.yaml").is_file():
        raise SetupError(f"{folder} has no compose.yaml and .env: run setup there first")
    return read_env(folder / ".env")


def add(folder: Path, names: list[str], stackr: Path = ROOT) -> Report:
    """Turn parts on: write them in COMPOSE_PROFILES, and make any secret `.env` lacks."""
    env = _folder_ready(folder)
    wanted = parts_named(names)
    available(wanted, names)
    on = profiles_on(env)
    new = [part.name for part in wanted if part.name not in on]
    report = Report()
    if new:
        profiles = [part.name for part in PARTS if part.name in {*on, *new}]
        write_private(folder / ".env", make_env(folder, stackr, profiles).text)
        report.said.append(f"added {', '.join(new)}")
        if "monitoring" in new:
            report.said.append(GATEWAY_RESTART)
        report.said.append("next: docker compose up --detach --wait")
    already = [part.name for part in wanted if part.name in on]
    if already:
        report.said.append(f"already on: {', '.join(already)}")
    return report


def stops(compose: dict[str, object], before: list[str], after: list[str]) -> list[str]:
    """The services that no part still on keeps running, of those the parts before had."""
    services = compose["services"]
    assert isinstance(services, dict)
    stopped: list[str] = []
    for name, service in services.items():
        profiles = set(service.get("profiles", []))
        if profiles & set(before) and not profiles & set(after):
            stopped.append(name)
    return stopped


def remove(folder: Path, names: list[str], stackr: Path = ROOT) -> Report:
    """Turn parts off, keeping their data, and say the command that stops their containers."""
    env = _folder_ready(folder)
    wanted = parts_named(names)
    on = profiles_on(env)
    going = [part.name for part in wanted if part.name in on]
    report = Report()
    if not going:
        report.said.append(f"not on: {', '.join(part.name for part in wanted)}")
        return report
    after = [name for name in on if name not in going]
    write_private(folder / ".env", make_env(folder, stackr, after).text)
    report.said.append(f"removed {', '.join(going)}; its data stays in its volumes")
    if "monitoring" in going:
        report.said.append(GATEWAY_RESTART)
    stopping = stops(generate(stackr).compose, on, after)
    if stopping:
        report.said.append("to stop its containers: docker compose stop " + " ".join(stopping))
    shared = [
        name
        for name, service in generate(stackr).compose["services"].items()
        if set(service.get("profiles", [])) & set(going)
        and set(service.get("profiles", [])) & set(after)
    ]
    if shared:
        report.said.append(f"still running, for the parts that are left: {', '.join(shared)}")
    return report


def listing(folder: Path) -> Report:
    """Every part, whether it is on here, and what it is."""
    report = Report()
    on = profiles_on(read_env(folder / ".env"))
    report.said.append("always on: PostgreSQL, GoTrue, Valkey, LiteLLM")
    width = max(len(part.name) for part in PARTS)
    for part in PARTS:
        state = "on " if part.name in on else "off"
        note = f"   ({part.blocked})" if part.blocked else ""
        apps = ", ".join(name for name, owner in APPS.items() if owner == part.name)
        report.said.append(
            f"  {state} {part.name:<{width}}  {part.summary}"
            f"{' [' + apps + ']' if apps else ''}{note}"
        )
    return report


def _readable(path: Path) -> bool:
    mode = path.stat().st_mode
    needed = stat.S_IROTH | (stat.S_IXOTH if path.is_dir() else 0)
    return mode & needed == needed


def check(folder: Path, stackr: Path = ROOT) -> Report:
    """Check the folder's files, without Docker: they are the ones `setup` writes, the secrets
    every part needs are made, and what the containers read can be read."""
    report = Report()
    published: Published = generate(stackr)
    env_path = folder / ".env"
    if not env_path.is_file():
        report.problems.append(".env is missing: run setup")
        return report
    info = env_path.stat()
    if info.st_mode & 0o077:
        report.problems.append(
            f".env is {stat.filemode(info.st_mode)}: it holds secrets, chmod 600"
        )
    elif info.st_uid != os.getuid():
        report.problems.append(".env belongs to another user")
    else:
        report.said.append(".env is yours alone (0600)")
    env = read_env(env_path)
    unknown = [name for name in profiles_on(env) if name not in known()]
    if unknown:
        report.problems.append(f"COMPOSE_PROFILES names {', '.join(unknown)}, which are not parts")
    blocked = [name for name in profiles_on(env) if name in known() and known()[name].blocked]
    if blocked:
        report.problems.append(f"{', '.join(blocked)} can't be on yet")
    missing = [name for name in required(published.compose) if not env.get(name)]
    if missing:
        report.problems.append(f".env has no value for {', '.join(missing)}: run setup")
    else:
        report.said.append("every secret is made")
    compose = folder / "compose.yaml"
    if not compose.is_file():
        report.problems.append("compose.yaml is missing: run setup")
    elif compose.read_text() != published.render():
        report.problems.append(
            "compose.yaml is not what setup writes: run setup (changes: compose.override.yaml)"
        )
    else:
        report.said.append("compose.yaml is what setup writes")
    unreadable = [
        str(path.relative_to(folder))
        for path in _config_paths(folder, published)
        if not path.exists() or not _readable(path)
    ]
    if unreadable:
        report.problems.append(
            f"files the containers read are missing or private: {', '.join(unreadable)}"
        )
    else:
        report.said.append("config/ is there, and any container can read it")
    return report


def _config_paths(folder: Path, published: Published) -> list[Path]:
    paths: list[Path] = [folder / "config"]
    for name, source in sorted(published.files.items()):
        target = folder / "config" / name
        paths.append(target)
        if source.is_dir():
            paths += [target / path.relative_to(source) for path in sorted(source.rglob("*"))]
    return paths
