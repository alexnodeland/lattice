"""What Renovate may send to the merge queue without a person reading it (lattice ADR-0005).

`outcome` works out what an update ends up with, as Renovate does: each rule that matches it, in
order, sets what it names over what an earlier one set. Only the matchers `renovate.json` uses
are known here, and a rule with another fails the test rather than being passed over.
"""

import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
RULES: list[dict[str, Any]] = json.loads((ROOT / "renovate.json").read_text())["packageRules"]

USES = re.compile(r"^\s*(?:- )?uses: ([\w.-]+/[\w.-]+)[\w./-]*@", re.MULTILINE)
MATCHERS = {
    "matchManagers": "manager",
    "matchDatasources": "datasource",
    "matchUpdateTypes": "type",
    "matchDepTypes": "dep_type",
    "matchFileNames": "file",
    "matchPackageNames": "name",
    "matchDepNames": "name",
}


def matches(patterns: list[str], value: str) -> bool:
    """Whether a value is among the patterns: names, ``prefix/**``, or all but one (``!name``)."""
    if patterns[0].startswith("!"):
        return f"!{value}" not in patterns
    return any(p == value or (p.endswith("/**") and value.startswith(p[:-2])) for p in patterns)


def settings(update: dict[str, str]) -> dict[str, Any]:
    """The settings an update ends up with, of those the rules set."""
    found: dict[str, Any] = {}
    for rule in RULES:
        wanted = {key: value for key, value in rule.items() if key.startswith("match")}
        assert wanted.keys() <= MATCHERS.keys(), rule["description"]
        if all(matches(p, update.get(MATCHERS[key], "")) for key, p in wanted.items()):
            found |= rule
    return found


def outcome(update: dict[str, str]) -> tuple[str | None, list[str]]:
    """The group and the labels an update ends up with."""
    found = settings(update)
    return found.get("groupName"), found.get("labels", [])


def python(name: str, kind: str) -> dict[str, str]:
    return {"manager": "pep621", "datasource": "pypi", "name": name, "type": kind}


def web(name: str, kind: str) -> dict[str, str]:
    return {"manager": "bun", "datasource": "npm", "name": name, "type": kind}


def image(name: str, kind: str) -> dict[str, str]:
    return {"manager": "docker-compose", "datasource": "docker", "name": name, "type": kind}


def tool(name: str, kind: str) -> dict[str, str]:
    update = {"manager": "proto", "datasource": "github-releases", "file": ".prototools"}
    return {**update, "name": name, "type": kind}


def action(name: str, kind: str) -> dict[str, str]:
    update = {"manager": "github-actions", "datasource": "github-tags", "dep_type": "action"}
    return {**update, "name": name, "type": kind}


@pytest.mark.parametrize(
    ("update", "group"),
    [
        (python("fastapi", "minor"), "Python packages"),
        (web("react", "patch"), "web packages"),
        (web("@tanstack/react-router", "minor"), "TanStack Router"),
        (web("playwright", "minor"), "Playwright"),
        (action("actions/checkout", "digest"), "GitHub Actions"),
        (image("caddy", "patch"), "container images"),
        (image("moby/buildkit", "digest"), "container images"),
        (image("curlimages/curl", "minor"), "container images"),
        (tool("moon", "minor"), "tools"),
        (tool("uv", "patch"), "tools"),
    ],
)
def test_a_routine_update_is_queued(update: dict[str, str], group: str) -> None:
    assert outcome(update) == (group, ["queue"])
    # It opens even when the pull requests that wait for a person have taken every place.
    assert settings(update)["prConcurrentLimit"] == 0


@pytest.mark.parametrize(
    "update",
    [
        python("fastapi", "major"),
        web("react", "major"),
        web("@tanstack/react-router", "major"),
        web("playwright", "major"),
        web("bun", "patch"),
        action("actions/checkout", "major"),
        action("pypa/gh-action-pypi-publish", "patch"),
        image("caddy", "major"),
        image("python", "minor"),
        image("oven/bun", "minor"),
        image("grafana/tempo", "minor"),
        image("postgres", "digest"),
        image("clickhouse/clickhouse-server", "patch"),
        image("grafana/grafana", "patch"),
        image("langfuse/langfuse", "patch"),
        image("makeplane/plane-backend", "patch"),
        image("cgr.dev/chainguard/minio", "digest"),
        image("an/image-nobody-has-sorted", "patch"),
        tool("proto", "patch"),
        tool("tofu", "patch"),
        tool("uv", "major"),
    ],
)
def test_what_a_check_cant_vouch_for_waits(update: dict[str, str]) -> None:
    assert outcome(update)[1] == []


