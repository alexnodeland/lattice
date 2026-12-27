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

from _env import LINE, ROOT, read_env
from _published import APPS, PARTS, Part, Published, generate, required, write
from _setup_env import Resolved, resolve, write_private
from _wiring import Flags, values_of

APPLICATION = "lattice"
"""The application's name: its package, its database role (`lattice_app`) and its tenant."""

ENV_BLOCK = """
# --- set by `setup`: the parts that are on, and what follows from them ---------
# `setup add` and `setup remove` write these (STACKR_DATABASE is above). Don't edit them.
COMPOSE_PROFILES=
STACKR_TRACES_EXPORTERS=
STACKR_GATEWAY_TELEMETRY=
# Who ran `setup`: the `setup` service of compose.yaml runs as them, so its files stay theirs.
SETUP_USER=
# The image lattice, `provision` and `setup` run as, when it isn't this release's (a local build).
LATTICE_IMAGE=

# --- lattice's own keys, made by `setup` -----------------------------------------
# The password of the database role it works as, and its key and the portal's on the model
# gateway, which `provision` registers there. The gateway's master key stays with the gateway.
LATTICE_DB_PASSWORD=generate:hex
LATTICE_GATEWAY_KEY=generate:token:sk-
LATTICE_PORTAL_KEY=generate:token:sk-
# What lattice may spend on models, in US dollars for 30 days, as the gateway counts it. Empty is
# no limit. `provision` applies a change on the next `docker compose up`.
LATTICE_BUDGET=
# What lattice reads from the stack, which Compose fills `app/stackr.env` from: made from the
# settings above and the parts that are on.
STACK_DATABASE_URL=
STACK_DATABASE_ADMIN_URL=
STACK_AUTH_JWKS_URL=
STACK_AUTH_ADMIN_URL=
"""
"""Where the settings that follow from the parts, and lattice's own keys, go in `.env`."""

APP_ENV = "app.env"
"""lattice's own settings, beside `.env`: what it reads from the stack, and its keys, and nothing
else of the stack's secrets."""

KEYS = {"LITELLM_API_KEY": "LATTICE_GATEWAY_KEY", "PORTAL_LITELLM_KEY": "LATTICE_PORTAL_KEY"}
"""Each key the application reads, and the setting of `.env` that holds the value `setup` made."""

APP_SETTINGS_HEADER = """\
# lattice's own settings, written by `setup`: what it reads from the stack, and its keys. Setting
# these again is `setup`'s: it keeps any line it doesn't write, such as your own. Compose reads this
# file for the application and `admin`, and no other service.
"""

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
    """The settings that follow from which parts are on, as `make up` sets them, and from who runs
    `setup` and which image."""
    exporters = EXPORTERS if "model-traces" in profiles else EXPORTERS[:1]
    follows = {
        # The file runs on plain PostgreSQL, never local Supabase: what reads .env
        # (scripts/wire-app) takes the adapter from here.
        "STACKR_DATABASE": "postgres",
        "COMPOSE_PROFILES": ",".join(profiles),
        "STACKR_TRACES_EXPORTERS": f"[{', '.join(exporters)}]",
        "STACKR_GATEWAY_TELEMETRY": "true" if "monitoring" in profiles else "false",
        "SETUP_USER": f"{os.getuid()}:{os.getgid()}",
    }
    if os.environ.get("LATTICE_IMAGE"):
        # The image `setup` runs in says what it is (the build names it), so a folder it writes
        # starts that image and no other.
        follows["LATTICE_IMAGE"] = os.environ["LATTICE_IMAGE"]
    return follows


def _values(text: str) -> dict[str, str]:
    matches = (LINE.match(line.strip()) for line in text.splitlines())
    return {match["key"]: match["value"] for match in matches if match}


def wiring(stack: dict[str, str], current: dict[str, str], profiles: list[str]) -> dict[str, str]:
    """What the application reads from the stack, as `wire-app` writes it, for the parts on."""
    flags = Flags(
        analytics="analytics" in profiles,
        umami="analytics" in profiles,
        langfuse_project="model-traces" in profiles,
        local=False,
    )
    return values_of(APPLICATION, current, stack, flags, password=stack["LATTICE_DB_PASSWORD"]) | {
        name: stack[setting] for name, setting in KEYS.items()
    }


