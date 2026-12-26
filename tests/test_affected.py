"""CI runs the scenarios of each UI one after another (lattice ADR-0002, portalr issue 172).

Issue 172, a scenario's first sign-in sometimes never rendering its Email field, was diagnosed as
``net::ERR_NETWORK_CHANGED``: Chromium on Linux fails every request it has in flight, even one to
127.0.0.1, when a network interface comes or goes, so the sign-in page's script chunks fail and
its route never renders. A compose stack coming up or down adds and removes a bridge and its
veths. PR 168 made CI run such a task in one project at a time, which is ``ONE_AT_A_TIME``, so
one UI's stack no longer comes down while the other's Chromium loads.

Issue 254, the browser unit tests failing to start, has the same mechanism, from other projects'
containers, and PR 256 addresses it for those tests. Neither change covers the interface changes
that the scenarios' own compose stack, or other Docker activity in the Acceptance job, can still
make, so issue 172 is not fixed, and stays open.

This test is a regression guard and not the fix: it holds every moon task that runs
``scripts/bdd`` to ``ONE_AT_A_TIME``. Its limit: it matches the literal ``scripts/bdd``
(``STACK_SCRIPTS``). A task that starts a stack another way, such as stackr's ``scripts/smoke``,
or something under ``examples/``, is not caught, and must be added to ``STACK_SCRIPTS`` as it is
added.

TODO(#172): keep the scenarios' Chromium from seeing the interface changes of their own stack and
of the job's other containers; a guard on how CI batches tasks can't.
"""

import os
import runpy
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
AFFECTED = runpy.run_path(str(ROOT / "scripts" / "affected.py"))
STACK_SCRIPTS = ("scripts/bdd",)
"""What a task runs that brings a compose stack up, and down again."""


def test_a_task_runs_all_at_once_unless_it_starts_a_stack_or_runs_in_a_browser() -> None:
    batches = AFFECTED["batches"]
    targets = ["app:bdd", "admin:bdd"]
    assert batches("bdd", targets, {"app", "admin"}) == [["app:bdd"], ["admin:bdd"]]
    assert batches("test", ["lattice:test", "evalr:test"]) == [["lattice:test", "evalr:test"]]
    # The browser projects' tests first, each in a run of its own (#254, #875), then the rest.
    tests = ["admin:test", "evalr:test", "lattice:test", "ui:test"]
    assert batches("test", tests, {"admin", "ui"}) == [
        ["admin:test"],
        ["ui:test"],
        ["evalr:test", "lattice:test"],
    ]
    assert batches("test", ["app:test"], {"app"}) == [["app:test"]]


def test_every_task_that_starts_a_stack_runs_one_project_at_a_time() -> None:
    one_at_a_time = AFFECTED["ONE_AT_A_TIME"]
    starting: dict[str, list[str]] = {}
    for moon in ROOT.glob("packages/*/**/moon.yml"):
        for name, task in (yaml.safe_load(moon.read_text()).get("tasks") or {}).items():
            command = f"{task.get('command', '')} {task.get('script', '')}"
            if any(script in command for script in STACK_SCRIPTS):
                starting.setdefault(name, []).append(str(moon.parent.relative_to(ROOT)))
    assert starting, "no task starts a stack: update STACK_SCRIPTS"
    assert [name for name in starting if name not in one_at_a_time] == []


def test_a_language_narrows_the_projects_that_run_a_task() -> None:
    targets_of = AFFECTED["targets_of"]
    # As `moon query projects` prints them: each has a language, declared or inferred.
    projects = {
        "evalr": {"id": "evalr", "language": "python", "tasks": {"test": {}}},
        "lattice": {"id": "lattice", "language": "python", "tasks": {"test": {}, "lint": {}}},
        "ui": {"id": "ui", "language": "typescript", "tasks": {"test": {}}},
        "stackr": {"id": "stackr", "language": "bash", "tasks": {"check": {}}},
        "docplan": {"id": "docplan", "language": "python", "tasks": {"check": {}}},
    }
    everyone = {"evalr", "lattice", "ui", "stackr", "docplan"}
    assert targets_of("test", everyone, projects) == ["evalr:test", "lattice:test", "ui:test"]
    assert targets_of("test", everyone, projects, "python") == ["evalr:test", "lattice:test"]
    assert targets_of("test", {"ui", "stackr"}, projects, "python") == []


