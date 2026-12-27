"""ci.yml's two steps (ADR-0045): which jobs each kind of pull request runs, which it may skip,
and that the merge queue merges only on a run of the full jobs.

The `if:` of each job and CI's `allowed-skips` are evaluated as Actions evaluates them, a skipped
job skipping what needs it included: two jobs were skipped on every pull request for two months,
and CI, which allowed it, stayed green."""

import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
JOBS: dict[str, Any] = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]

STANDARD = {"ubuntu-latest", "ubuntu-24.04", "ubuntu-24.04-arm"}
"""The runners the workflows may ask for. GitHub's standard runners are free for a public
repository; its larger ones are billed even there."""

FULL = {
    "images",
    "thin-images",
    "files",
    "install",
    "umami-retention",
    "release-images",
    "acceptance",
    "template",
    "smoke",
}
"""The jobs that build images or start containers: on a batch, or a `full-ci` label, alone."""

TOKEN = re.compile(r"\s*('[^']*'|&&|\|\||==|!=|[!(),]|[\w.-]+)")


class Expression:
    """An Actions expression, of the few operators and functions ci.yml uses."""

    def __init__(self, text: str, names: Mapping[str, str]) -> None:
        self.tokens = TOKEN.findall(text)
        assert "".join(self.tokens) == re.sub(r"\s(?=(?:[^']*'[^']*')*[^']*$)", "", text), text
        self.names = names

    def value(self) -> str | bool:
        found = self.either()
        assert not self.tokens
        return found

    def take(self, token: str) -> bool:
        if self.tokens and self.tokens[0] == token:
            self.tokens.pop(0)
            return True
        return False

    def either(self) -> str | bool:
        left = self.both()
        while self.take("||"):
            right = self.both()
            left = left or right
        return left

    def both(self) -> str | bool:
        left = self.compared()
        while self.take("&&"):
            right = self.compared()
            left = left and right
        return left

    def compared(self) -> str | bool:
        left = self.one()
        if self.take("=="):
            return left == self.one()
        if self.take("!="):
            return left != self.one()
        return left

    def one(self) -> str | bool:
        if self.take("!"):
            return not self.one()
        if self.take("("):
            inner = self.either()
            assert self.take(")")
            return inner
        token = self.tokens.pop(0)
        if token.startswith("'"):
            return token[1:-1]
        if not self.take("("):
            return self.names.get(token, "")
        given: list[str | bool] = []
        while not self.take(")"):
            given.append(self.either())
            self.take(",")
        if token == "startsWith":
            return str(given[0]).startswith(str(given[1]))
        return {"always": True, "cancelled": False}[token]


def filled(template: str, names: Mapping[str, str]) -> str:
    """A string with each `${{ }}` in it evaluated."""
    return re.sub(
        r"\$\{\{(.*?)\}\}", lambda found: str(Expression(found[1], names).value()), template
    )


def needs(name: str) -> list[str]:
    given = JOBS[name].get("needs", [])
    return [given] if isinstance(given, str) else given


def ancestors(name: str) -> set[str]:
    return {each for need in needs(name) for each in {need} | ancestors(need)}


PERSON = {
    "github.event.pull_request.user.login": "someone",
    "github.event.pull_request.head.repo.full_name": "alexnodeland/lattice",
    "github.repository": "alexnodeland/lattice",
    "github.head_ref": "fix/something",
}
BATCH = PERSON | {
    "github.event.pull_request.user.login": "mergify[bot]",
    "github.head_ref": "mergify/merge-queue/a-batch",
}
RELEASE = PERSON | {
    "github.event.pull_request.user.login": "alexnodeland-lattice[bot]",
    "github.head_ref": "release-please--branches--main",
}
CHECKS = {"affected", "check", "check-web", "tests", "gotrue", "ci"}
PACKAGE = {"specs", "floors", "aws"}
REVIEW = {"dependency-review", "osv"}


def outputs(**given: str) -> dict[str, str]:
    """What Affected and Release images answer, by output."""
    where = {"built": "release-images", "light": "release-pr"}
    return {f"needs.{where.get(k, 'affected')}.outputs.{k}": v for k, v in given.items()}


CASES = {
    "a pull request": (
        PERSON | outputs(packages="true", full="false"),
        CHECKS | PACKAGE | REVIEW,
    ),
    "a pull request of lattice's docs": (
        PERSON | outputs(packages="false", full="false"),
        CHECKS | REVIEW,
    ),
    "one labelled full-ci": (
        PERSON | outputs(packages="true", full="true", tier2="true", built="true"),
        CHECKS | PACKAGE | REVIEW | FULL | {"aws-tier2", "release-images-publish"},
    ),
    "a batch": (
        BATCH | outputs(packages="true", full="true"),
        CHECKS | PACKAGE | FULL | {"full-ci"},
    ),
    "a batch that changes the recipe and the images": (
        BATCH | outputs(packages="true", full="true", tier2="true", built="true"),
        CHECKS | PACKAGE | FULL | {"aws-tier2", "release-images-publish", "full-ci"},
    ),
    "a batch of lattice's docs": (
        BATCH | outputs(packages="false", full="false"),
        CHECKS | {"full-ci"},
    ),
    "a release's diff alone": (
        RELEASE | outputs(light="true"),
        {"release-pr", "ci"} | REVIEW,
    ),
    "a release's pull request that changes more": (
        RELEASE | outputs(packages="true", full="false"),
        {"release-pr"} | CHECKS | PACKAGE | REVIEW,
    ),
}


