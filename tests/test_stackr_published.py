"""stackr's published Compose file (scripts/_published.py): made from stackr's own files, and held
to them. The drift test compares each published service with its own in stackr's files; every
deliberate difference is listed in `_published.py`, with its reason, and nothing else may differ."""

import importlib
import os
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

STACKR = Path(__file__).parent.parent / "packages" / "stackr"
sys.path.insert(0, str(STACKR / "scripts"))

published = importlib.import_module("_published")
the_setup = importlib.import_module("_setup")

HEALTH = "healthcheck"


@pytest.fixture(scope="module")
def made() -> Any:
    return published.generate(STACKR)


def services(made: Any) -> dict[str, dict[str, Any]]:
    return made.compose["services"]


def profiles(service: dict[str, Any]) -> set[str]:
    return set(service.get("profiles", []))


def test_the_published_file_has_every_service_of_stackrs_but_the_smoke_tests_tools(
    made: Any,
) -> None:
    own = yaml.safe_load((STACKR / "compose.yaml").read_text())["services"]
    assert set(own) - set(services(made)) == {"telemetrygen", "probe"}
    for tracker in ("vikunja", "plane"):
        tracked = yaml.safe_load((STACKR / "trackers" / tracker / "compose.yaml").read_text())
        assert set(tracked["services"]) <= set(services(made))
    assert "app" in services(made)
    assert set(published.ADDED) <= set(services(made))
    assert not set(published.ADDED) & set(own)


def own() -> dict[str, tuple[dict[str, Any], str]]:
    """Every service in stackr's own files, with where it is from, read here and not through the
    generator: the stack's, each task tracker's, and the application's, drawn from the template."""
    found: dict[str, tuple[dict[str, Any], str]] = {}
    stack = yaml.safe_load((STACKR / "compose.yaml").read_text())["services"]
    found |= {name: (service, "stackr") for name, service in stack.items()}
    for tracker in ("vikunja", "plane"):
        tracked = yaml.safe_load((STACKR / "trackers" / tracker / "compose.yaml").read_text())
        found |= {name: (service, tracker) for name, service in tracked["services"].items()}
    found["app"] = (published.app_service(STACKR), "template")
    return found


def expected_networks(service: dict[str, Any], origin: str) -> set[str]:
    """A service's networks in stackr's files, as `NETWORKS` and `TRACKER_NETWORKS` say they are
    published: written out here from those tables alone, not by the generator's own function."""
    names: set[str] = set()
    for network in list(service.get("networks") or ["default"]):
        if network == "default" and origin in published.TRACKER_NETWORKS:
            names.add(origin)
        elif published.NETWORKS[network]:
            names.add(published.NETWORKS[network])
    return names


def test_each_service_agrees_with_stackrs_own_in_what_the_brief_names(made: Any) -> None:
    differing: set[tuple[str, str]] = set()
    for name, service in services(made).items():
        if name in published.ADDED:
            continue
        stackrs, origin = own()[name]
        for field in published.COMPARED:
            if field == "networks":
                got = set(service.get("networks") or ["default"])
                assert got == expected_networks(stackrs, origin), name
            elif service.get(field) != stackrs.get(field):
                differing.add((name, field))
    assert differing == set(published.DIFFERENCES)


def test_every_difference_is_listed_with_a_reason_and_still_a_difference(made: Any) -> None:
    for (name, field), reason in published.DIFFERENCES.items():
        assert len(reason) > 40
        assert services(made)[name].get(field) != own()[name][0].get(field)


def test_stackrs_networks_are_left_out_or_renamed_never_carried_over(made: Any) -> None:
    declared = made.compose["networks"]
    assert set(declared) == {"default", "umami-db", "umami-ui", "umami-ingest", "vikunja", "plane"}
    assert declared["umami-ingest"] == {"internal": True}
    assert declared["umami-db"] == {"internal": True}
    for service in services(made).values():
        for network in service.get("networks", []):
            assert network in declared


def test_each_trackers_services_are_on_the_trackers_own_network_and_the_proxy_reaches_the_rest(
    made: Any,
) -> None:
    for name, service in services(made).items():
        if name in published.ADDED:
            continue
        source = made.sources[name]
        if source.origin in published.TRACKER_NETWORKS:
            assert source.origin in service["networks"], name
    assert set(services(made)["plane-proxy"]["networks"]) == {"plane", "default"}
    assert services(made)["plane-api"]["networks"] == {"plane": {"aliases": ["api"]}}


