"""Workflows: the spec, its references, its conditions and its static checks."""

import json
import re
from collections.abc import Collection
from datetime import timedelta
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from reflexr.core import (
    AgentTaskStep,
    Budget,
    Workflow,
    WorkflowCondition,
    check_workflow,
    matches,
    value_refs,
)
from reflexr.core.conditions import Filter, WhereFilter
from reflexr.core.evaluation import holds
from reflexr.core.workflows import WORKFLOW_NAME
from tests.core.test_conformance import PREDICATES, envelope

RULE_NAME = r"^[a-z][a-z0-9_]*:[a-z0-9][a-z0-9._-]*$"
CONDITION: TypeAdapter[WorkflowCondition] = TypeAdapter(WorkflowCondition)


def step(id: str = "triage", /, **fields: Any) -> dict[str, Any]:
    return {"kind": "agent_task", "id": id, "agent": "triager", "task": "Triage it.", **fields}


def spec(**fields: Any) -> dict[str, Any]:
    return {
        "name": "ops:incident",
        "title": "Handle an incident",
        "description": "Triage an alert.",
        "inputs": {"type": "object", "properties": {"service": {"type": "string"}}},
        "steps": [step()],
        "budget": {"tokens": 1000},
        "timeout": "PT1H",
        **fields,
    }


class Fake:
    """A catalog of one agent, two capabilities and a cap on tokens."""

    def __init__(self, *, enabled: bool = True, agent: bool = True) -> None:
        self.on = enabled
        self.agent = agent

    def has_agent(self, handle: str) -> bool:
        return self.agent and handle == "triager"

    def agent_capabilities(self, handle: str) -> Collection[str]:
        return ["relayr.mark_ready"]

    def capabilities(self) -> Collection[str]:
        return ["relayr.mark_ready", "relayr.close"]

    def enabled(self, capability: str) -> bool:
        return self.on

    def cap(self) -> Budget:
        return Budget(tokens=5000)


def problems(
    document: dict[str, Any], catalog: Fake | None = None
) -> list[tuple[str, tuple[Any, ...]]]:
    found = check_workflow(Workflow.model_validate(document), catalog or Fake())
    return [(p.type, p.loc) for p in found]


# ─── the models ──────────────────────────────────────────────────────────────


def test_a_workflow_round_trips_through_its_json() -> None:
    document = spec(
        steps=[
            step(
                **{"with": {"service": "inputs.service"}},
                may=[{"capability": "relayr.mark_ready", "max_calls": 1}],
                when={"kind": "where", "field": "inputs.service", "op": "exists", "value": True},
            )
        ],
        outputs={"summary": "steps.triage.output.summary"},
    )
    workflow = Workflow.model_validate(document)
    first = workflow.steps[0]
    assert isinstance(first, AgentTaskStep)
    assert first.with_ == {"service": "inputs.service"}
    assert first.output["required"] == ["summary"], "the default output is a summary"
    dumped = json.loads(workflow.model_dump_json())
    assert dumped["steps"][0]["with"] == {"service": "inputs.service"}, "dumped by its alias"
    assert Workflow.model_validate(dumped) == workflow
    assert workflow.timeout == timedelta(hours=1)


@pytest.mark.parametrize(
    "document",
    [
        spec(steps=[]),
        spec(name="incident"),
        spec(title=""),
        spec(timeout="PT0S"),
        spec(extra=1),
        spec(outputs={"x": "steps/x"}),
        spec(budget={"tokens": 0}),
        spec(steps=[step("Triage")]),
        spec(steps=[step(kind="code")]),
        spec(steps=[step(task="")]),
        spec(steps=[step(**{"with": {"x": "a b"}})]),
        spec(steps=[step(may=[{"capability": "mark_ready"}])]),
        spec(steps=[step(when={"kind": "on", "types": ["app:x"]})]),
        spec(steps=[step(when={"kind": "predicate", "name": "p"})]),
    ],
)
def test_a_workflow_that_breaks_the_schema_is_refused(document: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Workflow.model_validate(document)


def test_names_are_qualified_as_rules_are() -> None:
    for name in ("ops:incident", "a:b.c-d_e"):
        assert re.fullmatch(WORKFLOW_NAME, name)
        assert re.fullmatch(RULE_NAME, name)
    for name in ("incident", "Ops:x", ":x", "ops:"):
        assert not re.fullmatch(WORKFLOW_NAME, name)


# ─── references in value fields ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "refs"),
    [
        ({"ref": "steps.triage.output.service"}, ["steps.triage.output.service"]),
        ("steps.fix.output.change_request", []),
        (
            {"a": [{"ref": "inputs.x"}, 1, "text"], "b": {"c": {"ref": "run.id"}}},
            ["inputs.x", "run.id"],
        ),
        ({"literal": {"ref": "inputs.x"}}, []),
        ({"ref": "inputs.x", "other": 1}, []),
        ({"ref": 3}, []),
        (None, []),
    ],
)
def test_only_an_object_of_one_ref_key_is_a_reference(value: Any, refs: list[str]) -> None:
    assert list(value_refs(value)) == refs


