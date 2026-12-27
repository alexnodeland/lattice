"""What an application reads from the stack: one definition, for `wire-app` and for `setup`.

`wire-app` writes it into an application's `.env` on this machine (`make dev`, the template's
`make`). `setup` writes it into the published Compose file's folder: the `STACK_*` settings into
`.env`, which is where Compose reads what `stackr.env` interpolates, and the rest into `app.env`.
Both call `values_of`, so a setting is made one way in both.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from _env import published_host

# Local Supabase's PostgreSQL, as the stack's services reach it, and its fixed admin password.
SUPABASE_DB = ("supabase_db_stackr-supabase", "postgres")
GOTRUE = "http://gotrue:9999"
# Any name does: GoTrue alone asks for no publishable key, and the browser is given it.
PUBLISHABLE = "sb_publishable_local"


@dataclass(frozen=True)
class Flags:
    """What is switched on beside the application: which of the stack's other services it reads."""

    analytics: bool = False
    umami: bool = False
    langfuse_project: bool = False
    local: bool = True
    """Whether to write the stack's addresses as this machine reaches them, for the local
    commands (`make first-run`, `make serve`). The published Compose file's folder has none."""


def database(
    stack: Mapping[str, str],
    postgres: bool,
    role: str,
    current: str,
    *,
    local: bool = True,
    password: str | None = None,
    owner_password: str | None = None,
) -> dict[str, str]:
    """The database's URLs, by the stack's adapter: as the app profile reaches it, and on the
    postgres adapter as this machine does too, for the local commands (`make first-run`).

    The role's password is PASSWORD, or the one CURRENT (its URL) has, or a new one.

    With OWNER_PASSWORD (on the postgres adapter) the application is given a database of its own,
    `<name>`, and a role that owns its tables and is no superuser (`<name>_owner`), as its
    `STACK_DATABASE_ADMIN_URL`; the superuser's URL is `STACK_DATABASE_SUPERUSER_URL`, for the
    one that makes them (`provision`) and no one else."""
    host, admin = ("postgres", stack["POSTGRES_ADMIN_PASSWORD"]) if postgres else SUPABASE_DB
    host = os.environ.get("STACKR_DB_HOST") or host
    admin = quote(os.environ.get("STACKR_DB_ADMIN_PASSWORD") or admin, safe="")
    password = password or urlsplit(current).password or secrets.token_hex(16)
    urls = {
        "STACK_DATABASE_URL": f"postgresql+asyncpg://{role}:{password}@{host}:5432/postgres",
        "STACK_DATABASE_ADMIN_URL": f"postgresql+asyncpg://postgres:{admin}@{host}:5432/postgres",
    }
    if postgres and owner_password:
        name = role.removesuffix("_app")
        urls = {
            "STACK_DATABASE_URL": f"postgresql+asyncpg://{role}:{password}@{host}:5432/{name}",
            "STACK_DATABASE_ADMIN_URL": (
                f"postgresql+asyncpg://{name}_owner:{owner_password}@{host}:5432/{name}"
            ),
            "STACK_DATABASE_SUPERUSER_URL": (
                f"postgresql+asyncpg://postgres:{admin}@{host}:5432/postgres"
            ),
        }
    if postgres and local:
        here = f"{published_host(dict(stack))}:{stack['POSTGRES_PORT']}"
        urls |= {
            "DATABASE_URL": f"postgresql+asyncpg://{role}:{password}@{here}/postgres",
            "DATABASE_ADMIN_URL": f"postgresql+asyncpg://postgres:{admin}@{here}/postgres",
        }
    return urls