def test_the_oldest_python_supported_moves_by_hand() -> None:
    """`.python-version` is the oldest Python the packages support; an image's Python is its own."""
    oldest = {"manager": "pyenv", "datasource": "docker", "name": "python", "type": "minor"}
    assert settings(oldest)["enabled"] is False
    assert settings(image("python", "minor")).get("enabled", True) is True
    wanted = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["requires-python"]
    assert wanted == f">={(ROOT / '.python-version').read_text().strip()}"


def test_no_group_holds_both() -> None:
    """Renovate gives a group the labels of everything in it: one routine update queues it all."""
    named: dict[str, set[str]] = {"docker": {"new/image"}, "github-tags": {"new/action"}}
    for rule in RULES:
        source = "docker" if "docker" in rule.get("matchDatasources", []) else "github-tags"
        if source == "docker" or "github-actions" in rule.get("matchManagers", []):
            names = [name.lstrip("!") for name in rule.get("matchPackageNames", [])]
            named[source] |= {name.replace("/**", "/x") for name in names}
    router = ("@tanstack/react-router", "@tanstack/router-plugin", "@tanstack/router-generator")
    pages = ("react", "bun", "typescript", "playwright", "@playwright/test", *router)
    updates = [
        *(image(name, kind) for name in named["docker"] for kind in ("minor", "patch", "digest")),
        *(action(name, kind) for name in named["github-tags"] for kind in ("minor", "digest")),
        *(web(name, kind) for name in pages for kind in ("minor", "patch")),
        *(tool(name, "minor") for name in ("bun", "moon", "proto", "tflint", "tofu", "uv")),
        python("fastapi", "minor"),
    ]
    queued: dict[str | None, set[bool]] = {}
    for update in updates:
        group, labels = outcome(update)
        queued.setdefault(group, set()).add(bool(labels))
    assert len(queued) > 8
    assert queued.pop(None) == {False}
    assert [group for group, both in queued.items() if len(both) > 1] == []


def jobs_on_every_pull_request(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    """The jobs a pull request that touches `.github/` alone runs, as an actions update's does.

    CI skips a job that asks whether a package is affected, and one that needs a job so skipped.
    """
    skipped = ["affected.outputs"]
    jobs: dict[str, dict[str, Any]] = workflow["jobs"]
    while more := [
        name
        for name, job in jobs.items()
        if f"{name}.result" not in skipped
        and any(f"needs.{reason}" in str(job.get("if", "")) for reason in skipped)
    ]:
        skipped += [f"{name}.result" for name in more]
    return [job for name, job in jobs.items() if f"{name}.result" not in skipped]


def test_an_action_no_passing_check_runs_waits_for_a_person() -> None:
    """Its checks would pass whatever the update does, and a release could be its first run."""
    used: set[str] = set()
    checked: set[str] = set()
    for path in (ROOT / ".github").rglob("*.yml"):
        text = path.read_text()
        used |= set(USES.findall(text))
        if path.name == "action.yml":
            checked |= set(USES.findall(text))
        elif re.search(r"^  pull_request:", text, re.MULTILINE):
            for job in jobs_on_every_pull_request(yaml.safe_load(text)):
                steps = [job, *job.get("steps", [])]
                ran = [step for step in steps if "failure()" not in str(step.get("if", ""))]
                names = [
                    re.match(r"[\w.-]+/[\w.-]+", step["uses"]) for step in ran if "uses" in step
                ]
                checked |= {name[0] for name in names if name}
    assert "actions/checkout" in checked
    (rule,) = [rule for rule in RULES if rule.get("groupName") == "unchecked actions"]
    assert rule["matchPackageNames"] == sorted(used - checked)
    assert rule["labels"] == []
