"""CI's installs leave actionlint out: installing it downloads its binary from GitHub.

The binary comes from a GitHub release while its package builds, and GitHub refuses a runner now
and then. A batch in the merge queue installs lattice's environment in some thirty jobs, and only
one task runs actionlint (ADR-0017).
"""

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
WORKFLOWS = sorted((ROOT / ".github").rglob("*.yml"))


def _syncs(path: Path) -> list[str]:
    return re.findall(r"uv sync .*", path.read_text())


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_an_install_of_every_group_leaves_actionlint_out(path: Path) -> None:
    everything = [line for line in _syncs(path) if "--all-groups" in line]
    assert [line for line in everything if "--no-group workflows" not in line] == []


def test_the_workflows_install_the_environment() -> None:
    assert any("--all-groups" in line for path in WORKFLOWS for line in _syncs(path))


def test_actionlint_is_in_a_group_of_its_own() -> None:
    groups = tomllib.loads((ROOT / "pyproject.toml").read_text())["dependency-groups"]
    holders = [name for name, needs in groups.items() if "actionlint" in " ".join(needs)]
    assert holders == ["workflows"]
    assert len(groups["workflows"]) == 1