def test_every_part_that_can_be_added_has_services_and_every_one_that_cannot_has_none(
    made: Any,
) -> None:
    used: set[str] = set()
    for service in services(made).values():
        used |= profiles(service)
    for part in published.PARTS:
        if part.blocked:
            assert part.name not in used, part.name
        else:
            assert part.name in used, part.name
    assert used - set(published.TOOL_PROFILES) <= {part.name for part in published.PARTS}
    assert {name for name in used if name in published.TOOL_PROFILES} == set(
        published.TOOL_PROFILES
    )


def test_the_core_has_no_profile_and_is_what_lattice_cannot_run_without(made: Any) -> None:
    core = {name for name, service in services(made).items() if not profiles(service)}
    assert core == {"postgres", "db-init", "gotrue", "redis", "litellm", "provision", "app"}


def test_a_service_two_parts_share_is_on_for_each(made: Any) -> None:
    assert profiles(services(made)["clickhouse"]) == {"model-traces", "analytics"}


def test_a_service_depends_only_on_services_that_run_whenever_it_does(made: Any) -> None:
    for name, service in services(made).items():
        dependencies = service.get("depends_on", [])
        for dependency in dependencies:
            required = not isinstance(dependencies, dict) or dependencies[dependency].get(
                "required", True
            )
            if required:
                needed = profiles(services(made)[dependency])
                assert not needed or profiles(service) <= needed, f"{name} -> {dependency}"


def test_nothing_is_built_and_every_image_but_two_is_pinned_by_digest(made: Any) -> None:
    unpinned = {
        name for name, service in services(made).items() if "@sha256:" not in service["image"]
    }
    assert unpinned == {"grafana", "app", *published.ADDED}
    assert all("build" not in service for service in services(made).values())
    grafana = services(made)["grafana"]["image"]
    assert grafana == f"{published.GRAFANA_IMAGE}:{published.stackr_version(STACKR)}"


def test_every_published_port_binds_the_loopback_or_stackrs_setting_for_it(made: Any) -> None:
    for name, service in services(made).items():
        for port in service.get("ports", []):
            if isinstance(port, dict):
                assert port["host_ip"] == "${STACKR_BIND:-127.0.0.1}", name
            else:
                assert port.startswith(
                    ("${STACKR_BIND:-127.0.0.1}:", "127.0.0.1:", "${APP_BIND:-127.0.0.1}:")
                ), name


def test_the_files_the_services_mount_are_under_config_and_were_copied_from_stackrs_files(
    made: Any,
) -> None:
    mounted = 0
    for name, service in services(made).items():
        for volume in service.get("volumes", []):
            if volume == "./:/setup":
                # The one that is the folder itself: `setup`'s own service, which writes it.
                assert name == "setup"
            elif volume.startswith("."):
                mounted += 1
                assert volume.startswith("./config/"), volume
        for entry in service.get("env_file", []):
            path = entry if isinstance(entry, str) else entry["path"]
            assert path.startswith(("./config/", "./app.env")), path
    assert mounted > 20
    for name, source in made.files.items():
        assert source.exists(), name
        assert not name.startswith(("/", "..")), name
    assert "grafana/dashboards/stackr" in made.files
    assert "artifactr/grafana/dashboards" in made.files
    assert "plane/rabbitmq.conf" in made.files
    assert "app/stackr.env" in made.files


def test_a_path_with_a_variable_takes_the_folder_or_the_files_its_fixed_part_names(
    made: Any,
) -> None:
    gateway = services(made)["litellm"]
    assert (
        "./config/litellm/groups/${STACKR_GATEWAY_MODELS:-providers}.yaml:/etc/litellm/groups.yaml:ro"
        in gateway["volumes"]
    )
    assert made.files["litellm/groups"].is_dir()
    assert gateway["env_file"] == [
        {"path": "./config/litellm/ca${STACKR_UPSTREAM_CA:+-upstream}.env", "required": False}
    ]
    assert made.files["litellm/ca-upstream.env"].is_file()
    assert (made.files["litellm/groups"] / "providers.yaml").is_file()