def test_a_language_left_out_leaves_every_other_project_to_run_a_task() -> None:
    targets_of = AFFECTED["targets_of"]
    projects = {
        "evalr": {"id": "evalr", "language": "python", "tasks": {"check": {}}},
        "ui": {"id": "ui", "language": "typescript", "tasks": {"check": {}}},
        "stackr": {"id": "stackr", "language": "bash", "tasks": {"check": {}}},
        "odd": {"id": "odd", "tasks": {"check": {}}},
    }
    everyone = {"evalr", "ui", "stackr", "odd"}
    # CI's two Check jobs: between them, every project's check, and none twice.
    rest = targets_of("check", everyone, projects, except_language="typescript")
    web = targets_of("check", everyone, projects, "typescript")
    assert rest == ["evalr:check", "odd:check", "stackr:check"]
    assert web == ["ui:check"]
    assert sorted(rest + web) == targets_of("check", everyone, projects)


def test_a_project_without_a_language_is_matched_by_no_language_but_still_runs_unfiltered() -> None:
    targets_of = AFFECTED["targets_of"]
    projects = {"odd": {"tasks": {"test": {}}}}
    assert targets_of("test", {"odd"}, projects) == ["odd:test"]
    assert targets_of("test", {"odd"}, projects, "python") == []


def test_the_instructions_for_coding_agents_affect_no_project() -> None:
    without_inert = AFFECTED["without_inert"]
    changed = {
        "files": [
            "AGENTS.md",
            "packages/artifactr/AGENTS.md",
            "packages/artifactr/src/artifactr/files/AGENTS.md",
            "packages/artifactr/src/artifactr/core.py",
            "docs/AGENTS.md.orig",
            "docs/MY_AGENTS.md",
        ],
        "options": {"local": True},
        "shallow": False,
    }
    assert without_inert(changed) == {
        "files": [
            "packages/artifactr/src/artifactr/core.py",
            "docs/AGENTS.md.orig",
            "docs/MY_AGENTS.md",
        ],
        "options": {"local": True},
        "shallow": False,
    }


def test_nightly_checks_every_project_batched_as_a_change_is() -> None:
    """Nightly's checks run each browser project apart, as a pull request's do (#875).

    `moon run '#browser:check'` ran ui's, app's and admin's Chromium suites at once, and the
    phone tests missed their 15 s every night while pull requests passed.
    """
    nightly = yaml.safe_load((ROOT / ".github" / "workflows" / "nightly.yml").read_text())
    runs = [step.get("run", "") for step in nightly["jobs"]["check"]["steps"]]
    assert "uv run --no-project python scripts/affected.py check --all" in runs
    assert not [run for run in runs if run.startswith("moon run")]


@pytest.mark.parametrize("failures", [0, 1, 2])
def test_a_query_that_fails_says_why_and_is_asked_once_more(
    failures: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A stand-in for moon that fails its first times, and counts how often it is asked."""
    asked = tmp_path / "asked"
    asked.touch()
    moon = tmp_path / "moon"
    moon.write_text(
        f"""#!/bin/sh
echo "$@" >> {asked}
if [ "$(wc -l < {asked})" -le {failures} ]; then echo "no plugin" >&2; exit 3; fi
echo '{{"projects": []}}'
"""
    )
    moon.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    if failures == 2:
        with pytest.raises(SystemExit) as ended:
            AFFECTED["query"]("projects")
        assert ended.value.code == 3
    else:
        assert AFFECTED["query"]("projects") == {"projects": []}
    assert asked.read_text() == "query projects\n" * min(failures + 1, 2)
    said = capsys.readouterr().err
    assert said == "moon query projects failed (3):\nno plugin\n" * failures
