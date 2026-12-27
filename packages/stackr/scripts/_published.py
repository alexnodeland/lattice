"""The published Compose file: one `compose.yaml` and a `config/` folder, made from stackr's own.

stackr runs these services today, from `compose.yaml`, the task trackers' `trackers/*/compose.yaml`
and the application template's `app` service. Nothing here is a second copy of any of them: this
reads those files and changes only what a person running from a folder, with no clone and no
`make`, needs changed. Every change is in a table below, with its reason, so that the drift test
can tell a deliberate difference from an accident:

- `PROFILE_PARTS`: stackr's profiles, and the part each one is.
- `NETWORKS`: stackr's networks, and what they are in the published file.
- `REWRITES`: text that differs.
- `DIFFERENCES`: every other difference between a service here and in stackr's own file.

The published file has a Compose profile for each part. A service with none is always on.
Compose reads `${X:?}` in every service of the file, switched on or off, so a secret is made for
every part (`setup` does it, through `setup-env`'s code) and a part is switched on by name alone.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jinja2
import yaml

from _env import ROOT

PROJECT = "lattice"
"""The Compose project's name, and so its networks' and volumes' prefix."""

GRAFANA_IMAGE = "ghcr.io/alexnodeland/stackr-grafana"
"""Grafana with its ClickHouse plugin, which stackr builds and the release publishes (ADR-0035)."""

LATTICE_REPOSITORY = "ghcr.io/alexnodeland/lattice"
"""lattice's own image, which the release publishes (deploy/image-archive says its name)."""


def lattice_image(version: str) -> str:
    """The image the application, `provision` and `setup` run: LATTICE_IMAGE where that is set (a
    local build), or this release's, at stackr's own version, which the release tags it with."""
    return f"${{LATTICE_IMAGE:-{LATTICE_REPOSITORY}:{version}}}"


@dataclass(frozen=True)
class Part:
    """A part a person adds: a Compose profile of the published file."""

    name: str
    summary: str
    blocked: str = ""
    """Why it can't be added yet, or empty when it can."""


PARTS = (
    Part("monitoring", "Traces, logs, metrics, profiles and dashboards"),
    Part("model-traces", "Langfuse, with ClickHouse and its file storage"),
    Part("analytics", "Umami and ClickHouse: how people use the portal"),
    Part("vikunja", "A task board"),
    Part("plane", "A task board"),
    Part("model", "A language model on this machine", "its profile isn't built yet (#1124)"),
    Part(
        "office",
        "WordCraft, GridCraft, DeckCraft, PdfCraft",
        "their images aren't published yet (#1624)",
    ),
    Part(
        "design",
        "PhotoCraft, VectorCraft, DesignCraft, FigCraft",
        "their images aren't published yet (#1624)",
    ),
    Part(
        "media", "FilmCraft, EffectCraft, SoundCraft", "their images aren't published yet (#1624)"
    ),
    Part("cad", "CADCraft, FreeCAD, SolidCraft", "their images aren't published yet (#1624)"),
    Part("blender", "Blender", "its image isn't published yet (#1624)"),
    Part("diagrams", "The diagrams worker", "its image isn't published yet (#1624)"),
    Part(
        "domain",
        "Caddy, with a certificate for your domain",
        "it comes with the single host's files",
    ),
)

APPS = {
    "wordcraft": "office",
    "gridcraft": "office",
    "deckcraft": "office",
    "pdfcraft": "office",
    "photocraft": "design",
    "vectorcraft": "design",
    "designcraft": "design",
    "figcraft": "design",
    "filmcraft": "media",
    "effectcraft": "media",
    "soundcraft": "media",
    "cadcraft": "cad",
    "freecad": "cad",
    "solidcraft": "cad",
}
"""A single app's name, and the part it is in. None has a published image yet."""