# ─── conditions over the run document ────────────────────────────────────────

# One set of cases, run on an event's fields by a rule's filter and on a run document by a
# workflow's condition, so the shared language can't drift.
CASES: list[tuple[dict[str, Any], dict[str, Any], bool]] = [
    ({"kind": "where", "field": "severity", "op": "ge", "value": 7}, {"severity": 9}, True),
    ({"kind": "where", "field": "severity", "op": "ge", "value": 7}, {"severity": "9"}, False),
    ({"kind": "where", "field": "missing", "op": "eq", "value": 1}, {"severity": 9}, False),
    ({"kind": "where", "field": "missing", "op": "exists", "value": False}, {}, True),
    (
        {"kind": "where", "field": "service", "op": "eq", "to_field": "owner"},
        {"service": "a", "owner": "a"},
        True,
    ),
    (
        {"kind": "where", "field": "service", "op": "eq", "to_field": "owner"},
        {"service": "a", "owner": "b"},
        False,
    ),
    (
        {"kind": "where", "field": "service", "op": "ne", "to_field": "owner"},
        {"service": "a", "owner": "b"},
        True,
    ),
    (
        {"kind": "where", "field": "service", "op": "eq", "to_field": "owner"},
        {"service": "a"},
        False,
    ),
    ({"kind": "where", "field": "service", "op": "eq", "to_field": "owner"}, {"owner": "a"}, False),
    (
        {"kind": "where", "field": "severity", "op": "gt", "to_field": "floor"},
        {"severity": 3, "floor": 2},
        True,
    ),
    (
        {"kind": "where", "field": "severity", "op": "gt", "to_field": "floor"},
        {"severity": 3, "floor": "2"},
        False,
    ),
    (
        {"kind": "where", "field": "service", "op": "in", "to_field": "owners"},
        {"service": "a", "owners": ["a"]},
        True,
    ),
    (
        {"kind": "where", "field": "service", "op": "in", "to_field": "owners"},
        {"service": "a", "owners": "a"},
        False,
    ),
    (
        {"kind": "where", "field": "message", "op": "matches", "to_field": "pattern"},
        {"message": "boom", "pattern": "^bo"},
        True,
    ),
    (
        {"kind": "where", "field": "tags", "op": "contains", "to_field": "tag"},
        {"tags": ["x"], "tag": "x"},
        True,
    ),
    (
        {
            "kind": "all",
            "of": [
                {"kind": "where", "field": "a", "op": "eq", "value": 1},
                {"kind": "not", "filter": {"kind": "where", "field": "b", "op": "eq", "value": 2}},
            ],
        },
        {"a": 1, "b": 3},
        True,
    ),
    (
        {
            "kind": "any",
            "of": [
                {"kind": "where", "field": "a", "op": "eq", "value": 1},
                {"kind": "where", "field": "b", "op": "eq", "value": 2},
            ],
        },
        {"a": 0, "b": 0},
        False,
    ),
]


@pytest.mark.parametrize(("condition", "data", "expected"), CASES)
def test_a_rule_and_a_workflow_compare_alike(
    condition: dict[str, Any], data: dict[str, Any], expected: bool
) -> None:
    assert holds(CONDITION.validate_python(condition), data) is expected
    event = envelope({"seq": 1, "at": 0, "event": {"type": "app:unregistered", **data}})
    assert matches(TypeAdapter(Filter).validate_python(condition), event, PREDICATES) is expected


def test_to_field_excludes_value() -> None:
    for bad in (
        {"field": "a", "op": "eq", "to_field": "b", "value": 1},
        {"field": "a", "op": "exists", "to_field": "b"},
        {"field": "a", "op": "eq", "to_field": "not a path"},
    ):
        with pytest.raises(ValidationError):
            WhereFilter.model_validate({"kind": "where", **bad})


def test_a_rule_that_does_not_use_to_field_keeps_its_json() -> None:
    plain = WhereFilter(field="a", op="eq", value=1)
    assert "to_field" not in plain.model_dump(mode="json")
    used = WhereFilter(field="a", op="eq", to_field="b")
    assert used.model_dump(mode="json")["to_field"] == "b"
    assert WhereFilter.model_validate(used.model_dump(mode="json")) == used