def portal_auth(current: Mapping[str, str], *, postgres: bool) -> dict[str, str]:
    """Where the portal asks the sign-in service to invite people and name them, and under what.

    On the postgres adapter that is GoTrue alone, at its root (the prefix `/`: an empty value
    counts as unset). An address a person set for themselves, with its prefix, is kept; and on
    local Supabase the one this wrote for GoTrue is emptied, so a file wired for the other adapter
    doesn't keep it, and a person's own is left."""
    url = current.get("STACK_PORTAL_AUTH_URL", "")
    if url and url != GOTRUE:
        return {
            "STACK_PORTAL_AUTH_URL": url,
            "STACK_PORTAL_AUTH_PREFIX": current.get("STACK_PORTAL_AUTH_PREFIX", ""),
        }
    if postgres:
        return {"STACK_PORTAL_AUTH_URL": GOTRUE, "STACK_PORTAL_AUTH_PREFIX": "/"}
    return {"STACK_PORTAL_AUTH_URL": "", "STACK_PORTAL_AUTH_PREFIX": ""}


def values_of(
    name: str,
    current: Mapping[str, str],
    stack: Mapping[str, str],
    flags: Flags,
    *,
    password: str | None = None,
    owner_password: str | None = None,
) -> dict[str, str]:
    """What an application called NAME reads from the stack, by its adapter and what is on.

    CURRENT is the settings it has, which keep the password of the role it works as (unless
    PASSWORD names it) and the publishable key."""
    postgres = stack.get("STACKR_DATABASE") == "postgres"
    role = f"{name.replace('-', '_')}_app"
    values = {
        "LANGFUSE_PUBLIC_KEY": stack["LANGFUSE_PUBLIC_KEY"],
        "LANGFUSE_SECRET_KEY": stack["LANGFUSE_SECRET_KEY"],
        **database(
            stack,
            postgres,
            role,
            current.get("STACK_DATABASE_URL", ""),
            local=flags.local,
            password=password,
            owner_password=owner_password,
        ),
    }
    if flags.langfuse_project:
        values["PORTAL_LANGFUSE_PROJECT"] = stack["LANGFUSE_INIT_PROJECT_ID"]
    if postgres:
        values |= {
            "AUTH_ISSUER": stack["AUTH_PUBLIC_URL"],
            "AUTH_SERVICE_ROLE_KEY": stack["AUTH_SERVICE_ROLE_KEY"],
            "STACK_AUTH_JWKS_URL": f"{GOTRUE}/.well-known/jwks.json",
            "STACK_AUTH_ADMIN_URL": GOTRUE,
            "PORTAL_SUPABASE_KEY": current.get("PORTAL_SUPABASE_KEY") or PUBLISHABLE,
        }
        values |= portal_auth(current, postgres=True)
        if not flags.local:
            # This origin passes the sign-in calls on (the template's own `.env.example` says so
            # for a person's copy); with it unset, the portal is off.
            values["PORTAL_SUPABASE_URL"] = "/"
        if flags.local:
            # GoTrue as this machine reaches it, for the local commands.
            here = f"http://{published_host(dict(stack))}:{stack['AUTH_PORT']}"
            values |= {"AUTH_JWKS_URL": f"{here}/.well-known/jwks.json", "AUTH_ADMIN_URL": here}
    else:
        values |= {"STACK_AUTH_JWKS_URL": "", "STACK_AUTH_ADMIN_URL": ""}
        values |= portal_auth(current, postgres=False)
    if flags.analytics:
        values |= {
            "PORTAL_ANALYTICS_WRITER_PASSWORD": stack["CLICKHOUSE_ANALYTICS_WRITER_PASSWORD"],
            "PORTAL_ANALYTICS_PASSWORD": stack["CLICKHOUSE_ANALYTICS_PASSWORD"],
        }
        if flags.local:
            values["PORTAL_ANALYTICS_URL"] = f"http://127.0.0.1:{stack['CLICKHOUSE_HTTP_PORT']}"
    if flags.umami:
        values |= {
            "PORTAL_UMAMI_WEBSITE_ID": stack["UMAMI_WEBSITE_ID"],
            "PORTAL_UMAMI_PASSWORD": stack["UMAMI_PORTALR_PASSWORD"],
        }
    return values
