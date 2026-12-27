"""moon's edges agree with the workspaces.

moon infers no edge from a requirement with a range, so each project's moon.yml states its
dependsOn, and this test holds it to the siblings its pyproject.toml requires, or, for a web
package, to the workspace packages its package.json depends on.
"""

import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKSPACE: dict[str, str] = yaml.safe_load((ROOT / ".moon" / "workspace.yml").read_text())[
    "projects"
]
SOURCES = {
    project: path
    for project, path in WORKSPACE.items()
    if (ROOT / path / "pyproject.toml").exists()
}
"""The uv workspace's members."""
WEB = {
    project: path for project, path in WORKSPACE.items() if (ROOT / path / "package.json").exists()
}
"""The Bun workspace's packages."""
REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

NOT_IN_PYPROJECT = {"stackr": {"artifactr", "reflexr", "evalr", "grantr", "relayr", "portalr"}}
"""Edges no pyproject.toml records: stackr's template generates applications on the libraries."""


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _pyproject(project: str) -> dict[str, Any]:
    return tomllib.loads((ROOT / SOURCES[project] / "pyproject.toml").read_text())


PROJECTS = {_normalize(_pyproject(project)["project"]["name"]): project for project in SOURCES}
"""Each workspace member's moon project, by its distribution name."""


def _required(project: str) -> set[str]:
    """Every name a project requires: always, under an extra, or in a dependency group."""
    pyproject = _pyproject(project)
    metadata = pyproject["project"]
    strings: list[Any] = [
        *metadata.get("dependencies", []),
        *(item for extra in metadata.get("optional-dependencies", {}).values() for item in extra),
        *(item for group in pyproject.get("dependency-groups", {}).values() for item in group),
    ]
    names: set[str] = set()
    for string in strings:
        if isinstance(string, str):  # not an { include-group = ... }
            match = REQUIREMENT.match(string)
            assert match, string
            names.add(_normalize(match[1]))
    return names


def _siblings(project: str) -> set[str]:
    """The other projects a project's pyproject.toml requires."""
    return {PROJECTS[name] for name in _required(project) if name in PROJECTS} - {project}


def _depends_on(project: str) -> set[str]:
    config = yaml.safe_load((ROOT / WORKSPACE[project] / "moon.yml").read_text()) or {}
    return set(config.get("dependsOn", []))


@pytest.mark.parametrize("project", sorted(SOURCES))
def test_depends_on_matches_the_pyproject(project: str) -> None:
    assert _depends_on(project) == _siblings(project) | NOT_IN_PYPROJECT.get(project, set())


def _package(project: str) -> dict[str, Any]:
    return json.loads((ROOT / WEB[project] / "package.json").read_text())


PACKAGES = {_package(project)["name"]: project for project in WEB}
"""Each web package's moon project, by its package name."""


@pytest.mark.parametrize("project", sorted(WEB))
def test_depends_on_matches_the_package_json(project: str) -> None:
    package = _package(project)
    workspace = {
        name
        for field in ("dependencies", "devDependencies")
        for name, version in package.get(field, {}).items()
        if version.startswith("workspace:")
    }
    assert workspace <= PACKAGES.keys()
    assert _depends_on(project) == {PACKAGES[name] for name in workspace}


@pytest.mark.parametrize("project", sorted(SOURCES))
def test_siblings_come_from_the_workspace(project: str) -> None:
    # Without { workspace = true }, uv would look for a sibling on PyPI.
    sources = _pyproject(project).get("tool", {}).get("uv", {}).get("sources", {})
    distributions = {name for name, member in PROJECTS.items() if member in _siblings(project)}
    assert {
        _normalize(name) for name, source in sources.items() if source == {"workspace": True}
    } == distributions


@pytest.mark.parametrize("project", ["app", "admin"])
def test_a_ui_build_is_invalidated_by_the_lockfile(project: str) -> None:
    # A transitive bump changes only bun.lock, and the UIs' third-party notices (portalr ADR-0033)
    # are made by the build: its cache must not outlive the lockfile.
    shared = yaml.safe_load((ROOT / ".moon" / "tasks" / "typescript.yml").read_text())
    assert "/bun.lock" in shared["implicitInputs"]
    build = yaml.safe_load((ROOT / WEB[project] / "moon.yml").read_text())["tasks"]["build"]
    assert "mergeInputs" not in build.get("options", {}), "inputs are added to the shared ones"
    assert "/packages/portalr/web/notices/policy.json" in build["inputs"]
    assert "/packages/portalr/web/notices/src/**/*" in build["inputs"]
    # Editing a test of the plugin doesn't rebuild the UIs.
    assert "!/packages/portalr/web/notices/src/**/*.test.ts" in build["inputs"]


SHARED = {
    language: yaml.safe_load((ROOT / ".moon" / "tasks" / f"{language}.yml").read_text())["tasks"]
    for language in ("python", "typescript")
}
"""The tasks every project of a language has."""


@pytest.mark.parametrize("task", ["typecheck", "test", "sources"])
@pytest.mark.parametrize("language", sorted(SHARED))
def test_a_check_runs_again_when_a_package_it_depends_on_changes(language: str, task: str) -> None:
    # Without `cacheStrategy` moon ignores a dependency that has no outputs, and a check answers
    # with its last result whatever its library has become.
    assert {"target": "^:sources", "cacheStrategy": "hash"} in SHARED[language][task]["deps"]


@pytest.mark.parametrize("language", sorted(SHARED))
def test_what_a_project_gives_its_dependants_is_its_source(language: str) -> None:
    assert "src/**/*" in SHARED[language]["sources"]["inputs"]


def _inputs(project: str, task: str) -> list[Any]:
    """The inputs a project's task names, with the ones its language's shared task names."""
    config = yaml.safe_load((ROOT / WORKSPACE[project] / "moon.yml").read_text())
    own = config.get("tasks", {}).get(task, {})
    shared = SHARED.get(config["language"], {}).get(task, {})  # stackr is bash: it shares none
    if own.get("options", {}).get("mergeInputs", "append") == "replace":
        shared = {}
    return [*shared.get("inputs", []), *own.get("inputs", [])]


@pytest.mark.parametrize("task", ["lint", "typecheck", "test"])
@pytest.mark.parametrize("project", sorted(WORKSPACE))
def test_a_check_that_names_its_inputs_names_its_own_files(project: str, task: str) -> None:
    # A task that names any input has those alone. One that names only files elsewhere (they start
    # at the root, with `/`) answers with its last result however its own project changes.
    inputs = _inputs(project, task)
    own = [path for path in inputs if not str(path).startswith(("/", "!"))]
    assert own or not inputs