CORE = "core"
DROPPED = "dropped"
PROFILE_PARTS: dict[str, tuple[str, ...]] = {
    # What lattice can't run without: PostgreSQL (stackr's `postgres` profile), GoTrue (`auth`),
    # the model gateway and its Valkey (`gateway`), and db-init, which makes each one's database.
    "postgres": (CORE,),
    "auth": (CORE,),
    "gateway": (CORE,),
    "observability": ("monitoring",),
    "langfuse": ("model-traces",),
    # ClickHouse's own profile is the one Langfuse's and portalr's analytics both pull in.
    "clickhouse": ("model-traces", "analytics"),
    "analytics": ("analytics",),
    "umami": ("analytics",),
    # The `-init` profiles are never started alone: `make up` runs each one-off job after its
    # service. Here each is a service of its part, which waits for the one it follows.
    "analytics-init": ("analytics",),
    "umami-init": ("analytics",),
    # The smoke test's own tools, which are no service.
    "smoke": (DROPPED,),
}
"""Each of stackr's profiles, and the published profile (the part) it becomes."""

NETWORKS: dict[str, str | None] = {
    # The project's own network is the stack's: no fixed name, so two installs don't collide.
    "default": "default",
    # The network of the stack's services that the libraries' dev containers join.
    "stackr": "default",
    # Local Supabase's: the published file runs on plain PostgreSQL, on the default network.
    "supabase": None,
    # Umami's ingest, which `make up` creates by hand, internal: here a network of the file's.
    "stackr-umami": "umami-ingest",
    "umami": "umami-ingest",
    "umami-ingest": "umami-ingest",
    # Umami's own: PostgreSQL's alone, and the one that publishes its port.
    "umami-db": "umami-db",
    "umami-ui": "umami-ui",
}
"""A network of stackr's, and what it is in the published file (None: left out)."""

PUBLISHED_NETWORKS: dict[str, dict[str, Any]] = {
    # `make up` makes it with `docker network create --internal`, so no container on it has a
    # route out (ADR-0050): the file says so itself.
    "umami-ingest": {"internal": True},
}
"""A network the published file declares itself, where stackr's `make` makes it."""

TRACKER_NETWORKS = ("vikunja", "plane")
"""A task tracker's own `default` network is a network of its own here, named for it: Plane's
proxy finds its web, API and admin servers by aliases that no other service may share."""

NOT_SET_UP = "run setup from the lattice image, as the install guide shows"
"""What a setting the file needs says when `setup` hasn't made it: Compose reads every `${X:?}` of
the file, `docker compose run setup` too, so the way out is the image's own `setup`, with `docker
run`, which doesn't."""

COMPOSE_HEADER = "# lattice's Compose file, written by `setup`"
"""How the file `setup` writes begins, which tells it from one that someone else wrote."""

REWRITES: tuple[tuple[str, str, str], ...] = (
    (
        r"\$\{STACKR_DB_HOST:-supabase_db_stackr-supabase\}",
        "${STACKR_DB_HOST:-postgres}",
        "There is no local Supabase: the database is the file's own PostgreSQL, which `make up` "
        "reaches by setting STACKR_DB_HOST=postgres.",
    ),
    (
        r"\$\{STACKR_DB_ADMIN_PASSWORD:-postgres\}",
        "${POSTGRES_ADMIN_PASSWORD:?" + NOT_SET_UP + "}",
        "`make up` copies POSTGRES_ADMIN_PASSWORD into STACKR_DB_ADMIN_PASSWORD; "
        "Compose can name it directly.",
    ),
    (
        r"run make env",
        NOT_SET_UP,
        "The command that makes the secrets is `setup`.",
    ),
)
"""Text that differs, as a pattern, what replaces it and why."""

ONE_SHOT_WAITERS: dict[str, tuple[str, str]] = {
    "clickhouse-init": (
        "umami",
        "portalr's analytics database is made before Umami starts",
    ),
    "umami-init": (
        "umami-retention",
        "Umami's accounts and website are made before its retention job starts",
    ),
}
"""A one-off job nothing depends on, and the service that waits for it, with why.

`make up` runs these two jobs with `docker compose run`, after their service, so that `up --wait`
waits on no container that exits. Here they are services of the file, and `up --wait` refuses a
container that has exited unless another service waits for it to complete: db-init has its
dependents, and these two get one each. The waiter is not their service (Umami's own job needs it
healthy first), and none of the jobs depends on it."""

