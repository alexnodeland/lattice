"""stackr's `setup` (scripts/setup, _setup.py) and the code it shares with `setup-env`
(_setup_env.py): the published Compose file's folder, and adding, removing and checking parts."""

import importlib
import importlib.machinery
import importlib.util
import os
import re
import runpy
import stat
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

STACKR = Path(__file__).parent.parent / "packages" / "stackr"
SCRIPTS = STACKR / "scripts"
sys.path.insert(0, str(SCRIPTS))

_setup = importlib.import_module("_setup")
_setup_env = importlib.import_module("_setup_env")
_published = importlib.import_module("_published")
_env = importlib.import_module("_env")


def command(name: str) -> ModuleType:
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(SCRIPTS / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


setup = command("setup")
setup_env = command("setup-env")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "lattice"
    assert setup.main(["--dir", str(path), "--stackr", str(STACKR)]) == 0
    return path


def run(folder: Path, *args: str) -> int:
    return int(setup.main(["--dir", str(folder), "--stackr", str(STACKR), *args]))


def env_of(folder: Path) -> dict[str, str]:
    return _env.read_env(folder / ".env")


# --- writing the folder ---------------------------------------------------------------------


def test_setup_writes_the_file_its_config_and_an_env_only_its_owner_reads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = os.umask(0o077)
    try:
        path = tmp_path / "lattice"
        assert run(path) == 0
    finally:
        os.umask(old)
    assert stat.S_IMODE((path / ".env").stat().st_mode) == 0o600
    assert (path / ".env").stat().st_uid == os.getuid()
    assert stat.S_IMODE((path / "compose.yaml").stat().st_mode) == 0o644
    assert stat.S_IMODE((path / "config").stat().st_mode) == 0o755
    assert (path / "config" / "otel-collector" / "config.yaml").stat().st_mode & 0o004
    said = capsys.readouterr().out
    assert "made" in said
    assert "parts on: none" in said


def test_every_setting_the_file_requires_has_a_value_in_the_env(folder: Path) -> None:
    compose = _published.generate(STACKR).compose
    env = env_of(folder)
    assert all(env[name] for name in _published.required(compose))
    assert env["COMPOSE_PROFILES"] == ""
    assert env["STACKR_DATABASE"] == "postgres"
    assert env["STACKR_GATEWAY_TELEMETRY"] == "false"
    assert env["STACKR_TRACES_EXPORTERS"] == "[otlp_grpc/tempo]"


def test_setup_again_keeps_every_secret_and_writes_the_file_anew(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = (folder / ".env").read_text()
    (folder / "compose.yaml").write_text(_published.COMPOSE_HEADER + "\nedited: true\n")
    assert run(folder) == 0
    assert (folder / ".env").read_text() == before
    assert (folder / "compose.yaml").read_text() == _published.generate(STACKR).render()
    assert "kept" in capsys.readouterr().out


def test_setup_again_keeps_the_parts_that_are_on(folder: Path) -> None:
    assert run(folder, "add", "monitoring") == 0
    assert run(folder) == 0
    assert env_of(folder)["COMPOSE_PROFILES"] == "monitoring"


def test_a_secret_added_to_the_example_since_is_made_and_the_others_kept(
    folder: Path, tmp_path: Path
) -> None:
    example = tmp_path / "stackr"
    (example / "scripts").mkdir(parents=True)
    kept = env_of(folder)
    result = _setup_env.resolve(
        (STACKR / ".env.example").read_text() + "NEW_SECRET=generate:hex\n", kept
    )
    assert result.added == ["NEW_SECRET"]
    assert result.generated == ["NEW_SECRET"]
    assert "NEW_SECRET" not in kept


# --- add, remove and list -------------------------------------------------------------------


def test_add_writes_the_part_into_the_profiles_and_what_follows_from_it(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    secrets_before = {k: v for k, v in env_of(folder).items() if k.endswith("PASSWORD")}
    assert run(folder, "add", "monitoring", "model-traces") == 0
    env = env_of(folder)
    assert env["COMPOSE_PROFILES"] == "monitoring,model-traces"
    assert env["STACKR_GATEWAY_TELEMETRY"] == "true"
    assert env["STACKR_TRACES_EXPORTERS"] == "[otlp_grpc/tempo, otlp_http/langfuse]"
    assert {k: env[k] for k in secrets_before} == secrets_before
    assert stat.S_IMODE((folder / ".env").stat().st_mode) == 0o600
    said = capsys.readouterr().out
    assert "added monitoring, model-traces" in said
    assert _setup.GATEWAY_RESTART in said


def test_add_twice_is_harmless(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(folder, "add", "vikunja")
    once = (folder / ".env").read_text()
    capsys.readouterr()
    assert run(folder, "add", "vikunja") == 0
    assert (folder / ".env").read_text() == once
    assert "already on: vikunja" in capsys.readouterr().out


def test_an_apps_name_means_its_part_which_cannot_be_added_yet(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(folder, "add", "freecad") == 2
    error = capsys.readouterr().err
    assert "cad, the part freecad is in, can't be added yet" in error
    assert "#1624" in error
    assert run(folder, "add", "blender") == 2
    assert "blender can't be added yet" in capsys.readouterr().err
    assert env_of(folder)["COMPOSE_PROFILES"] == ""


def test_an_unknown_part_names_the_nearest_and_lists_them_all(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(folder, "add", "monitorin") == 2
    error = capsys.readouterr().err
    assert "Did you mean monitoring?" in error
    assert "The parts are: monitoring, model-traces, analytics" in error
    assert run(folder, "add", "zzzzzz") == 2
    assert "Did you mean" not in capsys.readouterr().err


def test_a_part_and_an_app_of_it_asked_together_are_one_part(folder: Path) -> None:
    parts = _setup.parts_named(["office", "WordCraft", "gridcraft"])
    assert [part.name for part in parts] == ["office"]


def test_remove_turns_the_part_off_keeps_its_data_and_says_how_to_stop_it(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, "add", "vikunja", "monitoring")
    capsys.readouterr()
    assert run(folder, "remove", "vikunja") == 0
    said = capsys.readouterr().out
    assert env_of(folder)["COMPOSE_PROFILES"] == "monitoring"
    assert "its data stays in its volumes" in said
    assert _setup.GATEWAY_RESTART not in said
    assert "to stop its containers: docker compose stop vikunja-db vikunja-files vikunja\n" in said
    assert "docker volume" not in said
    assert "--volumes" not in said


def test_remove_of_monitoring_says_the_gateway_restarts(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, "add", "monitoring")
    capsys.readouterr()
    assert run(folder, "remove", "monitoring") == 0
    assert _setup.GATEWAY_RESTART in capsys.readouterr().out


def test_remove_does_not_stop_what_another_part_still_uses(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, "add", "model-traces", "analytics")
    capsys.readouterr()
    assert run(folder, "remove", "analytics") == 0
    said = capsys.readouterr().out
    stop = next(line for line in said.splitlines() if "docker compose stop" in line)
    assert "clickhouse " not in stop + " "
    assert "clickhouse-init" in stop
    assert "umami" in stop
    assert "still running, for the parts that are left: clickhouse" in said


def test_remove_of_a_part_that_is_not_on_changes_nothing(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = (folder / ".env").read_text()
    assert run(folder, "remove", "plane") == 0
    assert (folder / ".env").read_text() == before
    assert "not on: plane" in capsys.readouterr().out


def test_add_and_remove_need_a_folder_setup_made(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(tmp_path, "add", "plane") == 2
    assert "run setup there first" in capsys.readouterr().err
    assert run(tmp_path, "remove", "plane") == 2


def test_list_names_every_part_whether_it_is_on_and_why_one_cannot_be(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, "add", "plane")
    capsys.readouterr()
    assert run(folder, "list") == 0
    said = capsys.readouterr().out
    assert "always on: PostgreSQL, GoTrue, Valkey, LiteLLM" in said
    assert "  on  plane" in said
    assert "  off monitoring" in said
    assert "[wordcraft, gridcraft, deckcraft, pdfcraft]" in said
    assert "(their images aren't published yet (#1624))" in said
    for part in _published.PARTS:
        assert part.name in said


def test_list_without_a_folder_shows_every_part_off(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(tmp_path, "list") == 0
    assert "  on " not in capsys.readouterr().out


def test_the_profiles_an_env_names_are_listed_in_the_parts_order_with_strangers_last() -> None:
    assert _setup.profiles_on({"COMPOSE_PROFILES": "plane, monitoring,,zzz"}) == [
        "monitoring",
        "plane",
        "zzz",
    ]
    assert _setup.profiles_on({}) == []


def test_the_traces_go_to_langfuse_the_way_the_makefile_sends_them() -> None:
    makefile = (STACKR / "Makefile").read_text()
    for exporter in _setup.EXPORTERS:
        assert exporter in makefile
    assert "[otlp_grpc/tempo$(if $(filter langfuse" in makefile


# --- check ----------------------------------------------------------------------------------


def test_check_of_a_folder_setup_made_says_each_thing_is_right(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(folder, "check") == 0
    said = capsys.readouterr().out
    assert ".env is yours alone (0600)" in said
    assert "every secret is made" in said
    assert "compose.yaml is what setup writes" in said
    assert "config/ is there, and any container can read it" in said


def test_check_finds_an_env_others_can_read(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / ".env").chmod(0o644)
    assert run(folder, "check") == 1
    assert "it holds secrets, chmod 600" in capsys.readouterr().err


def test_check_finds_an_env_that_is_someone_elses(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "getuid", lambda: os.stat(folder / ".env").st_uid + 1)
    assert run(folder, "check") == 1
    assert ".env belongs to another user" in capsys.readouterr().err


def test_check_finds_a_missing_env(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(tmp_path, "check") == 1
    assert ".env is missing: run setup" in capsys.readouterr().err


def test_check_finds_a_secret_with_no_value_and_a_part_that_is_not_one(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = (folder / ".env").read_text()
    text = text.replace("REDIS_PASSWORD=", "REDIS_PASSWORD=\n#", 1)
    text = text.replace("COMPOSE_PROFILES=", "COMPOSE_PROFILES=zzz,office", 1)
    (folder / ".env").write_text(text)
    (folder / ".env").chmod(0o600)
    assert run(folder, "check") == 1
    error = capsys.readouterr().err
    assert "no value for REDIS_PASSWORD" in error
    assert "COMPOSE_PROFILES names zzz, which are not parts" in error
    assert "office can't be on yet" in error


def test_check_finds_a_compose_file_that_is_not_what_setup_writes_or_is_gone(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / "compose.yaml").write_text("services: {}\n")
    assert run(folder, "check") == 1
    assert "compose.yaml is not what setup writes" in capsys.readouterr().err
    (folder / "compose.yaml").unlink()
    assert run(folder, "check") == 1
    assert "compose.yaml is missing" in capsys.readouterr().err


def test_check_finds_config_a_container_of_another_user_could_not_read(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / "config" / "prometheus" / "prometheus.yml").chmod(0o600)
    (folder / "config" / "loki" / "loki.yaml").unlink()
    (folder / "config" / "grafana" / "dashboards" / "stackr").chmod(0o700)
    assert run(folder, "check") == 1
    error = capsys.readouterr().err
    assert "config/prometheus/prometheus.yml" in error
    assert "config/loki/loki.yaml" in error
    assert "config/grafana/dashboards/stackr" in error


def test_check_never_asks_docker_anything(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("setup ran a program")

    for name in ("run", "Popen", "check_output", "check_call", "call"):
        monkeypatch.setattr(subprocess, name, refuse)
    monkeypatch.setattr(os, "system", refuse)
    for args in (
        ["add", "plane"],
        ["remove", "plane"],
        ["check"],
        ["list"],
        [],
    ):
        run(folder, *args)


# --- the code setup shares with setup-env ---------------------------------------------------


def test_the_env_is_written_all_or_nothing_for_its_owner_alone(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    _setup_env.write_private(path, "A=1\n")
    assert path.read_text() == "A=1\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    _setup_env.write_private(path, "A=2\n")
    assert path.read_text() == "A=2\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not list(tmp_path.glob(".*.new"))


def test_an_interrupted_write_leaves_the_old_env_whole_and_no_other_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / ".env"
    path.write_text("A=1\n")

    def interrupted(source: object, target: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _setup_env.write_private(path, "A=2\nB=" + "x" * 100_000 + "\n")
    assert path.read_text() == "A=1\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == [".env"]


def test_the_temporary_file_is_private_from_the_moment_it_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    modes: list[int] = []
    real = os.replace

    def look(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        modes.append(stat.S_IMODE(Path(source).stat().st_mode))
        real(source, target)

    old = os.umask(0)
    try:
        monkeypatch.setattr(os, "replace", look)
        _setup_env.write_private(tmp_path / ".env", "A=1\n")
    finally:
        os.umask(old)
    assert modes == [0o600]


def test_an_env_that_is_a_link_stays_one_and_its_target_is_written(tmp_path: Path) -> None:
    target = tmp_path / "real.env"
    target.write_text("A=1\n")
    link = tmp_path / ".env"
    link.symlink_to(target)
    _setup_env.write_private(link, "A=2\n")
    assert link.is_symlink()
    assert target.read_text() == "A=2\n"


def test_each_generator_makes_what_it_says_and_an_unknown_one_stops() -> None:
    values = {"KEYS": _setup_env.generate("generate:auth-keys", {})}
    assert _setup_env.generate("generate:hex", {}) != _setup_env.generate("generate:hex", {})
    assert len(_setup_env.generate("generate:hex", {})) == 64
    assert _setup_env.generate("generate:token:sk-", {}).startswith("sk-")
    assert _setup_env.generate("generate:uuid:pk-", {}).startswith("pk-")
    assert _setup_env.generate("generate:auth-service-role:KEYS", values).count(".") == 2
    with pytest.raises(SystemExit, match="needs MISSING earlier"):
        _setup_env.generate("generate:auth-service-role:MISSING", {})
    with pytest.raises(SystemExit, match="unknown generator"):
        _setup_env.generate("generate:nothing", {})


def test_a_derived_value_follows_its_keys_and_an_unknown_one_stops() -> None:
    assert _setup_env.derive("basic-auth:U:P", {"U": "a", "P": "b"}) == "YTpi"
    with pytest.raises(SystemExit, match="needs P earlier"):
        _setup_env.derive("basic-auth:U:P", {"U": "a"})
    with pytest.raises(SystemExit, match="unknown derivation"):
        _setup_env.derive("other:U:P", {})


def test_a_service_role_key_signed_by_a_key_set_that_is_gone_is_made_again() -> None:
    first = _setup_env.generate("generate:auth-keys", {})
    key = _setup_env.generate("generate:auth-service-role:K", {"K": first})
    spec = "generate:auth-service-role:K"
    assert not _setup_env.stale(spec, key, {"K": first})
    assert _setup_env.stale(spec, key, {"K": _setup_env.generate("generate:auth-keys", {})})
    assert not _setup_env.stale("generate:hex", "anything", {})


def test_resolve_keeps_keys_the_example_lacks_at_the_end() -> None:
    result = _setup_env.resolve("A=generate:hex\n# note\nB=plain\n", {"A": "kept", "Z": "mine"})
    assert result.lines == [
        "A=kept",
        "# note",
        "B=plain",
        "",
        _setup_env.LOCAL_HEADER,
        "Z=mine",
    ]
    assert result.added == ["B"]
    assert result.generated == []
    assert result.text.endswith("Z=mine\n")


def test_setup_env_still_makes_the_env_from_the_example_and_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    example = tmp_path / ".env.example"
    example.write_text("S=generate:hex\nP=1\n")
    path = tmp_path / ".env"
    argv = ["setup-env", "--example", str(example), "--env-file", str(path)]
    monkeypatch.setattr(sys, "argv", argv)
    assert setup_env.main() == 0
    first = path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "created" in capsys.readouterr().err
    example.write_text("S=generate:hex\nP=1\nQ=2\n")
    assert setup_env.main() == 0
    assert path.read_text().startswith(first.rstrip())
    assert "added: Q" in capsys.readouterr().err


def test_remove_says_no_command_when_every_service_of_the_part_is_still_wanted(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, "add", "plane")
    capsys.readouterr()
    monkeypatch.setattr(_setup, "stops", lambda compose, before, after: [])
    assert run(folder, "remove", "plane") == 0
    assert "docker compose stop" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "arguments"),
    [("setup", ["list"]), ("setup-env", [])],
)
def test_each_command_runs_as_a_program(
    name: str,
    arguments: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    example = tmp_path / ".env.example"
    example.write_text("S=generate:hex\n")
    if name == "setup-env":
        arguments = ["--example", str(example), "--env-file", str(tmp_path / ".env")]
    monkeypatch.setattr(sys, "argv", [name, *arguments])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPTS / name), run_name="__main__")
    assert stopped.value.code == 0
    assert capsys.readouterr()


def test_every_crafting_app_the_template_pins_is_in_a_part_or_is_one() -> None:
    crafts = yaml.safe_load((STACKR / "copier.yml").read_text())["crafts"]["default"]
    parts = {part.name for part in _published.PARTS}
    assert set(crafts) <= set(_published.APPS) | parts
    assert set(_published.APPS.values()) <= parts


# --- a folder that holds someone else's files, and a user who isn't its owner ------------------


@pytest.mark.parametrize("name", ["compose.yaml", ".env"])
def test_setup_will_not_overwrite_or_merge_into_a_project_it_did_not_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    path = tmp_path / "other"
    path.mkdir()
    (path / name).write_text("services:\n  web: {}\n" if name == "compose.yaml" else "KEY=1\n")
    before = (path / name).read_text()
    assert run(path) == 2
    error = capsys.readouterr().err
    assert f"{name} in {path} is not what setup wrote" in error
    assert "run it in an empty folder, or move them away" in error
    assert (path / name).read_text() == before
    assert not (path / "config").exists()


def test_setup_names_both_files_when_neither_is_its_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "compose.yaml").write_text("services: {}\n")
    (tmp_path / ".env").write_text("A=1\n")
    assert run(tmp_path) == 2
    assert "compose.yaml, .env in" in capsys.readouterr().err


def test_setup_runs_again_over_what_it_wrote_and_over_an_empty_env(folder: Path) -> None:
    assert run(folder) == 0
    (folder / ".env").write_text("")
    (folder / ".env").chmod(0o600)
    assert run(folder) == 0


def test_a_folder_that_is_another_users_ends_in_one_line_that_says_which_user(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise PermissionError(13, "Permission denied", str(folder / ".env"))

    monkeypatch.setattr(setup, "run", refuse)
    for args in (["check"], []):
        assert run(folder, *args) == 2
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 2
    assert f"setup: can't use {folder / '.env'}: the files in {folder} belong to" in lines[0]
    assert f"{folder.stat().st_uid}:{folder.stat().st_gid}" in lines[0]
    assert '--user "' in lines[0]


def test_the_error_names_the_folder_when_the_error_names_no_file(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(setup, "run", refuse)
    assert run(folder) == 2
    assert f"can't use {folder}:" in capsys.readouterr().err


# --- what follows from the parts, and what the portal needs -------------------------------------


def test_the_application_exports_telemetry_only_with_monitoring_on(folder: Path) -> None:
    app = yaml.safe_load((folder / "compose.yaml").read_text())["services"]["app"]
    assert app["environment"]["OTEL_SDK_DISABLED"] == "${STACKR_APP_OTEL_DISABLED:-true}"
    assert env_of(folder)["STACKR_APP_OTEL_DISABLED"] == "true"
    assert run(folder, "add", "monitoring") == 0
    assert env_of(folder)["STACKR_APP_OTEL_DISABLED"] == "false"
    assert run(folder, "remove", "monitoring") == 0
    assert env_of(folder)["STACKR_APP_OTEL_DISABLED"] == "true"


def test_adding_analytics_makes_the_key_and_the_portal_knows_where_it_is(
    folder: Path,
) -> None:
    assert run(folder, "add", "analytics") == 0
    own = _env.read_env(folder / "app.env")
    key = env_of(folder)["LATTICE_ANALYTICS_KEY"]
    assert len(key) == 64
    assert own["PORTAL_ANALYTICS_KEY"] == key
    assert own["PORTAL_ANALYTICS_WRITER_PASSWORD"]
    assert own["PORTAL_ANALYTICS_PASSWORD"]
    # The key may never change once there are events: another run keeps it.
    assert run(folder) == 0
    assert _env.read_env(folder / "app.env")["PORTAL_ANALYTICS_KEY"] == key


def test_the_portals_origins_are_worked_out_when_compose_starts_from_the_ports_it_has(
    folder: Path,
) -> None:
    """A person sets a port after `setup`, so what `setup` writes can't have the address in it."""
    app = yaml.safe_load((folder / "compose.yaml").read_text())["services"]["app"]
    assert (
        app["environment"]["PORTAL_URL"]
        == "${PORTAL_URL:-http://${APP_ORIGIN_HOST:-127.0.0.1}:${APP_PORT:-8800}}"
    )
    assert (
        app["environment"]["PORTAL_APPS_URL"]
        == "${PORTAL_APPS_URL:-http://${APP_ORIGIN_HOST:-127.0.0.1}:${APPS_PORT:-8801}}"
    )
    assert "PORTAL_URL" not in _env.read_env(folder / "app.env")
    assert "PORTAL_APPS_URL" not in _env.read_env(folder / "app.env")


@pytest.mark.parametrize(
    ("bind", "host"),
    [
        ("", "127.0.0.1"),
        ("0.0.0.0", "127.0.0.1"),
        ("::", "127.0.0.1"),
        ("[::]", "127.0.0.1"),
        ("192.168.1.5", "192.168.1.5"),
        ("::1", "[::1]"),
        ("[fd00::5]", "[fd00::5]"),
    ],
)
def test_the_portals_host_is_the_address_it_listens_on_and_where_it_listens_on_all_this_machine(
    tmp_path: Path, bind: str, host: str
) -> None:
    path = tmp_path / "lattice"
    assert run(path) == 0
    (path / ".env").write_text((path / ".env").read_text() + f"APP_BIND={bind}\n")
    assert run(path) == 0
    assert _env.read_env(path / ".env")["APP_ORIGIN_HOST"] == host


def test_a_folder_an_older_setup_wrote_is_still_setups_own(tmp_path: Path) -> None:
    """ADR-0055's `.env` had the stack's keys and none of lattice's own."""
    path = tmp_path / "older"
    assert run(path) == 0
    kept = "".join(
        line + "\n"
        for line in (path / ".env").read_text().splitlines()
        if not line.startswith(("LATTICE_", "STACK_"))
    )
    (path / ".env").write_text(kept)
    (path / ".env").chmod(0o600)
    assert not _setup.not_ours(path)
    assert run(path) == 0
    assert "LATTICE_DB_PASSWORD" in env_of(path)


# --- the project's name, a retired profile, other people's files, a run as root -------------------


def test_a_new_folder_is_given_its_own_project_name_once_and_never_another(
    tmp_path: Path,
) -> None:
    first = tmp_path / "one"
    second = tmp_path / "two"
    assert run(first) == 0
    assert run(second) == 0
    names = [env_of(path)["COMPOSE_PROJECT_NAME"] for path in (first, second)]
    assert all(re.fullmatch(r"lattice-[0-9a-f]{6}", name) for name in names)
    assert names[0] != names[1], "two folders don't share volumes"
    assert run(first, "add", "monitoring") == 0
    assert run(first) == 0
    assert env_of(first)["COMPOSE_PROJECT_NAME"] == names[0]


def test_a_folder_from_before_the_name_keeps_the_name_it_always_had(folder: Path) -> None:
    kept = "".join(
        line + "\n"
        for line in (folder / ".env").read_text().splitlines()
        if not line.startswith("COMPOSE_PROJECT_NAME")
    )
    (folder / ".env").write_text(kept)
    assert run(folder) == 0
    assert env_of(folder)["COMPOSE_PROJECT_NAME"] == "lattice"


def test_the_app_profile_of_adr_0055_is_dropped_and_check_says_to_run_setup(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = (folder / ".env").read_text().replace("COMPOSE_PROFILES=", "COMPOSE_PROFILES=app", 1)
    (folder / ".env").write_text(text)
    assert run(folder, "check") == 1
    assert "COMPOSE_PROFILES names app" in capsys.readouterr().err
    assert run(folder) == 0
    assert "dropped the app profile" in capsys.readouterr().out
    assert env_of(folder)["COMPOSE_PROFILES"] == ""
    assert run(folder, "check") == 0


@pytest.mark.parametrize("name", ["docker-compose.yml", "docker-compose.yaml", "compose.yml"])
def test_another_compose_file_in_the_folder_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    (tmp_path / name).write_text("services: {}\n")
    assert run(tmp_path) == 2
    assert name in capsys.readouterr().err
    assert not (tmp_path / "compose.yaml").exists()


def test_somebody_elses_config_folder_is_refused_and_setups_own_is_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "config" / "prometheus").mkdir(parents=True)
    (tmp_path / "config" / "prometheus" / "prometheus.yml").write_text("global: {}\n")
    assert run(tmp_path) == 2
    said = capsys.readouterr().err
    assert "config/prometheus/prometheus.yml in" in said, "it names the file it refuses for"
    assert (tmp_path / "config" / "prometheus" / "prometheus.yml").read_text() == "global: {}\n"
    assert not (tmp_path / "compose.yaml").exists()


def test_a_config_folder_an_older_setup_wrote_is_taken_and_marked(folder: Path) -> None:
    (folder / "config" / _setup.MARKER).unlink()
    assert run(folder) == 0
    assert (folder / "config" / _setup.MARKER).is_file()


def test_an_older_config_with_a_file_managers_litter_is_still_taken(folder: Path) -> None:
    (folder / "config" / _setup.MARKER).unlink()
    (folder / "config" / ".DS_Store").write_text("x")
    assert run(folder) == 0
    assert (folder / "config" / _setup.MARKER).is_file()


def test_an_older_config_with_a_file_of_somebody_elses_is_refused_by_its_name(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / "config" / _setup.MARKER).unlink()
    for number in range(5):
        (folder / "config" / f"mine{number}.yml").write_text("x")
    assert run(folder) == 2
    said = capsys.readouterr().err
    assert "config/mine0.yml" in said
    assert "2 more in config/" in said


def test_run_as_root_the_files_go_to_the_folders_owner_and_not_root(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[tuple[Path, int, int]] = []
    monkeypatch.setattr(_setup.os, "getuid", lambda: 0)
    monkeypatch.setattr(
        _setup.os, "chown", lambda path, uid, gid: given.append((Path(path), uid, gid))
    )
    assert run(folder) == 0
    owner = folder.stat()
    names = {path.name for path, _, _ in given}
    assert {"compose.yaml", ".env", "app.env", "config", _setup.MARKER} <= names
    assert any(path.is_dir() and path != folder / "config" for path, _, _ in given), "folders too"
    assert _env.read_env(folder / ".env")["SETUP_USER"] == f"{owner.st_uid}:{owner.st_gid}"
    assert {(uid, gid) for _, uid, gid in given} == {(owner.st_uid, owner.st_gid)}


def test_setup_says_it_made_app_env_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(tmp_path / "x") == 0
    assert "app.env, mode 0600" in capsys.readouterr().out


def test_both_env_files_say_in_their_first_lines_that_comments_are_not_kept(folder: Path) -> None:
    for name in (".env", "app.env"):
        head = "\n".join((folder / name).read_text().splitlines()[:3])
        assert "comments you add are not" in head or "but not comments" in head, name
