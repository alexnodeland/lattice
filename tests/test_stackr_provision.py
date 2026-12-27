"""lattice's side of an install with no clone: `setup` makes every key and `app.env`; `provision`
registers them. The settings the application reads from the stack are one definition
(`_wiring.py`), which `wire-app` writes on this machine and `setup` writes for the published
file."""

import hashlib
import importlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import stat
import subprocess
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

STACKR = Path(__file__).parent.parent / "packages" / "stackr"
SCRIPTS = STACKR / "scripts"
sys.path.insert(0, str(SCRIPTS))

_wiring = importlib.import_module("_wiring")
_gateway = importlib.import_module("_gateway")
_setup = importlib.import_module("_setup")
_published = importlib.import_module("_published")
_env = importlib.import_module("_env")


def command(name: str) -> ModuleType:
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(SCRIPTS / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


provision = command("provision")
setup = command("setup")
create_tenant = command("create-tenant")

STACK = {
    "STACKR_DATABASE": "postgres",
    "POSTGRES_ADMIN_PASSWORD": "admin-pw",
    "POSTGRES_PORT": "55432",
    "STACKR_BIND": "127.0.0.1",
    "AUTH_PUBLIC_URL": "http://localhost:9999",
    "AUTH_SERVICE_ROLE_KEY": "role-key",
    "AUTH_PORT": "9999",
    "LANGFUSE_PUBLIC_KEY": "pk",
    "LANGFUSE_SECRET_KEY": "sk",
    "LANGFUSE_INIT_PROJECT_ID": "project",
    "CLICKHOUSE_ANALYTICS_WRITER_PASSWORD": "writer",
    "CLICKHOUSE_ANALYTICS_PASSWORD": "reader",
    "CLICKHOUSE_HTTP_PORT": "8123",
    "UMAMI_WEBSITE_ID": "site",
    "UMAMI_PORTALR_PASSWORD": "umami",
}


# --- _wiring: one definition, two writers ---------------------------------------------------


def test_the_application_reads_the_stack_as_the_published_file_has_it() -> None:
    values = _wiring.values_of("lattice", {}, STACK, _wiring.Flags(local=False), password="role-pw")
    assert (
        values["STACK_DATABASE_URL"]
        == "postgresql+asyncpg://lattice_app:role-pw@postgres:5432/postgres"
    )
    assert values["STACK_DATABASE_ADMIN_URL"].startswith(
        "postgresql+asyncpg://postgres:admin-pw@postgres"
    )
    assert values["STACK_AUTH_JWKS_URL"] == "http://gotrue:9999/.well-known/jwks.json"
    assert values["PORTAL_SUPABASE_KEY"] == _wiring.PUBLISHABLE
    assert values["PORTAL_SUPABASE_URL"] == "/", "without it the portal is off"
    # Nothing as this machine reaches the stack, which there is no command here to use.
    assert not {"DATABASE_URL", "AUTH_JWKS_URL", "AUTH_ADMIN_URL", "PORTAL_ANALYTICS_URL"} & set(
        values
    )


def test_the_local_commands_get_the_addresses_of_this_machine_too() -> None:
    values = _wiring.values_of(
        "my-app", {"PORTAL_SUPABASE_KEY": "mine"}, STACK, _wiring.Flags(analytics=True)
    )
    assert values["DATABASE_URL"].startswith("postgresql+asyncpg://my_app_app:")
    assert values["DATABASE_URL"].endswith("@127.0.0.1:55432/postgres")
    assert values["AUTH_JWKS_URL"] == "http://127.0.0.1:9999/.well-known/jwks.json"
    assert values["PORTAL_ANALYTICS_URL"] == "http://127.0.0.1:8123"
    assert values["PORTAL_SUPABASE_KEY"] == "mine"
    assert "PORTAL_SUPABASE_URL" not in values, "the application's own .env has it"


def test_the_application_has_a_database_and_an_owner_of_its_own_and_the_superuser_is_apart() -> (
    None
):
    values = _wiring.values_of(
        "lattice",
        {},
        STACK,
        _wiring.Flags(local=False),
        password="role-pw",
        owner_password="own-pw",
    )
    assert (
        values["STACK_DATABASE_URL"]
        == "postgresql+asyncpg://lattice_app:role-pw@postgres:5432/lattice"
    )
    assert (
        values["STACK_DATABASE_ADMIN_URL"]
        == "postgresql+asyncpg://lattice_owner:own-pw@postgres:5432/lattice"
    )
    assert (
        values["STACK_DATABASE_SUPERUSER_URL"]
        == "postgresql+asyncpg://postgres:admin-pw@postgres:5432/postgres"
    )


def test_the_role_keeps_its_password_unless_one_is_given() -> None:
    kept = {"STACK_DATABASE_URL": "postgresql+asyncpg://lattice_app:kept@postgres:5432/postgres"}
    assert (
        ":kept@" in _wiring.values_of("lattice", kept, STACK, _wiring.Flags())["STACK_DATABASE_URL"]
    )
    given = _wiring.values_of("lattice", kept, STACK, _wiring.Flags(), password="given")
    assert ":given@" in given["STACK_DATABASE_URL"]


def test_what_is_on_beside_it_is_what_it_reads() -> None:
    values = _wiring.values_of(
        "lattice",
        {},
        STACK,
        _wiring.Flags(analytics=True, umami=True, langfuse_project=True, local=False),
    )
    assert values["PORTAL_ANALYTICS_WRITER_PASSWORD"] == "writer"
    assert values["PORTAL_UMAMI_PASSWORD"] == "umami"
    assert values["PORTAL_UMAMI_WEBSITE_ID"] == "site"
    assert values["PORTAL_LANGFUSE_PROJECT"] == "project"
    assert "PORTAL_ANALYTICS_URL" not in values


def test_on_local_supabase_gotrues_addresses_are_emptied() -> None:
    values = _wiring.values_of(
        "lattice", {}, STACK | {"STACKR_DATABASE": "supabase"}, _wiring.Flags()
    )
    assert values["STACK_AUTH_JWKS_URL"] == values["STACK_AUTH_ADMIN_URL"] == ""
    assert "supabase_db_stackr-supabase" in values["STACK_DATABASE_URL"]
    assert "AUTH_ISSUER" not in values


# --- _gateway: the keys a person prepared ---------------------------------------------------


def refused(code: int, message: str) -> urllib.error.HTTPError:
    body = io.BytesIO(json.dumps({"error": {"message": message}}).encode())
    return urllib.error.HTTPError("http://gateway", code, message, Message(), body)


class FakeGateway:
    """A proxy that remembers the keys it is given, by alias, and the teams."""

    script = "provision"

    def __init__(self) -> None:
        self.keys: dict[str, str] = {}
        self.meta: dict[str, dict[str, Any]] = {}
        self.archive: list[tuple[str, str, dict[str, Any]]] = []
        self.teams: set[str] = set()
        self.users: set[str] = set()
        self.calls: list[tuple[str, str]] = []
        self.team_bodies: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []
        self.limits: dict[str, Any] = {}

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        self.calls.append((method, path))
        if path.startswith("/key/info"):
            wanted = path.split("key=", 1)[1]
            for alias, value in self.keys.items():
                if hashlib.sha256(value.encode()).hexdigest() == wanted:
                    return {"key": wanted, "info": {**self.meta[alias], "status": "active"}}
            for alias, value, meta in self.archive:
                if hashlib.sha256(value.encode()).hexdigest() == wanted:
                    # As LiteLLM 1.108.35 does: 200, from its archive of deleted keys.
                    return {
                        "key": wanted,
                        "info": {**meta, "key_alias": alias, "status": "deleted"},
                    }
            raise refused(404, "no such key")
        if path.startswith("/team/info"):
            if path.split("=", 1)[1] not in self.teams:
                raise refused(404, "no such team")
            return {"team_info": self.limits}
        if path == "/team/new":
            assert body is not None
            self.teams.add(body["team_id"])
            self.team_bodies.append(body)
            self.limits = {k: body.get(k) for k in ("max_budget", "budget_duration")}
            return {}
        if path == "/team/update":
            assert body is not None
            self.updates.append(body)
            self.limits = {k: v for k, v in body.items() if k != "team_id"}
            return {}
        if path.startswith("/user/info"):
            if "portalr" not in self.users:
                raise refused(404, "no such user")
            return {}
        if path == "/user/new":
            self.users.add("portalr")
            return {}
        assert body is not None
        if path == "/key/delete":
            for alias in body["key_aliases"]:
                if alias in self.keys:
                    self.archive.append((alias, self.keys.pop(alias), self.meta.pop(alias)))
            return {}
        if body["key_alias"] in self.keys:
            raise refused(400, f"Key with alias '{body['key_alias']}' already exists.")
        key = body.get("key", "sk-made-by-the-proxy")
        self.keys[body["key_alias"]] = key
        self.meta[body["key_alias"]] = {
            "key_alias": body["key_alias"],
            "team_id": body.get("team_id"),
            "user_id": body.get("user_id"),
        }
        return {"key": key}


def test_a_prepared_key_is_registered_at_its_own_value_and_once() -> None:
    gateway = FakeGateway()
    said: list[str] = []
    tenant = _gateway.Tenant("home")
    assert _gateway.create_tenant(gateway, tenant, said.append, key="sk-prepared") == "sk-prepared"
    assert gateway.keys == {"home-default": "sk-prepared"}
    # Again: the proxy knows it, and nothing is asked of it but that.
    gateway.calls.clear()
    assert _gateway.create_tenant(gateway, tenant, said.append, key="sk-prepared") is None
    assert all(method == "GET" for method, _ in gateway.calls)
    assert any("registered already" in line for line in said)


def test_no_key_is_in_an_address_the_gateway_logs() -> None:
    gateway = FakeGateway()
    for _ in range(2):
        _gateway.create_tenant(gateway, _gateway.Tenant("home"), lambda _: None, key="sk-prepared")
        _gateway.provision(gateway, lambda _: None, key="sk-portal")
    assert gateway.calls
    assert not [path for _, path in gateway.calls if "sk-" in path or "prepared" in path]


def test_a_key_the_gateway_deleted_is_made_again_at_the_same_value() -> None:
    gateway = FakeGateway()
    tenant = _gateway.Tenant("home")
    _gateway.create_tenant(gateway, tenant, lambda _: None, key="sk-prepared")
    _gateway.provision(gateway, lambda _: None, key="sk-portal")
    gateway.call("POST", "/key/delete", {"key_aliases": ["home-default", "portal-spend-read"]})
    status = gateway.call("GET", "/key/info?key=" + hashlib.sha256(b"sk-prepared").hexdigest())
    assert status["info"]["status"] == "deleted", "the fake answers as the real gateway does: 200"
    assert (
        _gateway.create_tenant(gateway, tenant, lambda _: None, key="sk-prepared") == "sk-prepared"
    )
    assert _gateway.provision(gateway, lambda _: None, key="sk-portal") == "sk-portal"
    assert gateway.keys == {"home-default": "sk-prepared", "portal-spend-read": "sk-portal"}


def test_a_live_key_under_another_alias_team_or_user_is_not_the_one_wanted() -> None:
    gateway = FakeGateway()
    value = "sk-somewhere"
    gateway.keys["other"] = value
    gateway.meta["other"] = {"key_alias": "other", "team_id": "tenant-other", "user_id": "someone"}
    for alias, team, user in (
        ("home-default", None, None),
        ("other", "tenant-home", None),
        ("other", None, "portalr"),
    ):
        assert not _gateway.registered(gateway, value, alias=alias, team=team, user=user)
    assert _gateway.registered(gateway, value, alias="other", team="tenant-other", user="someone")
    assert not _gateway.registered(FakeAnswer(), value, alias="other", team=None, user=None)


class FakeAnswer(FakeGateway):
    """A proxy that answers 200 with something that is not a key's information."""

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        return ["not", "a", "key"]


def test_a_key_under_the_alias_at_another_value_is_replaced_by_the_prepared_one() -> None:
    gateway = FakeGateway()
    gateway.teams.add("tenant-home")
    gateway.keys["home-default"] = "sk-old"
    gateway.meta["home-default"] = {"key_alias": "home-default", "team_id": "tenant-home"}
    _gateway.create_tenant(gateway, _gateway.Tenant("home"), lambda _: None, key="sk-prepared")
    assert gateway.keys == {"home-default": "sk-prepared"}


def test_the_gateway_failing_to_say_whether_it_knows_a_key_stops_it() -> None:
    class Unwell(FakeGateway):
        def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
            if path.startswith("/key/info"):
                raise refused(500, "unwell")
            return super().call(method, path, body)

    with pytest.raises(SystemExit, match="reading a key: unwell"):
        _gateway.registered(Unwell(), "sk-x", alias="a", team=None, user=None)


def test_replacing_an_alias_that_cannot_be_deleted_stops_it() -> None:
    class Stuck(FakeGateway):
        def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
            if path == "/key/delete":
                raise refused(500, "stuck")
            return super().call(method, path, body)

    with pytest.raises(SystemExit, match="replacing key home-default: stuck"):
        _gateway.create_tenant(Stuck(), _gateway.Tenant("home"), lambda _: None, key="sk-p")


def test_a_key_that_is_not_in_the_proxy_yet_and_whose_alias_is_free_is_made() -> None:
    class NoAlias(FakeGateway):
        def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
            if path == "/key/delete":
                raise refused(404, "no such alias")
            return super().call(method, path, body)

    gateway = NoAlias()
    assert _gateway.create_tenant(gateway, _gateway.Tenant("home"), lambda _: None, key="sk-p")


def test_the_portal_key_is_prepared_the_same_way() -> None:
    gateway = FakeGateway()
    assert _gateway.provision(gateway, lambda _: None, key="sk-portal") == "sk-portal"
    assert gateway.keys == {"portal-spend-read": "sk-portal"}
    assert _gateway.provision(gateway, lambda _: None, key="sk-portal") is None
    gateway.keys["portal-spend-read"] = "sk-other"
    gateway.meta["portal-spend-read"] = {"key_alias": "portal-spend-read", "user_id": "portalr"}
    assert _gateway.provision(gateway, lambda _: None, key="sk-portal") == "sk-portal"
    assert gateway.keys == {"portal-spend-read": "sk-portal"}


def test_create_tenant_still_makes_a_key_the_proxy_chooses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    gateway = FakeGateway()
    monkeypatch.setattr(create_tenant, "Gateway", lambda *_: gateway)
    monkeypatch.setattr(create_tenant, "ROOT", tmp_path)
    (tmp_path / ".env").write_text("LITELLM_MASTER_KEY=sk-m\nLITELLM_PORT=4400\n")
    monkeypatch.setattr(
        create_tenant,
        "settings",
        lambda: {"LITELLM_MASTER_KEY": "sk-m", "LITELLM_PORT": "4400", "STACKR_BIND": "127.0.0.1"},
    )
    monkeypatch.setattr(sys, "argv", ["create-tenant", "acme", "--max-budget", "5", "--quiet"])
    assert create_tenant.main() == 0
    assert capsys.readouterr().out == "sk-made-by-the-proxy\n"
    assert gateway.team_bodies[0]["max_budget"] == 5.0
    # Run again: the key's alias is taken, and there is nothing to print.
    assert create_tenant.main() == 0
    assert capsys.readouterr().out == ""


# --- provision ------------------------------------------------------------------------------

ENV = {
    "LITELLM_MASTER_KEY": "sk-master",
    "LITELLM_API_KEY": "sk-app",
    "PORTAL_LITELLM_KEY": "sk-portal",
    "DATABASE_URL": "postgresql+asyncpg://lattice_app:pw@postgres:5432/lattice",
    "DATABASE_ADMIN_URL": "postgresql+asyncpg://postgres:admin@postgres:5432/postgres",
    "DATABASE_OWNER_URL": "postgresql+asyncpg://lattice_owner:owner-pw@postgres:5432/lattice",
    "PATH": os.environ.get("PATH", ""),
}


def fake_admin(tmp_path: Path, *, fails: bool = False) -> str:
    """A stand-in for `lattice-admin` that records the environment it was run with."""
    path = tmp_path / "lattice-admin"
    path.write_text(
        "#!/bin/sh\n"
        f'env > "{tmp_path}/seen-$1"\n'
        f'echo "$@" >> "{tmp_path}/args"\n'
        + ('echo "the database refused: InvalidPasswordError" >&2\nexit 1\n' if fails else "")
    )
    path.chmod(0o755)
    return str(path)


def test_provision_makes_the_role_and_registers_both_keys_and_leaves_the_master_with_the_gateway(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gateway = FakeGateway()
    assert provision.run(ENV, fake_admin(tmp_path), lambda url, key: gateway) == 0
    assert gateway.keys == {"home-default": "sk-app", "portal-spend-read": "sk-portal"}
    assert (tmp_path / "args").read_text() == (
        "db-owner --close auth --close litellm --close langfuse --close grafana --close umami\n"
        "db-roles\n"
    )
    for command in ("db-owner", "db-roles"):
        seen = (tmp_path / f"seen-{command}").read_text()
        assert "DATABASE_ADMIN_URL=" in seen
        assert "sk-master" not in seen
        assert "sk-app" not in seen
    # The roles are made in the application's own database, by the superuser as that.
    assert "DATABASE_ADMIN_URL=postgresql+asyncpg://postgres:admin@postgres:5432/lattice" in seen
    assert "DATABASE_OWNER_URL=" in (tmp_path / "seen-db-owner").read_text()
    assert "DATABASE_OWNER_URL" not in seen, "db-roles has no use for the owner's"
    said = capsys.readouterr().out
    assert "sk-" not in said
    assert "owner and the application's role are ready" in said


def test_provision_run_again_changes_nothing(tmp_path: Path) -> None:
    gateway = FakeGateway()
    admin = fake_admin(tmp_path)
    provision.run(ENV, admin, lambda url, key: gateway)
    before = dict(gateway.keys), set(gateway.teams)
    gateway.calls.clear()
    assert provision.run(ENV, admin, lambda url, key: gateway) == 0
    assert (dict(gateway.keys), set(gateway.teams)) == before
    assert not [call for call in gateway.calls if call[0] == "POST" and "/new" in call[1]]


def test_provision_allows_mock_replies_only_when_asked(tmp_path: Path) -> None:
    plain, asked = FakeGateway(), FakeGateway()
    provision.run(ENV, fake_admin(tmp_path), lambda url, key: plain)
    provision.run(
        ENV | {"PROVISION_ALLOW_MOCK_RESPONSES": "1"}, fake_admin(tmp_path), lambda u, k: asked
    )
    assert "allow_client_mock_response" not in plain.team_bodies[0]["metadata"]
    assert asked.team_bodies[0]["metadata"]["allow_client_mock_response"] is True


@pytest.mark.parametrize("missing", sorted(provision.REQUIRED))
def test_a_setting_that_setup_makes_and_is_missing_is_named(missing: str, tmp_path: Path) -> None:
    env = {name: value for name, value in ENV.items() if name != missing}
    with pytest.raises(SystemExit, match=f"{missing} isn't set: run `setup`"):
        provision.run(env, fake_admin(tmp_path), lambda url, key: FakeGateway())


def test_no_lattice_admin_or_a_refusing_database_or_a_bad_tenant_stops_it(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="lattice-admin isn't on the PATH"):
        provision.run(ENV, None, lambda url, key: FakeGateway())
    with pytest.raises(SystemExit, match="db-owner: the database refused"):
        provision.run(ENV, fake_admin(tmp_path, fails=True), lambda url, key: FakeGateway())
    with pytest.raises(SystemExit, match=r"LATTICE_TENANT in \.env must be"):
        provision.run(
            ENV | {"PROVISION_TENANT": "Bad Name"}, fake_admin(tmp_path), lambda u, k: FakeGateway()
        )


def test_main_reads_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    gateway = FakeGateway()
    made: list[tuple[str, str]] = []

    def make(url: str, key: str) -> FakeGateway:
        made.append((url, key))
        return gateway

    monkeypatch.setattr(provision, "Gateway", lambda url, key, script: make(url, key))
    monkeypatch.setattr(provision.shutil, "which", lambda name: fake_admin(tmp_path))
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    assert provision.main() == 0
    assert made == [("http://litellm:4000", "sk-master")]


# --- setup: every key, and the application's own file ---------------------------------------


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "lattice"
    assert setup.main(["--dir", str(path), "--stackr", str(STACKR)]) == 0
    return path


def run(folder: Path, *args: str) -> int:
    return int(setup.main(["--dir", str(folder), "--stackr", str(STACKR), *args]))


def test_setup_makes_the_applications_keys_and_gives_it_a_file_of_its_own(folder: Path) -> None:
    env = _env.read_env(folder / ".env")
    own = _env.read_env(folder / "app.env")
    assert env["LATTICE_GATEWAY_KEY"].startswith("sk-")
    assert env["LATTICE_PORTAL_KEY"].startswith("sk-")
    assert env["LATTICE_GATEWAY_KEY"] != env["LATTICE_PORTAL_KEY"]
    assert own["LITELLM_API_KEY"] == env["LATTICE_GATEWAY_KEY"]
    assert own["PORTAL_LITELLM_KEY"] == env["LATTICE_PORTAL_KEY"]
    assert stat.S_IMODE((folder / "app.env").stat().st_mode) == 0o600
    # The role's password is the one setup made, in the URL Compose gives the application.
    assert f":{env['LATTICE_DB_PASSWORD']}@postgres" in env["STACK_DATABASE_URL"]
    assert env["SETUP_USER"] == f"{os.getuid()}:{os.getgid()}"


def test_the_gateways_master_key_and_the_stacks_secrets_are_not_in_the_applications_file(
    folder: Path,
) -> None:
    env = _env.read_env(folder / ".env")
    text = (folder / "app.env").read_text()
    for name in (
        "LITELLM_MASTER_KEY",
        "LITELLM_SALT_KEY",
        "POSTGRES_ADMIN_PASSWORD",
        "REDIS_PASSWORD",
    ):
        assert env[name] not in text, name
    assert "LITELLM_MASTER_KEY" not in text


def test_setup_again_keeps_the_keys_and_what_a_person_added_to_the_applications_file(
    folder: Path,
) -> None:
    before = (folder / ".env").read_text()
    with (folder / "app.env").open("a") as out:
        out.write("PORTAL_BRAND_DIR=brand/mine\n")
    assert run(folder) == 0
    assert (folder / ".env").read_text() == before
    kept = _env.read_env(folder / "app.env")
    assert kept["PORTAL_BRAND_DIR"] == "brand/mine"
    assert kept["LITELLM_API_KEY"] == _env.read_env(folder / ".env")["LATTICE_GATEWAY_KEY"]
    assert (folder / "app.env").read_text().count("LITELLM_API_KEY=") == 1


def test_a_part_that_is_added_is_read_by_the_application(folder: Path) -> None:
    assert "PORTAL_ANALYTICS_PASSWORD" not in _env.read_env(folder / "app.env")
    assert run(folder, "add", "analytics", "model-traces") == 0
    own = _env.read_env(folder / "app.env")
    env = _env.read_env(folder / ".env")
    assert own["PORTAL_ANALYTICS_PASSWORD"] == env["CLICKHOUSE_ANALYTICS_PASSWORD"]
    assert own["PORTAL_LANGFUSE_PROJECT"] == env["LANGFUSE_INIT_PROJECT_ID"]
    assert run(folder, "remove", "analytics", "model-traces") == 0
    assert "PORTAL_ANALYTICS_PASSWORD" not in _env.read_env(folder / "app.env")


def test_the_image_setup_runs_in_is_the_one_compose_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LATTICE_IMAGE", "lattice:local")
    path = tmp_path / "lattice"
    assert run(path) == 0
    assert _env.read_env(path / ".env")["LATTICE_IMAGE"] == "lattice:local"
    # The image names itself on every run (it is baked in), so `docker compose run setup` of the
    # same image says the same; an image that doesn't, a release's, empties it, and an upgrade
    # starts that release and not the build the folder was first made with.
    assert run(path, "add", "vikunja") == 0
    assert _env.read_env(path / ".env")["LATTICE_IMAGE"] == "lattice:local"
    monkeypatch.delenv("LATTICE_IMAGE")
    assert run(path) == 0
    assert _env.read_env(path / ".env")["LATTICE_IMAGE"] == ""


def test_a_value_compose_would_read_as_a_variable_is_refused(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(_setup.KEYS, "LITELLM_API_KEY", "LATTICE_GATEWAY_KEY")
    env = _env.read_env(folder / ".env")
    text = (folder / ".env").read_text().replace(env["LATTICE_GATEWAY_KEY"], "sk-$oops")
    (folder / ".env").write_text(text)
    assert run(folder) == 2
    assert "LITELLM_API_KEY has `$`" in capsys.readouterr().err


def test_check_wants_the_applications_file_and_for_its_owner_alone(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(folder, "check") == 0
    assert "app.env is yours alone" in capsys.readouterr().out
    (folder / "app.env").chmod(0o644)
    assert run(folder, "check") == 1
    assert "app.env holds keys" in capsys.readouterr().err
    (folder / "app.env").unlink()
    assert run(folder, "check") == 1
    assert "app.env is missing" in capsys.readouterr().err


def test_the_gateways_master_key_goes_to_provision_and_not_to_the_application() -> None:
    compose = _published.generate(STACKR).compose["services"]
    assert "LITELLM_MASTER_KEY" in compose["provision"]["environment"]
    for name, service in compose.items():
        if name in {"provision", "litellm", "db-init", "langfuse-web", "langfuse-worker"}:
            continue
        assert "LITELLM_MASTER_KEY" not in json.dumps(service.get("environment", {})), name
    assert "env_file" in compose["app"]


def test_setup_has_a_service_that_runs_it_as_the_one_who_ran_it_and_never_gets_dockers_socket() -> (
    None
):
    service = _published.generate(STACKR).compose["services"]["setup"]
    assert service["profiles"] == ["setup"]
    assert service["entrypoint"] == ["setup"]
    assert service["user"] == "${SETUP_USER:?" + _published.NOT_SET_UP + "}"
    assert service["network_mode"] == "none"
    assert service["volumes"] == ["./:/setup"]
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    text = json.dumps(service)
    assert "docker.sock" not in text
    assert "privileged" not in text


def test_a_compose_file_whose_every_service_runs_lattice_names_one_image() -> None:
    compose = _published.generate(STACKR).compose["services"]
    images = {compose[name]["image"] for name in ("app", "provision", "setup", "admin")}
    assert images == {_published.lattice_image(_published.stackr_version(STACKR))}


def test_the_help_of_the_commands_names_what_they_are(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "provision")],
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"]},
        check=False,
    )
    assert done.returncode != 0
    assert "isn't set: run `setup`" in done.stderr


# --- who gets which secret ------------------------------------------------------------------

SECRET = re.compile(r"KEY|PASSWORD|SECRET|SALT|TOKEN|DATABASE(_ADMIN|_OWNER)?_URL|REDIS_URL|PASS$")
"""The names of settings that hold a secret, or a URL with one in it."""

OWN_KEYS = [
    "AUTH_SERVICE_ROLE_KEY",
    "DATABASE_ADMIN_URL",
    "DATABASE_URL",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "LITELLM_API_KEY",
    "PORTAL_ANALYTICS_KEY",
    "PORTAL_LITELLM_KEY",
    "PORTAL_SUPABASE_KEY",
]
"""What the application, and `admin` (its own command, with the same files), are given."""

SECRETS_OF = {
    "app": OWN_KEYS,
    "admin": OWN_KEYS,
    "provision": [
        "DATABASE_ADMIN_URL",
        "DATABASE_OWNER_URL",
        "DATABASE_URL",
        "LITELLM_API_KEY",
        "LITELLM_MASTER_KEY",
        "PORTAL_LITELLM_KEY",
    ],
    "setup": [],
}
"""The secrets each of lattice's own services gets in the written file, by name. A change here is
a change of who can read what: ADR-0056 says it, so it is written there when this changes."""


def secrets_given(folder: Path, service: dict[str, Any]) -> list[str]:
    """The names of the secrets a service is given, by its `environment` and its `env_file`s."""
    environment = service.get("environment") or {}
    names = set(environment)
    given = service.get("env_file") or []
    for entry in [given] if isinstance(given, str) else given:
        names |= set(_env.read_env(folder / (entry["path"] if isinstance(entry, dict) else entry)))
    return sorted(name for name in names if SECRET.search(name))


def test_each_of_lattices_services_gets_the_secrets_the_record_says(folder: Path) -> None:
    services = yaml.safe_load((folder / "compose.yaml").read_text())["services"]
    assert {name: secrets_given(folder, services[name]) for name in SECRETS_OF} == SECRETS_OF


def test_only_these_get_the_gateways_master_key_and_the_databases_owner(folder: Path) -> None:
    services = yaml.safe_load((folder / "compose.yaml").read_text())["services"]
    given = {name: secrets_given(folder, service) for name, service in services.items()}
    assert {n for n, names in given.items() if "LITELLM_MASTER_KEY" in names} == {
        "litellm",
        "provision",
    }
    superuser = {
        name
        for name, service in services.items()
        if "STACK_DATABASE_SUPERUSER_URL" in json.dumps(service)
    }
    assert superuser == {"provision"}, "no one else is given the PostgreSQL superuser's URL"
    assert "SUPERUSER" not in (folder / "config" / "app" / "stackr.env").read_text()
    assert {n for n, names in given.items() if "DATABASE_ADMIN_URL" in names} == {
        "app",
        "admin",
        "provision",
    }


# --- the budget -----------------------------------------------------------------------------


def test_the_application_has_no_limit_on_what_it_may_spend_unless_one_is_set(
    tmp_path: Path,
) -> None:
    gateway = FakeGateway()
    provision.run(ENV, fake_admin(tmp_path), lambda url, key: gateway)
    assert "max_budget" not in gateway.team_bodies[0]
    assert "budget_duration" not in gateway.team_bodies[0]


def test_a_limit_is_made_with_the_team_and_changed_only_when_it_changes(tmp_path: Path) -> None:
    gateway = FakeGateway()
    admin = fake_admin(tmp_path)
    provision.run(
        ENV | {"LATTICE_BUDGET": "", "PROVISION_BUDGET": "25"}, admin, lambda u, k: gateway
    )
    assert gateway.team_bodies[0]["max_budget"] == 25.0
    assert gateway.team_bodies[0]["budget_duration"] == "30d"
    # Again, the same: nothing is set, since setting restarts the period.
    provision.run(ENV | {"PROVISION_BUDGET": "25"}, admin, lambda u, k: gateway)
    assert gateway.updates == []
    # Another amount, then none.
    provision.run(ENV | {"PROVISION_BUDGET": "40"}, admin, lambda u, k: gateway)
    assert gateway.updates == [
        {"team_id": "tenant-home", "max_budget": 40.0, "budget_duration": "30d"}
    ]
    provision.run(ENV | {"PROVISION_BUDGET": ""}, admin, lambda u, k: gateway)
    assert gateway.updates[-1] == {"team_id": "tenant-home", "max_budget": None}
    provision.run(ENV | {"PROVISION_BUDGET": ""}, admin, lambda u, k: gateway)
    assert len(gateway.updates) == 2


def test_a_budget_that_is_not_a_sum_of_dollars_is_refused(tmp_path: Path) -> None:
    for bad, said in (("ten", "dollars for 30 days"), ("-1", "less than 0")):
        with pytest.raises(SystemExit, match=said):
            provision.run(
                ENV | {"PROVISION_BUDGET": bad}, fake_admin(tmp_path), lambda u, k: FakeGateway()
            )


def test_the_budget_is_a_line_setup_writes_and_keeps(folder: Path) -> None:
    assert _env.read_env(folder / ".env")["LATTICE_BUDGET"] == ""
    text = (folder / ".env").read_text().replace("LATTICE_BUDGET=\n", "LATTICE_BUDGET=5\n")
    (folder / ".env").write_text(text)
    assert run(folder) == 0
    assert _env.read_env(folder / ".env")["LATTICE_BUDGET"] == "5"
    service = _published.generate(STACKR).compose["services"]["provision"]
    assert service["environment"]["PROVISION_BUDGET"] == "${LATTICE_BUDGET:-}"


def test_a_failing_budget_update_is_the_gateways_message(tmp_path: Path) -> None:
    class Refusing(FakeGateway):
        def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
            if path == "/team/update":
                raise refused(500, "no way")
            return super().call(method, path, body)

    gateway = Refusing()
    admin = fake_admin(tmp_path)
    provision.run(ENV, admin, lambda u, k: gateway)
    with pytest.raises(SystemExit, match="updating the budget: no way"):
        provision.run(ENV | {"PROVISION_BUDGET": "3"}, admin, lambda u, k: gateway)


def test_setup_says_where_the_portal_is_and_how_to_be_the_first_person_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "lattice"
    assert run(path) == 0
    said = capsys.readouterr().out
    assert "docker compose run --rm admin first-run YOU@EXAMPLE.COM" in said
    assert "sign in at http://127.0.0.1:8800/portalr/app/" in said
    (path / ".env").write_text((path / ".env").read_text() + "APP_PORT=9000\nAPP_BIND=0.0.0.0\n")
    assert run(path) == 0
    assert "http://127.0.0.1:9000/portalr/app/" in capsys.readouterr().out, (
        "0.0.0.0 can't be opened"
    )
    (path / ".env").write_text((path / ".env").read_text() + "APP_BIND=192.168.1.5\n")
    assert run(path) == 0
    assert "http://192.168.1.5:9000/portalr/app/" in capsys.readouterr().out


GUIDE = Path(__file__).parent.parent / "docs" / "stackr" / "guides" / "install.md"


def test_every_setting_the_guide_has_a_person_write_is_one_the_written_env_has(
    folder: Path,
) -> None:
    text = GUIDE.read_text()
    written = _env.read_env(folder / ".env")
    lines = [
        line for block in re.findall(r"```env\n(.*?)```", text, re.S) for line in block.splitlines()
    ]
    assert len(lines) >= 8
    names = {line.split("=", 1)[0] for line in lines}
    assert names <= set(written), names - set(written)
    assert "LATTICE_BUDGET" in text
    assert "LATTICE_BUDGET" in written
    compose = _published.generate(STACKR).compose["services"]["litellm"]
    assert "host.docker.internal:host-gateway" in compose["extra_hosts"]
    for name in names:
        assert name in json.dumps(compose), f"{name}: the gateway reads it"
    assert "--network none" in text


def test_one_setting_names_the_tenant_the_gateway_team_and_first_run_make(folder: Path) -> None:
    services = yaml.safe_load((folder / "compose.yaml").read_text())["services"]
    assert services["provision"]["environment"]["PROVISION_TENANT"] == "${LATTICE_TENANT:-home}"
    assert services["admin"]["environment"]["DEFAULT_TENANT"] == "${LATTICE_TENANT:-home}"
    assert _env.read_env(folder / ".env")["LATTICE_TENANT"] == "home"


def test_the_application_runs_with_the_limits_the_record_says(folder: Path) -> None:
    app = yaml.safe_load((folder / "compose.yaml").read_text())["services"]["app"]
    assert app["read_only"] is True
    assert app["cap_drop"] == ["ALL"]
    assert app["security_opt"] == ["no-new-privileges:true"]
    assert app["pids_limit"] == 256
    assert app["mem_limit"] == app["memswap_limit"]
    assert any(entry.startswith("/tmp") for entry in app["tmpfs"])
    assert "privileged" not in app


def test_only_the_databases_the_stack_makes_are_closed_to_the_owner() -> None:
    made = set(
        re.findall(
            r"CREATE DATABASE (\w+) OWNER",
            (STACKR / "deploy/postgres/init.sql").read_text()
            + (STACKR / "deploy/postgres/umami.sql").read_text(),
        )
    )
    assert set(provision.STACK_DATABASES) <= made, "each is one `db-init` makes"
    assert "lattice" not in provision.STACK_DATABASES


@pytest.mark.parametrize(
    "words",
    [
        "docker run --rm --pull always --network none",
        "Open the portal at <http://127.0.0.1:8800/portalr/app/>",
        "set `APP_BIND` in `.env`",
        "docker compose restart app`, which closes any page they still have open",
        "six hex digits",
        "adding the line if it isn't there",
        "copy the old folder's `.env` and `app.env` (both",
    ],
)
def test_the_guide_says_what_the_review_found_it_lacked(words: str) -> None:
    assert words in GUIDE.read_text()


def test_the_guide_no_longer_says_to_copy_the_old_project_name_into_a_new_folder() -> None:
    assert "copy the old `COMPOSE_PROJECT_NAME`" not in GUIDE.read_text()
    assert "six digits" not in GUIDE.read_text()


def test_on_gotrue_alone_the_portals_invitations_go_to_its_root_not_the_gateway() -> None:
    alone = _wiring.values_of("lattice", {}, STACK, _wiring.Flags())
    assert alone["STACK_PORTAL_AUTH_URL"] == "http://gotrue:9999"
    assert alone["STACK_PORTAL_AUTH_PREFIX"] == "/", "the root: an empty value counts as unset"
    local = _wiring.values_of(
        "lattice", {}, STACK | {"STACKR_DATABASE": "supabase"}, _wiring.Flags()
    )
    assert local["STACK_PORTAL_AUTH_URL"] == local["STACK_PORTAL_AUTH_PREFIX"] == ""


def test_an_address_a_person_gave_the_portal_is_kept_with_its_prefix() -> None:
    mine = {
        "STACK_PORTAL_AUTH_URL": "https://auth.example.com",
        "STACK_PORTAL_AUTH_PREFIX": "/v1",
    }
    for adapter in ("postgres", "supabase"):
        values = _wiring.values_of(
            "lattice", mine, STACK | {"STACKR_DATABASE": adapter}, _wiring.Flags()
        )
        assert values["STACK_PORTAL_AUTH_URL"] == "https://auth.example.com", adapter
        assert values["STACK_PORTAL_AUTH_PREFIX"] == "/v1", adapter
    bare = {"STACK_PORTAL_AUTH_URL": "https://auth.example.com"}
    kept = _wiring.values_of("lattice", bare, STACK, _wiring.Flags())
    assert kept["STACK_PORTAL_AUTH_PREFIX"] == "", "none given: the application's default"


def test_the_gotrue_address_this_wrote_is_emptied_on_local_supabase() -> None:
    wrote = _wiring.values_of("lattice", {}, STACK, _wiring.Flags())
    again = _wiring.values_of(
        "lattice",
        {name: value for name, value in wrote.items() if name.startswith("STACK_PORTAL_")},
        STACK | {"STACKR_DATABASE": "supabase"},
        _wiring.Flags(),
    )
    assert again["STACK_PORTAL_AUTH_URL"] == again["STACK_PORTAL_AUTH_PREFIX"] == ""


def test_stackr_env_defaults_the_prefix_to_the_gateways_and_an_empty_one_too() -> None:
    line = next(
        line
        for line in (STACKR / "template/stackr.env").read_text().splitlines()
        if line.startswith("PORTAL_AUTH_PREFIX=")
    )
    assert line == "PORTAL_AUTH_PREFIX=${STACK_PORTAL_AUTH_PREFIX:-/auth/v1}"


def test_the_mail_settings_the_guide_has_a_person_write_are_the_ones_gotrue_reads() -> None:
    text = GUIDE.read_text()
    block = re.search(r"```bash\n(AUTH_SMTP_HOST=.*?)```", text, re.S)
    assert block is not None
    names = {line.split("=", 1)[0] for line in block.group(1).splitlines()}
    assert names == {f"AUTH_SMTP_{each}" for each in ("HOST", "PORT", "USER", "PASSWORD", "SENDER")}
    gotrue = json.dumps(_published.generate(STACKR).compose["services"]["gotrue"])
    for name in names:
        assert name in gotrue, f"{name}: the sign-in service reads it"


def test_the_guide_no_longer_says_it_waits_for_a_release() -> None:
    """stackr v0.22.0 is released with the installer, and its image can be pulled."""
    text = GUIDE.read_text()
    assert "not in a release yet" not in text
    assert "Works from the next release" not in text