COMPARED = (
    "image",
    "mem_limit",
    "memswap_limit",
    "cpus",
    "pids_limit",
    "user",
    "read_only",
    "cap_drop",
    "cap_add",
    "security_opt",
    "init",
    "tmpfs",
    "networks",
    "healthcheck",
)
"""What the drift test holds the published file and stackr's own to, service by service."""

DIFFERENCES: dict[tuple[str, str], str] = {
    **{
        ("app", key): "the published file holds the application to APP_LIMITS (ADR-0056)"
        for key in (
            "read_only",
            "tmpfs",
            "cap_drop",
            "security_opt",
            "pids_limit",
            "mem_limit",
            "memswap_limit",
        )
    },
    ("grafana", "image"): (
        "stackr builds Grafana with its ClickHouse plugin on each machine (`build:`, tagged "
        "`stackr-grafana:local`); the published file pulls the image the release publishes "
        "(ADR-0035), at stackr's version. It is not pinned by digest yet: the release knows the "
        "digest, this file doesn't."
    ),
    ("app", "image"): (
        "The template builds the application on each machine (`build: .`); the published file "
        "runs lattice's image, which the release publishes (deploy/lattice), at stackr's own "
        "version unless LATTICE_IMAGE names another."
    ),
}
"""Every difference between a service of the published file and its own in stackr's files, in the
fields COMPARED, by (service, field), with its reason. Networks differ by `NETWORKS` and
`TRACKER_NETWORKS` alone, which are listed above; any other difference fails the drift test, and
so does an entry here that no longer differs."""

APP_CONTEXT: dict[str, Any] = {
    "project_name": "lattice",
    "project_slug": PROJECT,
    "use_files": False,
    "use_portal": True,
    "use_reflexr": True,
    "use_diagrams": False,
    "use_tracker": False,
    "tracker": "none",
    "hosting": "none",
    "app_port": 8800,
    "crafts": {},
}
"""The answers the template's `app` service is drawn with: lattice's own application, with no
native files (their workers are the crafting apps' images, which aren't published yet)."""

APP_ANSWERS: dict[str, Any] = {
    "project_name": "lattice",
    "libraries": "both",
    "evals": True,
    "bridge": True,
    "tracker": "none",
    "ui": True,
    "native_files": False,
    "access": "grantr",
    "portal": True,
    "hosting": "none",
    "app_port": 8800,
}
"""The questions of the template's `copier.yml` that lattice's own application is rendered with,
which `scripts/render-app` answers and the image is built from. `APP_CONTEXT` is the same
application as the template's `compose.yaml.jinja` reads it; a test renders the template with
these answers and holds the two to one another.

The template takes one `tracker`, and its adapters' dependencies come with it: neither task
board's is in the image until the template can hold both (#1625). Native files (and so diagrams)
are off, since their workers are the crafting apps' images (#1624)."""

VARIABLE = re.compile(r"\$\{[^}]*\}")
REQUIRED = re.compile(r"\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*):\?")


class NoAliases(yaml.SafeDumper):
    """A dumper that writes every value out, where an anchor and alias would stand for it."""

    def ignore_aliases(self, data: Any) -> bool:
        return True

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        # A list's dashes are indented under its key, as Compose's own documentation writes them.
        return super().increase_indent(flow, False)


@dataclass
class Source:
    """One service as stackr's own files have it, and where it is from."""

    name: str
    service: dict[str, Any]
    origin: str
    """`stackr` (compose.yaml), a task tracker's name, or `template`."""
    directory: Path
    """What its relative paths are relative to."""


