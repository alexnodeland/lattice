"""scripts/docker-platform: what starts a container asks for the platform Docker itself runs on.

A shell may set `DOCKER_DEFAULT_PLATFORM` to another platform for other work, and Docker then
starts, and keeps, builds that this machine can't run or runs emulated (issue #1647).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "docker-platform"

DOCKER = """#!/usr/bin/env bash
[[ $1 == version && $2 == --format && $3 == '{{.Server.Os}}/{{.Server.Arch}}' ]] || exit 9
if [[ -z ${FAKE_PLATFORM:-} ]]; then
  echo half
  echo 'Cannot connect to the Docker daemon' >&2
  exit 1
fi
echo "$FAKE_PLATFORM"
"""

SHELL = re.compile(r"^[^#\n]*\bdocker (?:run|build|create|pull|compose)\b", re.M)
PYTHON = re.compile(r"""\[\s*["']docker["']\s*,""")
"""Where a shell script and a Python file have Docker start, build or fetch something."""

ELSEWHERE = {
    "packages/stackr/scripts/binding-probe": "`make up` runs it, with the variable unset",
    "packages/stackr/scripts/check-template": "it reads Compose files, and starts nothing",
    "scripts/check-dev": "its Docker is a stand-in",
    "scripts/dev": "it runs a person's own stack, and unsets the variable itself",
}
"""What names Docker and doesn't ask for its platform, and why not."""


@pytest.fixture
def path(tmp_path: Path) -> str:
    """A PATH whose `docker` answers $FAKE_PLATFORM, or fails as one with no daemon does."""
    (tmp_path / "docker").write_text(DOCKER)
    (tmp_path / "docker").chmod(0o755)
    return f"{tmp_path}{os.pathsep}{os.environ['PATH']}"


def said(command: str, path: str, **env: str) -> str:
    done = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", command],
        env=os.environ | {"PATH": path, "DOCKER_DEFAULT_PLATFORM": "linux/other"} | env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def test_it_is_the_platform_docker_runs_on_whatever_the_shell_asks_for(path: str) -> None:
    assert said(str(SCRIPT), path, FAKE_PLATFORM="linux/arm64") == "linux/arm64\n"


def test_no_docker_to_ask_is_no_platform_and_no_failure(path: str) -> None:
    assert said(str(SCRIPT), path) == ""


def test_a_run_with_a_project_of_its_own_asks_for_it(path: str) -> None:
    command = f"source {ROOT / 'scripts' / 'compose-project.sh'}; printenv DOCKER_DEFAULT_PLATFORM"
    assert said(command, path, FAKE_PLATFORM="linux/arm64") == "linux/arm64\n"


def test_every_script_and_test_that_runs_docker_asks_for_it() -> None:
    places = ("scripts/*", "tests/*", "packages/*/scripts/*")
    listed = subprocess.run(
        ["git", "ls-files", *places], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    runs: dict[str, str] = {}
    for name in listed:
        text = (ROOT / name).read_text("utf-8")
        python = name.endswith(".py") or "python" in text.partition("\n")[0]
        if (PYTHON if python else SHELL).search(text):
            runs[name] = text
    assert {"scripts/api", "scripts/pg", "tests/test_stackr_edge.py"} <= runs.keys()
    silent = {
        name
        for name, text in runs.items()
        if "docker-platform" not in text and "compose-project.sh" not in text
    }
    assert silent == ELSEWHERE.keys()
