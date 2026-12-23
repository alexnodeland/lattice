"""The Git hooks `make install` installs, in a repository with a linked worktree.

prek's own default in a linked worktree is hooks for that worktree alone, which need Git 2.54, so
`make install` failed there on macOS's Git. These run the Makefile's own command.
"""

import re
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent

CONFIG = """\
repos:
  - repo: local
    hooks:
      - id: refuse
        name: refuse
        entry: "false"
        language: system
        always_run: true
"""


def install_command(path: str) -> list[str]:
    """The `prek install` a file of the repository runs, with the Makefile's variables filled in."""
    (line,) = re.findall(r"^.*\brun prek install\b.*$", (ROOT / path).read_text(), re.MULTILINE)
    return shlex.split(line.replace("$(UV)", "uv"))


def git(where: Path, *args: str) -> subprocess.CompletedProcess[str]:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", *who, *args], cwd=where, capture_output=True, text=True, check=False
    )


@pytest.fixture
def checkouts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A repository with one commit, and a worktree of it."""
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREK_HOME", str(tmp_path / "prek"))
    main, linked = tmp_path / "main", tmp_path / "linked"
    main.mkdir()
    (main / ".pre-commit-config.yaml").write_text(CONFIG)
    for args in (
        ["init", "-q"],
        ["add", "."],
        ["commit", "-qm", "one"],
        ["worktree", "add", "-q", str(linked)],
    ):
        done = git(main, *args)
        assert done.returncode == 0, done.stderr
    return main, linked


def test_the_makefile_and_the_dev_container_install_the_same_hooks() -> None:
    assert install_command("Makefile") == install_command(".devcontainer/post-create.sh")


def test_hooks_installed_in_a_worktree_run_in_every_checkout(checkouts: tuple[Path, Path]) -> None:
    main, linked = checkouts
    done = subprocess.run(
        install_command("Makefile"), cwd=linked, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    for where in (main, linked):
        refused = git(where, "commit", "--allow-empty", "-m", "two")
        assert refused.returncode != 0
        assert "refuse" in refused.stdout + refused.stderr