@dataclass
class Published:
    """The file, and the files it mounts."""

    compose: dict[str, Any]
    files: dict[str, Path] = field(default_factory=dict)
    """Each file or folder under `config/`, and where in stackr's files it is copied from."""
    sources: dict[str, Source] = field(default_factory=dict)
    """Each published service, as stackr's own files have it."""

    def render(self) -> str:
        """The `compose.yaml` text."""
        header = (
            f"{COMPOSE_HEADER} from stackr's own files: every service\n"
            "# pinned as stackr pins it, each part behind its profile (COMPOSE_PROFILES in .env).\n"
            "# Don't edit it: `setup` writes it again on every update. Your changes belong in\n"
            "# compose.override.yaml, which setup never touches.\n\n"
        )
        return header + yaml.dump(
            self.compose, Dumper=NoAliases, sort_keys=False, width=100, allow_unicode=True
        )


def _load(path: Path) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text())
    assert isinstance(loaded, dict)
    return loaded


def stackr_version(stackr: Path) -> str:
    """stackr's own version, which the release tags its images with."""
    return tomllib.loads((stackr / "pyproject.toml").read_text())["project"]["version"]


def app_service(stackr: Path) -> dict[str, Any]:
    """The template's `app` service, drawn with `APP_CONTEXT`."""
    template = (stackr / "template" / "compose.yaml.jinja").read_text()
    environment = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True)
    rendered = yaml.safe_load(environment.from_string(template).render(**APP_CONTEXT))
    return rendered["services"]["app"]


def sources(stackr: Path) -> list[Source]:
    """Every service of stackr's own files that the published file has, in order: the stack's,
    each task tracker's, and the application's. Services with no place in it are left out."""
    found: list[Source] = []
    for name, service in _load(stackr / "compose.yaml")["services"].items():
        parts = {part for profile in service.get("profiles", []) for part in PROFILE_PARTS[profile]}
        if parts == {DROPPED}:
            continue
        found.append(Source(name, service, "stackr", stackr))
    for tracker in TRACKER_NETWORKS:
        directory = stackr / "trackers" / tracker
        for name, service in _load(directory / "compose.yaml")["services"].items():
            found.append(Source(name, service, tracker, directory))
    found.append(Source("app", app_service(stackr), "template", stackr / "template"))
    return found


def _walk(value: Any, change: Any) -> Any:
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [_walk(item, change) for item in value]
    if isinstance(value, dict):
        return {key: _walk(item, change) for key, item in value.items()}
    return value


def _rewrite(text: str) -> str:
    for pattern, replacement, _reason in REWRITES:
        text = re.sub(pattern, lambda _match, r=replacement: r, text)
    return text


def profiles_of(source: Source) -> list[str]:
    """The published profiles of a service: its part's name, or its parts', or none for the core."""
    if source.name == "app":
        # lattice itself is part of the core: it starts with the rest.
        return []
    if source.origin != "stackr":
        return [source.origin]
    parts = {part for profile in source.service["profiles"] for part in PROFILE_PARTS[profile]}
    if CORE in parts:
        return []
    return [part.name for part in PARTS if part.name in parts]


def network_name(source: Source, network: str) -> str | None:
    """What one network of a service of stackr's is in the published file."""
    if network == "default" and source.origin in TRACKER_NETWORKS:
        return source.origin
    return NETWORKS[network]


