"""The LLM gateway's (LiteLLM proxy's) admin API, called with the master key, for the scripts that
provision it: create-tenant and create-portal-key."""

import hashlib
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class Gateway:
    """The proxy's admin API, called with the master key.

    Args:
        base_url: Where the proxy is.
        master_key: Its master key.
        script: The script's name, which its exit messages begin with.
    """

    def __init__(self, base_url: str, master_key: str, script: str) -> None:
        self.base_url = base_url
        self.master_key = master_key
        self.script = script

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """Send one request; return the decoded JSON, or raise HTTPError.

        Exits when the gateway can't be reached, doesn't answer in time or drops the connection.
        """
        request = urllib.request.Request(
            self.base_url + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bearer {self.master_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError:
            raise
        except OSError as error:
            # A URLError while connecting; a TimeoutError or a dropped connection while waiting
            # for the answer.
            reason = getattr(error, "reason", error)
            raise SystemExit(f"{self.script}: the gateway at {self.base_url}: {reason}") from error


def error_message(error: urllib.error.HTTPError) -> str:
    """The proxy's error message, for an HTTP error (which it closes)."""
    with error:
        try:
            return str(json.loads(error.read())["error"]["message"])
        except (ValueError, KeyError, TypeError):
            return f"HTTP {error.code}"


def registered(
    gateway: Gateway, key: str, *, alias: str, team: str | None, user: str | None
) -> bool:
    """Whether the proxy has this key, live, under this alias and for this team or user.

    A key a person prepared is or isn't yet. The proxy answers 200 for a key it deleted too, with
    the status `deleted`, and for one under another alias or team, which doesn't open what it
    should: only an active key that is the one wanted counts.

    The proxy is asked by the key's SHA-256, which it stores keys by and accepts here, so the key
    itself is in no address, and so in no access log or trace.
    """
    try:
        answer = gateway.call("GET", f"/key/info?key={hashlib.sha256(key.encode()).hexdigest()}")
    except urllib.error.HTTPError as error:
        with error:
            # An unknown key is a 404 or a 401, by the proxy's version; else it is the proxy's.
            if error.code in {400, 401, 404}:
                return False
            raise SystemExit(f"{gateway.script}: reading a key: {error_message(error)}") from error
    info = answer.get("info") if isinstance(answer, dict) else None
    if not isinstance(info, dict):
        return False
    return (
        info.get("status") == "active"
        and info.get("key_alias") == alias
        and (team is None or info.get("team_id") == team)
        and (user is None or info.get("user_id") == user)
    )


TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
"""What a tenant's name may be: its team is `tenant-<name>`."""


@dataclass(frozen=True)
class Tenant:
    """A tenant's team on the gateway, and the key that acts for it."""

    name: str
    max_budget: float | None = 10.0
    budget_duration: str = "30d"
    rpm_limit: int | None = None
    tpm_limit: int | None = None
    models: tuple[str, ...] = field(default_factory=tuple)
    key_alias: str | None = None
    allow_mock_responses: bool = False


def apply_budget(gateway: Gateway, tenant: Tenant, info: Any, say: Callable[[str], None]) -> None:
    """Make an existing team's budget the tenant's, when it differs, and only then: setting a
    budget again starts its period again, and it would never end if every start did."""
    team = info.get("team_info", info) if isinstance(info, dict) else {}
    have = team.get("max_budget")
    if have == tenant.max_budget and (
        tenant.max_budget is None or team.get("budget_duration") == tenant.budget_duration
    ):
        return
    body: dict[str, Any] = {"team_id": f"tenant-{tenant.name}", "max_budget": tenant.max_budget}
    if tenant.max_budget is not None:
        body["budget_duration"] = tenant.budget_duration
    try:
        gateway.call("POST", "/team/update", body)
    except urllib.error.HTTPError as error:
        with error:
            message = error_message(error)
            raise SystemExit(f"{gateway.script}: updating the budget: {message}") from error
    limit = (
        "none" if tenant.max_budget is None else f"{tenant.max_budget} a {tenant.budget_duration}"
    )
    say(f"{gateway.script}: team tenant-{tenant.name}: the budget is now {limit}")


def create_tenant(
    gateway: Gateway,
    tenant: Tenant,
    say: Callable[[str], None],
    *,
    key: str | None = None,
    reapply_budget: bool = False,
) -> str | None:
    """Make the tenant's team and a key for it, where they aren't; return the new key.

    An existing team is kept as it is, and a key is made only when its alias is new, since a key's
    secret can't be read back: then the result is None. With KEY, a key a person prepared, that
    value is the key's, and one the proxy already knows leaves everything as it is. With
    REAPPLY_BUDGET, a team that exists gets the tenant's budget if it has another."""
    script = gateway.script
    team_id = f"tenant-{tenant.name}"
    key_alias = tenant.key_alias or f"{tenant.name}-default"
    metadata: dict[str, Any] = {"tenant": tenant.name}
    if tenant.allow_mock_responses:
        metadata["allow_client_mock_response"] = True
    team: dict[str, Any] = {
        "team_id": team_id,
        "team_alias": tenant.name,
        "models": list(tenant.models),
        "metadata": metadata,
    }
    if tenant.max_budget is not None:
        team |= {"max_budget": tenant.max_budget, "budget_duration": tenant.budget_duration}
    if tenant.rpm_limit is not None:
        team["rpm_limit"] = tenant.rpm_limit
    if tenant.tpm_limit is not None:
        team["tpm_limit"] = tenant.tpm_limit

    try:
        info = gateway.call("GET", f"/team/info?team_id={team_id}")
        say(f"{script}: team {team_id} exists; kept as it is")
        if reapply_budget:
            apply_budget(gateway, tenant, info, say)
    except urllib.error.HTTPError as error:
        with error:
            if error.code != 404:
                raise SystemExit(
                    f"{script}: reading team {team_id}: {error_message(error)}"
                ) from error
            try:
                gateway.call("POST", "/team/new", team)
            except urllib.error.HTTPError as creating:
                message = error_message(creating)
                raise SystemExit(f"{script}: creating team {team_id}: {message}") from creating
            say(f"{script}: created team {team_id}")

    body: dict[str, Any] = {
        "team_id": team_id,
        "key_alias": key_alias,
        "metadata": {"tenant": tenant.name},
    }
    if key is not None:
        if registered(gateway, key, alias=key_alias, team=team_id, user=None):
            say(f"{script}: key {key_alias} is registered already")
            return None
        # The alias may be a key of another value: the prepared one is the one that counts.
        try:
            gateway.call("POST", "/key/delete", {"key_aliases": [key_alias]})
        except urllib.error.HTTPError as error:
            with error:
                if error.code != 404:
                    message = error_message(error)
                    raise SystemExit(f"{script}: replacing key {key_alias}: {message}") from error
        body["key"] = key
    try:
        created = gateway.call("POST", "/key/generate", body)
    except urllib.error.HTTPError as error:
        with error:
            message = error_message(error)
            if "already exists" in message:
                say(f"{script}: key {key_alias} exists; use --key-alias for another key")
                return None
            raise SystemExit(f"{script}: creating key {key_alias}: {message}") from error
    return str(created["key"])


USER = "portalr"
KEY_ALIAS = "portal-spend-read"
ROUTES = ["/team/info", "/team/list", "/team/daily/activity", "/tag/daily/activity"]
"""The routes portalr's readers call (portalr.readers.litellm and usage)."""


def provision(
    gateway: Gateway, say: Callable[[str], None], *, rotate: bool = False, key: str | None = None
) -> str | None:
    """Make the user and the key, where they aren't; return the new key, or None if one was there.

    With `rotate`, a key that is there is deleted by its alias first, and another is made. With
    `key`, a key a person prepared, that value is the key's; one the proxy already knows leaves
    everything as it is, and one it doesn't replaces whatever the alias was."""
    try:
        gateway.call("GET", f"/user/info?user_id={USER}")
        say(f"{gateway.script}: user {USER} exists; kept as it is")
    except urllib.error.HTTPError as error:
        with error:
            message = error_message(error)
            if error.code not in {400, 404}:
                raise SystemExit(f"{gateway.script}: reading user {USER}: {message}") from error
            try:
                gateway.call(
                    "POST",
                    "/user/new",
                    {"user_id": USER, "user_role": "proxy_admin_viewer", "auto_create_key": False},
                )
            except urllib.error.HTTPError as creating:
                message = error_message(creating)
                raise SystemExit(f"{gateway.script}: creating user {USER}: {message}") from creating
            say(f"{gateway.script}: created user {USER}, the proxy's view-only admin")
    if key is not None:
        if registered(gateway, key, alias=KEY_ALIAS, team=None, user=USER):
            say(f"{gateway.script}: key {KEY_ALIAS} is registered already")
            return None
        rotate = True
    if rotate:
        try:
            gateway.call("POST", "/key/delete", {"key_aliases": [KEY_ALIAS]})
        except urllib.error.HTTPError as error:
            with error:
                message = error_message(error)
                if error.code != 404:
                    raise SystemExit(
                        f"{gateway.script}: deleting key {KEY_ALIAS}: {message}"
                    ) from error
        else:
            say(f"{gateway.script}: deleted key {KEY_ALIAS}; the one it was stops working")
    body = {"key_alias": KEY_ALIAS, "user_id": USER, "allowed_routes": ROUTES}
    if key is not None:
        body["key"] = key
    try:
        created = gateway.call("POST", "/key/generate", body)
    except urllib.error.HTTPError as error:
        with error:
            message = error_message(error)
            if error.code == 400 and "already exists" in message:
                exists = f"key {KEY_ALIAS} exists; its value can't be read back: --rotate"
                say(f"{gateway.script}: {exists}")
                return None
            raise SystemExit(f"{gateway.script}: creating key {KEY_ALIAS}: {message}") from error
    return str(created["key"])