def test_a_rule_compares_two_fields_of_one_event() -> None:
    event = envelope(
        {
            "seq": 1,
            "at": 0,
            "event": {"type": "app:service.error", "service": "auth", "message": "auth"},
        }
    )
    same = WhereFilter(field="service", op="eq", to_field="message")
    other = WhereFilter(field="service", op="eq", to_field="region")
    absent = WhereFilter(field="service", op="eq", to_field="nowhere")
    assert matches(same, event, PREDICATES)
    assert not matches(other, event, PREDICATES)
    assert not matches(absent, event, PREDICATES)


# ─── check_workflow ──────────────────────────────────────────────────────────


def test_a_sound_workflow_has_no_problems() -> None:
    document = spec(
        steps=[
            step(**{"with": {"service": "inputs.service", "alert": "trigger.event.message"}}),
            step(
                "fix",
                **{"with": {"found": "steps.triage.output.summary"}},
                may=[{"capability": "relayr.mark_ready"}],
                when={
                    "kind": "where",
                    "field": "steps.triage.status",
                    "op": "eq",
                    "value": "succeeded",
                },
                budget={"tokens": 100},
            ),
        ],
        outputs={"result": "steps.fix.output.summary"},
    )
    assert problems(document) == []


def test_a_step_id_is_declared_once() -> None:
    assert problems(spec(steps=[step(), step()])) == [("duplicate_step", ("steps", 1, "id"))]


def test_references_start_at_a_root_and_name_a_step_before() -> None:
    document = spec(
        steps=[
            step(
                "a",
                **{
                    "with": {
                        "bad_root": "item.x",
                        "no_step": "steps.nope.output",
                        "no_part": "steps.a",
                        "wrong_part": "steps.b.result",
                        "self": "steps.a.output.x",
                        "later": "steps.b.output.x",
                    }
                },
            ),
            step("b"),
        ],
        outputs={"missing": "steps.c.output", "fine": "steps.b.status"},
    )
    assert problems(document) == [
        ("unknown_ref", ("steps", 0, "with", "bad_root")),
        ("unknown_ref", ("steps", 0, "with", "no_step")),
        ("unknown_ref", ("steps", 0, "with", "no_part")),
        ("unknown_ref", ("steps", 0, "with", "wrong_part")),
        ("forward_ref", ("steps", 0, "with", "self")),
        ("forward_ref", ("steps", 0, "with", "later")),
        ("unknown_ref", ("outputs", "missing")),
    ]


def test_a_condition_is_checked_to_its_leaves() -> None:
    where = {"kind": "where", "field": "steps.b.output.x", "op": "eq", "to_field": "item.y"}
    document = spec(
        steps=[
            step(
                "a",
                when={
                    "kind": "all",
                    "of": [
                        {"kind": "any", "of": [where]},
                        {
                            "kind": "not",
                            "filter": {
                                "kind": "where",
                                "field": "inputs.x",
                                "op": "exists",
                                "value": True,
                            },
                        },
                    ],
                },
            ),
            step("b"),
        ]
    )
    assert problems(document) == [
        ("forward_ref", ("steps", 0, "when", "of", 0, "of", 0, "field")),
        ("unknown_ref", ("steps", 0, "when", "of", 0, "of", 0, "to_field")),
    ]


def test_an_agent_and_its_capabilities_must_exist_and_be_on() -> None:
    document = spec(
        steps=[
            step(
                may=[
                    {"capability": "relayr.nothing"},
                    {"capability": "relayr.close"},
                    {"capability": "relayr.mark_ready"},
                ]
            )
        ]
    )
    assert problems(document) == [
        ("unknown_capability", ("steps", 0, "may", 0, "capability")),
        ("not_enabled", ("steps", 0, "may", 1, "capability")),
    ], "the agent isn't given close, and mark_ready is fine"
    assert problems(document, Fake(enabled=False)) == [
        ("unknown_capability", ("steps", 0, "may", 0, "capability")),
        ("not_enabled", ("steps", 0, "may", 1, "capability")),
        ("not_enabled", ("steps", 0, "may", 2, "capability")),
    ]
    assert problems(document, Fake(agent=False)) == [
        ("unknown_agent", ("steps", 0, "agent")),
        ("unknown_capability", ("steps", 0, "may", 0, "capability")),
    ], "with no agent, there is no list to hold a capability against"


def test_a_budget_stays_within_the_settings_caps() -> None:
    document = spec(
        budget={"tokens": 6000, "seconds": 10},
        steps=[step(budget={"tokens": 5001}), step("b", budget={"tokens": 5000})],
    )
    assert problems(document) == [
        ("over_cap", ("steps", 0, "budget", "tokens")),
        ("over_cap", ("budget", "tokens")),
    ]


def test_problems_come_with_their_messages() -> None:
    found = check_workflow(Workflow.model_validate(spec(steps=[step(), step()])), Fake())
    assert found == ["step 'triage' is declared twice"]