def make_env(folder: Path, stackr: Path, profiles: list[str]) -> Resolved:
    """`.env`'s next text: `.env.example`'s, with every secret made once and kept after, and the
    settings that follow from the parts. The settings `STACK_*` are what lattice reads from the
    stack (`_wiring.py`), which Compose fills `stackr.env` from."""
    existing = read_env(folder / ".env") | follows_from(profiles)
    example = (stackr / ".env.example").read_text() + ENV_BLOCK
    first = resolve(example, existing)
    stack = _values(first.text)
    current = read_env(folder / APP_ENV)
    wired = wiring(stack, current, profiles)
    # Every key the example has is made by now; what is computed is added over it, and the next
    # pass keeps the secrets the first made.
    computed = {name: value for name, value in wired.items() if name.startswith("STACK_")}
    second = resolve(example, stack | computed)
    second.added, second.generated = first.added, first.generated
    return second


def app_env(folder: Path, resolved: Resolved, profiles: list[str]) -> str:
    """`app.env`'s next text: the application's own settings, with any line of the person's kept."""
    stack = _values(resolved.text)
    current = read_env(folder / APP_ENV)
    wired = wiring(stack, current, profiles)
    ours = {name: value for name, value in wired.items() if not name.startswith("STACK_")}
    # What `setup` ever writes, with every part on: a line of that which isn't written now is one
    # of a part that was taken out, and goes. Any other line is the person's.
    ever = wiring(stack, current, [part.name for part in PARTS])
    kept = {name: value for name, value in current.items() if name not in ever}
    lines = [f"{name}={value}" for name, value in ours.items()]
    if kept:
        mine = (f"{name}={value}" for name, value in kept.items())
        lines += ["", "# Yours, kept as they are:", *mine]
    bad = sorted(name for name, value in ours.items() if "$" in value or "\n" in value)
    if bad:
        raise SetupError(f"{', '.join(bad)} has `$` or a line break, which .env can't hold")
    return APP_SETTINGS_HEADER + "\n".join(lines) + "\n"


def write_envs(folder: Path, stackr: Path, profiles: list[str]) -> Resolved:
    """Write `.env` and `app.env`, each for its owner alone."""
    result = make_env(folder, stackr, profiles)
    text = app_env(folder, result, profiles)
    write_private(folder / ".env", result.text)
    write_private(folder / APP_ENV, text)
    return result


def write_all(folder: Path, stackr: Path = ROOT) -> Report:
    """Write `compose.yaml` and `config/` again, and make `.env`, keeping what it has."""
    report = Report()
    profiles = profiles_on(read_env(folder / ".env"))
    write(generate(stackr), folder)
    created = not (folder / ".env").exists()
    result = write_envs(folder, stackr, profiles)
    report.said.append(f"wrote {folder / 'compose.yaml'} and {folder / 'config'}")
    report.said.append(f"{'made' if created else 'kept'} {folder / '.env'}, mode 0600")
    if result.generated:
        report.said.append(f"made {len(result.generated)} secrets")
    report.said.append(f"parts on: {', '.join(profiles) or 'none'}")
    env = read_env(folder / ".env")
    address = f"http://{env.get('APP_BIND') or '127.0.0.1'}:{env.get('APP_PORT') or 8800}"
    report.said.append("next: docker compose up --detach --wait")
    report.said.append("then: docker compose run --rm admin first-run YOU@EXAMPLE.COM")
    report.said.append(f"and sign in at {address}/portalr/app/")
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
        write_envs(folder, stackr, profiles)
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
    write_envs(folder, stackr, after)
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
    report.said.append("always on: PostgreSQL, GoTrue, Valkey, LiteLLM, lattice")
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
    own = folder / APP_ENV
    if not own.is_file():
        report.problems.append(f"{APP_ENV} is missing: run setup")
    elif own.stat().st_mode & 0o077 or own.stat().st_uid != os.getuid():
        report.problems.append(f"{APP_ENV} holds keys: it must be yours alone, chmod 600")
    else:
        report.said.append(f"{APP_ENV} is yours alone (0600)")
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