def ran(names: Mapping[str, str]) -> set[str]:
    """The jobs that run, each succeeding, given what the event and the jobs' outputs are."""
    found: set[str] = set()
    known = dict(names)
    pending = list(JOBS)
    while pending:
        name = next(each for each in pending if not set(needs(each)) & set(pending))
        pending.remove(name)
        condition = str(JOBS[name].get("if", "")).removeprefix("${{").removesuffix("}}").strip()
        # Without a status function, Actions adds success(), false once any job above was skipped.
        stated = re.search(r"\b(always|cancelled|failure|success)\(\)", condition)
        runs = bool(Expression(condition, known).value()) if condition else True
        if runs and (stated or ancestors(name) <= found):
            found.add(name)
        known[f"needs.{name}.result"] = "success" if name in found else "skipped"
    return found


def skippable(names: Mapping[str, str]) -> set[str]:
    listed = filled(JOBS["ci"]["steps"][0]["with"]["allowed-skips"], names)
    return {each.strip() for each in listed.split(",")}


@pytest.mark.parametrize("case", CASES)
def test_each_kind_of_pull_request_runs_its_jobs_and_may_skip_only_the_rest(case: str) -> None:
    names, expected = CASES[case]
    assert ran(names) == expected
    # A release's own job skipped by mistake skips nothing else, so it may always be.
    assert skippable(names) - {"release-pr"} == set(JOBS) - expected - {"release-pr", "full-ci"}


def test_ci_waits_for_every_job_but_the_one_that_waits_for_it() -> None:
    assert set(needs("ci")) == set(JOBS) - {"ci", "full-ci"}


def test_only_the_queues_own_batch_has_a_full_ci_to_merge_on() -> None:
    elsewhere = {"github.event.pull_request.head.repo.full_name": "someone/lattice"}
    assert "full-ci" in ran(BATCH)
    for names in (PERSON, RELEASE, BATCH | elsewhere, PERSON | {"github.head_ref": "mergify/x"}):
        assert "full-ci" not in ran(names)
    queue = yaml.safe_load((ROOT / ".mergify.yml").read_text())["queue_rules"][0]
    assert f"check-success = {JOBS['full-ci']['name']}" in queue["merge_conditions"]


def bash(script: str, env: dict[str, str]) -> int:
    """A step's script, run as Actions runs `shell: bash`."""
    command = [shutil.which("bash") or "bash", "--noprofile", "--norc", "-eo", "pipefail", "-c"]
    return subprocess.run([*command, script], env=env, check=False, capture_output=True).returncode


@pytest.mark.parametrize(
    ("packages", "batch", "gh", "expected"),
    [
        ("true", "true", "exit 1", "full=true\n"),
        ("true", "false", "echo bug; echo full-ci", "full=true\n"),
        ("true", "false", "echo not-full-ci; echo queue", "full=false\n"),
        ("true", "false", "true", "full=false\n"),
        ("false", "true", "exit 1", "full=false\n"),
        ("false", "false", "echo full-ci", "full=false\n"),
        ("true", "false", "exit 1", None),
    ],
)
def test_the_full_jobs_run_on_a_batch_or_a_label_and_a_label_unread_fails(
    tmp_path: Path, packages: str, batch: str, gh: str, expected: str | None
) -> None:
    fake = tmp_path / "gh"
    fake.write_text(f"#!/bin/sh\n{gh}\n")
    fake.chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    script = next(s["run"] for s in JOBS["affected"]["steps"] if s.get("id") == "full")
    env = {
        "PATH": f"{tmp_path}:/usr/bin:/bin",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "alexnodeland/lattice",
        "PULL_REQUEST": "1",
        "PACKAGES": packages,
        "QUEUE_BATCH": batch,
    }
    assert (bash(script, env) == 0) is (expected is not None)
    assert output.read_text() == (expected or "")


@pytest.mark.parametrize(
    ("ci", "packages", "full", "passes"),
    [
        ("success", "true", "true", True),
        ("success", "false", "false", True),
        ("success", "true", "false", False),
        ("success", "true", "", False),
        ("success", "", "", False),
        ("failure", "true", "true", False),
        ("skipped", "true", "true", False),
    ],
)
def test_full_ci_passes_only_when_ci_did_with_the_full_jobs(
    ci: str, packages: str, full: str, passes: bool
) -> None:
    script = JOBS["full-ci"]["steps"][0]["run"]
    env = {"PATH": "/usr/bin:/bin", "CI": ci, "PACKAGES": packages, "FULL": full}
    assert (bash(script, env) == 0) is passes


def runners(job: Mapping[str, Any]) -> set[str]:
    """The runners a job asks for, each of its matrix's if it names one."""
    asked = str(job["runs-on"])
    named = re.fullmatch(r"\$\{\{ matrix\.(\w+) \}\}", asked)
    if named is None:
        return {asked}
    return {str(row[named[1]]) for row in job["strategy"]["matrix"]["include"]}


@pytest.mark.parametrize(
    "workflow", sorted((ROOT / ".github/workflows").glob("*.yml")), ids=lambda path: path.name
)
def test_a_workflow_runs_only_on_runners_that_are_free_here_and_keeps_its_files_a_week(
    workflow: Path,
) -> None:
    for name, job in yaml.safe_load(workflow.read_text())["jobs"].items():
        if "uses" in job:
            continue
        assert runners(job) <= STANDARD, name
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/upload-artifact@"):
                assert 1 <= step["with"]["retention-days"] <= 7, f"{name}: {step['with']['name']}"