def test_the_application_has_its_own_settings_and_none_of_the_stacks(made: Any) -> None:
    app = services(made)["app"]
    assert app["image"] == published.lattice_image(published.stackr_version(STACKR))
    assert "profiles" not in app
    assert app["env_file"] == [{"path": "./app.env", "required": False}, "./config/app/stackr.env"]
    assert "build" not in app


def test_stackrs_text_that_differs_is_rewritten_everywhere(made: Any) -> None:
    text = made.render()
    assert "supabase_db_stackr-supabase" not in text
    assert "run make env" not in text
    assert "STACKR_DB_ADMIN_PASSWORD" not in text
    assert "${STACKR_DB_HOST:-postgres}" in text
    assert f"PGPASSWORD: ${{POSTGRES_ADMIN_PASSWORD:?{published.NOT_SET_UP}}}" in text


def test_every_setting_the_file_requires_is_one_the_env_example_makes_or_names(made: Any) -> None:
    example = (STACKR / ".env.example").read_text() + the_setup.ENV_BLOCK
    keys = set(re.findall(r"^([A-Z_0-9]+)=", example, flags=re.MULTILINE))
    required = published.required(made.compose)
    assert len(required) > 25
    assert set(required) <= keys


def test_the_text_is_the_compose_dumped_with_no_anchors_and_is_the_same_each_time(
    made: Any,
) -> None:
    text = made.render()
    assert yaml.safe_load(text) == made.compose
    assert "&id" not in text
    assert text == published.generate(STACKR).render()
    assert text.startswith("# lattice's Compose file")


def test_named_volumes_are_declared_once_and_none_is_unused(made: Any) -> None:
    used = {
        volume.split(":", 1)[0]
        for service in services(made).values()
        for volume in service.get("volumes", [])
        if not volume.startswith((".", "/", "$"))
    }
    assert used == set(made.compose["volumes"])