class _Copies:
    """The files the file mounts, and the name each has under `config/`."""

    def __init__(self, stackr: Path) -> None:
        self.stackr = stackr
        self.files: dict[str, Path] = {}

    def name(self, path: Path) -> str:
        relative = Path(os.path.relpath(path, self.stackr))
        kept = [part for part in relative.parts if part not in ("..", "deploy", "trackers")]
        if kept[0] == "template":
            kept[0] = "app"
        return "/".join(kept)

    def _keep(self, source: Path) -> None:
        name = self.name(source)
        assert self.files.setdefault(name, source) == source, f"two files are named {name}"

    def take(self, directory: Path, written: str) -> str:
        """The published path of a file or folder `written` in a service of stackr's files, which
        is copied under `config/`.

        A path with a variable in it takes what its fixed part names, and keeps the variable: the
        gateway's model groups, `groups/${STACKR_GATEWAY_MODELS:-providers}.yaml`, take the
        folder `groups/`; the gateway's `ca${STACKR_UPSTREAM_CA:+-upstream}.env` takes the files
        that match `ca*.env`.
        """
        before, variable, after = written.partition("${")
        stem = (directory / before).resolve()
        if not variable:
            assert stem.exists(), f"{written} is not in stackr's files"
            self._keep(stem)
            return f"./config/{self.name(stem)}"
        if before.endswith("/"):
            assert stem.is_dir(), f"{before} is not a folder in stackr's files"
            self._keep(stem)
            return f"./config/{self.name(stem)}/{variable}{after}"
        suffix = after.partition("}")[2]
        for match in sorted(stem.parent.glob(f"{stem.name}*{suffix}")):
            self._keep(match)
        return f"./config/{self.name(stem.parent)}/{stem.name}{variable}{after}"


def _bind(volume: str) -> tuple[str, str] | None:
    """A volume's path and the rest of it (`:/in/the/container:ro`), when it is a bind mount of a
    path beside the compose file; a variable in the path may hold a `:`."""
    if not volume.startswith("."):
        return None
    masked = VARIABLE.sub(lambda match: "_" * len(match.group()), volume)
    colon = masked.index(":")
    return volume[:colon], volume[colon:]


def _networks(source: Source, declared: list[str] | dict[str, Any]) -> list[str] | dict[str, Any]:
    if isinstance(declared, dict):
        return {
            published: value
            for network, value in declared.items()
            if (published := network_name(source, network))
        }
    names = (network_name(source, network) for network in declared)
    return list(dict.fromkeys(name for name in names if name))


def _env_file(source: Source, copies: _Copies, entry: str | dict[str, Any]) -> str | dict[str, Any]:
    path = entry if isinstance(entry, str) else entry["path"]
    if source.name == "app" and path == ".env":
        # The application's own settings, apart from the stack's secrets in the file's .env.
        published = "./app.env"
    else:
        published = copies.take(source.directory, path)
    return published if isinstance(entry, str) else entry | {"path": published}


def _service(source: Source, copies: _Copies, grafana: str, image: str) -> dict[str, Any]:
    service = _walk(dict(source.service), _rewrite)
    service.pop("build", None)
    service.pop("profiles", None)
    if source.name == "grafana":
        service["image"] = grafana
    if source.name == "app":
        service["image"] = image
        # It starts once `provision` has made its database role and its keys.
        service["depends_on"] = {"provision": {"condition": "service_completed_successfully"}}
    if profiles := profiles_of(source):
        service["profiles"] = profiles
    declared = service.get("networks")
    if declared is None and source.origin in TRACKER_NETWORKS:
        declared = ["default"]
    if declared is not None:
        service["networks"] = _networks(source, declared)
    if "volumes" in service:
        service["volumes"] = [
            f"{copies.take(source.directory, bound[0])}{bound[1]}"
            if (bound := _bind(volume))
            else volume
            for volume in service["volumes"]
        ]
    for job, (waiter, _reason) in ONE_SHOT_WAITERS.items():
        if source.name == waiter:
            service["depends_on"] = _depends(service.get("depends_on", {})) | {
                job: {"condition": "service_completed_successfully"}
            }
    if "env_file" in service:
        service["env_file"] = [_env_file(source, copies, entry) for entry in service["env_file"]]
    return service


def _depends(declared: list[str] | dict[str, Any]) -> dict[str, Any]:
    if isinstance(declared, dict):
        return dict(declared)
    return {name: {"condition": "service_started"} for name in declared}


def _network_names(service: dict[str, Any]) -> list[str]:
    if "network_mode" in service:
        return []
    return list(service.get("networks", ["default"]))


TOOL_PROFILES = ("setup", "admin")
"""The profiles of the commands a person runs with `docker compose run`: not parts, never on."""

