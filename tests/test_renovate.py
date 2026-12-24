"""What Renovate may send to the merge queue without a person reading it (lattice ADR-0005)."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
USES = re.compile(r"^\s*(?:- )?uses: ([\w.-]+/[\w.-]+)[\w./-]*@", re.MULTILINE)


def rules() -> list[dict[str, object]]:
    return json.loads((ROOT / "renovate.json").read_text())["packageRules"]


def group(name: str) -> dict[str, object]:
    (rule,) = [rule for rule in rules() if rule.get("groupName") == name]
    return rule


def test_an_action_no_pull_request_runs_waits_for_a_person() -> None:
    """Its checks would pass whatever the update does, and a release would be its first run."""
    checked: set[str] = set()
    unchecked: set[str] = set()
    for path in [
        *(ROOT / ".github/workflows").glob("*.yml"),
        *(ROOT / ".github/actions").glob("*/action.yml"),
    ]:
        text = path.read_text()
        run = path.name == "action.yml" or re.search(r"^  pull_request:", text, re.MULTILINE)
        (checked if run else unchecked).update(USES.findall(text))
    assert checked
    assert group("unchecked actions")["matchPackageNames"] == sorted(unchecked - checked)


def test_only_the_weekly_groups_are_queued() -> None:
    queued = {rule.get("groupName") for rule in rules() if rule.get("labels") == ["queue"]}
    assert queued == {"Python packages", "web packages", "GitHub Actions", "container images"}


def test_a_group_that_waits_says_so_after_the_group_it_leaves() -> None:
    """The last rule to match sets the group and its labels, so these come after the queued ones."""
    names = [rule.get("groupName") for rule in rules()]
    last_queued = names.index("container images")
    for name in ("databases", "unchecked actions", "Bun", "Langfuse", "Plane"):
        assert group(name)["labels"] == []
        assert names.index(name) > last_queued