def test_write_makes_files_for_every_reader_whatever_the_umask(
    made: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = os.umask(0o077)
    try:
        published.write(made, tmp_path / "lattice")
    finally:
        os.umask(old)
    folder = tmp_path / "lattice"
    assert (folder / "compose.yaml").stat().st_mode & 0o777 == 0o644
    for path in (folder / "config").rglob("*"):
        mode = path.stat().st_mode & 0o777
        # Every user reads it, and no one but the owner writes it; a folder is entered by all.
        assert mode & 0o444 == 0o444, path
        assert mode & 0o022 == 0, path
        assert not path.is_dir() or mode == 0o755, path
    assert (folder / "config").stat().st_mode & 0o777 == 0o755
    assert (folder / "config" / "prometheus" / "prometheus.yml").stat().st_mode & 0o777 == 0o644
    assert not list(folder.rglob(".*.new"))


def test_an_executable_stays_one(made: Any, tmp_path: Path) -> None:
    executable = [
        path
        for source in made.files.values()
        for path in ([source] if source.is_file() else source.rglob("*"))
        if path.is_file() and path.stat().st_mode & 0o111
    ]
    published.write(made, tmp_path)
    if executable:
        names = {path.name for path in executable}
        written = [p for p in (tmp_path / "config").rglob("*") if p.name in names]
        assert all(p.stat().st_mode & 0o755 == 0o755 for p in written)


def test_a_write_that_fails_leaves_the_old_file_and_no_half_one(
    made: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "compose.yaml").write_text("old\n")

    def refuse(source: object, target: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(published.os, "replace", refuse)
    with pytest.raises(OSError, match="disk full"):
        published.write(made, tmp_path)
    assert (tmp_path / "compose.yaml").read_text() == "old\n"
    assert not list(tmp_path.rglob(".*.new"))


def test_a_name_two_files_would_share_is_refused(tmp_path: Path) -> None:
    copies = published._Copies(STACKR)
    other = tmp_path / "x.yaml"
    other.write_text("")
    copies.files["loki/loki.yaml"] = other
    with pytest.raises(AssertionError, match=r"two files are named loki/loki\.yaml"):
        copies.take(STACKR, "./deploy/loki/loki.yaml")


def test_a_path_that_is_not_in_stackrs_files_is_refused() -> None:
    with pytest.raises(AssertionError, match="is not in stackr's files"):
        published._Copies(STACKR).take(STACKR, "./deploy/nothing.yaml")
    with pytest.raises(AssertionError, match="is not a folder"):
        published._Copies(STACKR).take(STACKR, "./deploy/nothing/${X}")


def test_a_bind_mount_is_found_through_a_variable_with_a_colon_in_it() -> None:
    assert published._bind("./a/${X:-y}.yaml:/b:ro") == ("./a/${X:-y}.yaml", ":/b:ro")
    assert published._bind("data:/var/lib") is None
    assert published._bind("${CA:-/dev/null}:/ca.pem:ro") is None


def test_the_networks_of_a_service_kept_as_a_list_or_a_map_are_both_renamed(made: Any) -> None:
    source = made.sources["plane-api"]
    assert published._networks(source, ["default", "stackr", "supabase"]) == ["plane", "default"]
    assert published._networks(source, {"default": {"aliases": ["api"]}, "supabase": {}}) == {
        "plane": {"aliases": ["api"]}
    }


def test_the_template_service_is_drawn_from_the_templates_own_file(made: Any) -> None:
    template = (STACKR / "template" / "compose.yaml.jinja").read_text()
    assert "services:\n  app:" in template
    rendered = published.app_service(STACKR)
    assert rendered["healthcheck"] == services(made)["app"]["healthcheck"]
    assert rendered["restart"] == "unless-stopped"


def dependencies(service: dict[str, Any]) -> dict[str, dict[str, Any]]:
    declared = service.get("depends_on", {})
    if isinstance(declared, dict):
        return declared
    return {name: {"condition": "service_started"} for name in declared}


def test_a_one_off_job_is_waited_for_so_that_up_wait_does_not_refuse_it(made: Any) -> None:
    waited = {
        name
        for service in services(made).values()
        for name, how in dependencies(service).items()
        if how["condition"] == "service_completed_successfully"
    }
    jobs = {
        name
        for name, service in services(made).items()
        if service.get("restart") == "no"
        and "healthcheck" not in service
        and not set(service.get("profiles", [])) & set(published.TOOL_PROFILES)
    }
    assert jobs
    assert jobs <= waited


def test_the_dependencies_added_are_the_ones_listed_and_nothing_else_differs(made: Any) -> None:
    added: dict[str, set[str]] = {}
    for name, service in services(made).items():
        if name in published.ADDED:
            continue
        mine = set(dependencies(service))
        stackrs = set(dependencies(own()[name][0]))
        assert stackrs <= mine, name
        if mine - stackrs:
            added[name] = mine - stackrs
    waiting = {waiter: {job} for job, (waiter, _) in published.ONE_SHOT_WAITERS.items()}
    # The application waits for `provision`, which makes its database role and its keys.
    assert added == waiting | {"app": {"provision"}}


def test_no_service_waits_for_itself_through_the_others(made: Any) -> None:
    graph = {name: set(dependencies(service)) for name, service in services(made).items()}
    done: set[str] = set()
    while len(done) < len(graph):
        ready = {name for name, needs in graph.items() if name not in done and needs <= done}
        assert ready, f"a cycle among {sorted(set(graph) - done)}"
        done |= ready


def test_a_dependency_written_as_a_list_is_kept_when_another_is_added() -> None:
    assert published._depends(["tempo"]) == {"tempo": {"condition": "service_started"}}
    assert published._depends({"db": {"condition": "service_healthy"}}) == {
        "db": {"condition": "service_healthy"}
    }


def test_a_folder_in_a_folder_is_copied_with_its_files(tmp_path: Path) -> None:
    source = tmp_path / "from"
    (source / "inner").mkdir(parents=True)
    (source / "inner" / "a.yaml").write_text("a: 1\n")
    (source / "b.yaml").write_text("b: 2\n")
    files = {"nested": source}
    made = published.Published({"name": "x", "services": {}}, files)
    published.write(made, tmp_path / "out")
    assert (tmp_path / "out" / "config" / "nested" / "inner" / "a.yaml").read_text() == "a: 1\n"
    assert (tmp_path / "out" / "config" / "nested" / "inner").stat().st_mode & 0o777 == 0o755