ADDED = ("provision", "setup", "admin")
"""The services of the published file that stackr's own files don't have: `provision` and `setup`
(the one-shot jobs of an install with no clone and no `make`) and `admin` (the first person in)."""

SERVICE_LIMITS: dict[str, Any] = {
    "restart": "no",
    "read_only": True,
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges:true"],
    "pids_limit": 128,
    "mem_limit": "256m",
    "memswap_limit": "256m",
}
"""What each added service is held to: nothing to write to, no capability, no new privilege."""


APP_LIMITS: dict[str, Any] = {
    "read_only": True,
    "tmpfs": ["/tmp:size=64m,mode=1777"],
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges:true"],
    "pids_limit": 256,
    "mem_limit": "768m",
    "memswap_limit": "768m",
}
"""What the application is held to, which it serves requests under: a root file system it can't
write (its `/tmp` is memory), no capability, no new privilege, and a bound on processes and
memory. The measured memory of a turn is in ADR-0056."""


APP_ENVIRONMENT = {
    "OTEL_SDK_DISABLED": "${STACKR_APP_OTEL_DISABLED:-true}",
    # The portal's own origin and the one mini apps run on, which must agree with the address and
    # the ports the application is published on: the ports are worked out when Compose starts,
    # from `.env`'s own, so a person who changes one after `setup` has the right address; the
    # host is `setup`'s, from APP_BIND. `PORTAL_URL` and `PORTAL_APPS_URL` in `.env` say
    # otherwise, where the portal is served elsewhere.
    "PORTAL_URL": "${PORTAL_URL:-http://${APP_ORIGIN_HOST:-127.0.0.1}:${APP_PORT:-8800}}",
    "PORTAL_APPS_URL": "${PORTAL_APPS_URL:-http://${APP_ORIGIN_HOST:-127.0.0.1}:${APPS_PORT:-8801}}",
}
"""What the application is given beside `app.env`. Telemetry is its own only with monitoring on
(`setup` writes the setting): with nothing to receive it, the SDK would retry on every stop, and the
stop would end in a kill."""


def added_services(image: str, app: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The services that are the published file's own, each running lattice's image.

    - `provision` runs on every `up`, after PostgreSQL and the gateway answer and before the
      application starts: the application's database role and its keys on the gateway, which
      `setup` made. It is the only one that is given the gateway's master key, besides the gateway.
    - `setup` is `docker compose run --rm setup add monitoring`: the same command as
      `docker run ... setup`, on this folder. It is in a profile of its own, on no network, and
      gets no Docker socket. It runs as SETUP_USER, whoever ran `setup` first, so every file it
      writes is theirs.
    - `admin` is the application's own command (`lattice-admin`), for the first person in:
      `docker compose run --rm admin first-run EMAIL`. In a profile of its own, with the
      application's settings and no ports.
    """
    return {
        "provision": {
            "image": image,
            **SERVICE_LIMITS,
            "entrypoint": ["provision"],
            "environment": {
                "LITELLM_MASTER_KEY": "${LITELLM_MASTER_KEY:?" + NOT_SET_UP + "}",
                "LITELLM_API_KEY": "${LATTICE_GATEWAY_KEY:?" + NOT_SET_UP + "}",
                "PORTAL_LITELLM_KEY": "${LATTICE_PORTAL_KEY:?" + NOT_SET_UP + "}",
                "DATABASE_URL": "${STACK_DATABASE_URL:?" + NOT_SET_UP + "}",
                # The superuser's, which no other service of lattice's is given.
                "DATABASE_ADMIN_URL": "${STACK_DATABASE_SUPERUSER_URL:?" + NOT_SET_UP + "}",
                "DATABASE_OWNER_URL": "${STACK_DATABASE_ADMIN_URL:?" + NOT_SET_UP + "}",
                "PROVISION_TENANT": "${LATTICE_TENANT:-home}",
                "LITELLM_BASE_URL": "http://litellm:4000",
                "PROVISION_BUDGET": "${LATTICE_BUDGET:-}",
            },
            "networks": ["default"],
            "depends_on": {
                "postgres": {"condition": "service_healthy"},
                "db-init": {"condition": "service_completed_successfully"},
                "litellm": {"condition": "service_healthy"},
            },
        },
        "setup": {
            "image": image,
            "profiles": ["setup"],
            **SERVICE_LIMITS,
            "entrypoint": ["setup"],
            "user": "${SETUP_USER:?" + NOT_SET_UP + "}",
            "network_mode": "none",
            "volumes": ["./:/setup"],
        },
        "admin": {
            "image": image,
            "profiles": ["admin"],
            **SERVICE_LIMITS,
            "entrypoint": ["lattice-admin"],
            "env_file": app["env_file"],
            "environment": {"DEFAULT_TENANT": "${LATTICE_TENANT:-home}"},
            "networks": ["default"],
        },
    }


def generate(stackr: Path = ROOT) -> Published:
    """The published file, and the files `config/` is to hold, from stackr's own files."""
    copies = _Copies(stackr)
    version = stackr_version(stackr)
    grafana = f"{GRAFANA_IMAGE}:{version}"
    image = lattice_image(version)
    found = sources(stackr)
    services = {source.name: _service(source, copies, grafana, image) for source in found}
    services["app"] |= APP_LIMITS
    services["app"]["environment"] = {**services["app"]["environment"], **APP_ENVIRONMENT}
    services |= added_services(image, services["app"])
    stack = _load(stackr / "compose.yaml")
    definitions: dict[str, Any] = {
        "default": {},
        "umami-db": stack["networks"]["umami-db"],
        "umami-ui": stack["networks"]["umami-ui"] or {},
        **PUBLISHED_NETWORKS,
        **{tracker: {} for tracker in TRACKER_NETWORKS},
    }
    used = {name for service in services.values() for name in _network_names(service)}
    declared_volumes: dict[str, Any] = _load(stackr / "compose.yaml")["volumes"]
    for tracker in TRACKER_NETWORKS:
        declared_volumes |= _load(stackr / "trackers" / tracker / "compose.yaml")["volumes"]
    named = {
        volume.split(":", 1)[0]
        for service in services.values()
        for volume in service.get("volumes", [])
        if not volume.startswith((".", "/", "$"))
    }
    compose = {
        "name": PROJECT,
        "networks": {name: definitions[name] for name in definitions if name in used},
        "volumes": {name: value for name, value in declared_volumes.items() if name in named},
        "services": services,
    }
    return Published(compose, copies.files, {source.name: source for source in found})


def required(compose: dict[str, Any]) -> list[str]:
    """The settings the file asks for with `${NAME:?...}`, in order of first appearance."""
    text = yaml.dump(compose, Dumper=NoAliases, sort_keys=False, width=1_000_000)
    return list(dict.fromkeys(match["name"] for match in REQUIRED.finditer(text)))


def write(published: Published, folder: Path) -> None:
    """Write `compose.yaml` and `config/` into a folder, a file at a time, all or nothing for each.

    Files are 0644 and folders 0755 (an executable stays one), whatever the writer's umask: the
    containers that read `config/` run as other users than the person who ran this.
    """
    folder.mkdir(parents=True, exist_ok=True)
    for name, source in sorted(published.files.items()):
        target = folder / "config" / name
        if source.is_dir():
            for path in sorted(source.rglob("*")):
                if path.is_file():
                    _copy(folder, path, target / path.relative_to(source))
        else:
            _copy(folder, source, target)
    _place(folder, folder / "compose.yaml", published.render().encode(), 0o644)


def _copy(root: Path, source: Path, target: Path) -> None:
    _place(root, target, source.read_bytes(), 0o755 if source.stat().st_mode & 0o111 else 0o644)


def _place(root: Path, target: Path, content: bytes, mode: int) -> None:
    current = root
    for part in target.parent.relative_to(root).parts:
        current = current / part
        if not current.exists():
            current.mkdir()
            current.chmod(0o755)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.new")
    try:
        temporary.write_bytes(content)
        temporary.chmod(mode)
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
