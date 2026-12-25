"""Settings' wire forms, and how a person's layers are worked out (grantr ADR-0044)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from grantr.core import SettingRow, User
from grantr.core.settings import kind, person_state, resolved, same, state, wire
from lattice_core.settings import (
    COMPACT_AT,
    COMPACT_AUTO,
    CONTEXT_MAX,
    KNOWN_SETTINGS,
    AmountMap,
    Choice,
    IntRange,
    Setting,
    context_max,
)

AUTO = KNOWN_SETTINGS[COMPACT_AUTO]
AT = KNOWN_SETTINGS[COMPACT_AT]
MAX = context_max(["a/m", "b/m"], high=100)
DRINK = Setting(
    "drink",
    Choice(("tea", "coffee", "water")),
    default="tea",
    lowest="person",
    description="What to drink.",
    labels={"tea": "With milk"},
    fails_to="base",
    rule="nearest",
)
NOW = datetime(2026, 12, 24, tzinfo=UTC)


def _row(value: Any, version: int = 1) -> SettingRow:
    return SettingRow(value=value, version=version, by=User(id="p"), at=NOW)


def test_each_kind_is_described_as_json_carries_it() -> None:
    assert kind(AUTO).model_dump(exclude_none=True) == {"type": "switch", "rule": "narrows"}
    assert kind(AT).model_dump(exclude_none=True) == {
        "type": "int_range",
        "low": 20,
        "high": 95,
        "rule": "narrows",
    }
    assert kind(DRINK).model_dump(exclude_none=True) == {
        "type": "choice",
        "universe": ["tea", "coffee", "water"],
        "labels": {"tea": "With milk"},
        "rule": "nearest",
    }
    named = MAX.__class__(
        MAX.key, MAX.kind, MAX.default, "person", MAX.description, labels={"a/m": "Fast"}
    )
    assert kind(named).model_dump(exclude_none=True) == {
        "type": "amounts",
        "low": 1,
        "high": 100,
        "universe": ["a/m", "b/m"],
        "labels": {"a/m": "Fast"},
        "rule": "narrows",
    }


def test_a_value_is_carried_as_json_does() -> None:
    assert wire(True) is True
    assert wire(5) == 5
    assert wire("tea") == "tea"
    assert wire(("a", "b")) == ["a", "b"]
    assert wire(AmountMap({"a/m": 3})) == {"a/m": 3}


def test_a_row_keeps_a_bool_a_number_and_an_object_each_as_it_is() -> None:
    assert _row(True).value is True
    assert _row(1).value == 1
    assert _row(1).value is not True
    assert _row({"a/m": 3}).value == {"a/m": 3}
    assert _row(["a"]).value == ["a"]
    assert _row("tea").value == "tea"
    with pytest.raises(ValidationError):
        _row({"a/m": "3"})


def test_a_switch_is_never_the_number_one() -> None:
    assert same(True, True)
    assert not same(True, 1)
    assert not same(0, False)
    assert same(3, 3)
    assert not same(3, 4)
    assert same(None, None)
    assert same(["a"], ["a"])
    assert same(AmountMap({"a": 1}), AmountMap({"a": 1}))
    assert not same(("a",), ["a"])


def test_what_a_stored_row_keeps_of_each_kind_is_flagged_when_it_differs() -> None:
    clamped = state(AUTO, operator=None, tenant=_row(1), workspace=None, in_workspace=False).tenant
    assert clamped is not None
    assert (clamped.value, clamped.clamped) == (1, True), "a number stored under a switch is off"
    fine = state(AUTO, operator=None, tenant=_row(False), workspace=None, in_workspace=False)
    assert fine.tenant is not None
    assert (fine.tenant.clamped, fine.effective) == (False, False)
    zero = state(AUTO, operator=None, tenant=_row(0), workspace=None, in_workspace=False)
    assert zero.tenant is not None
    assert zero.tenant.clamped is True, "0 is not off"
    amounts = state(
        MAX,
        operator=None,
        tenant=_row({"a/m": 500, "gone": 3}),
        workspace=None,
        in_workspace=False,
    )
    assert amounts.tenant is not None
    assert (amounts.tenant.clamped, amounts.effective) == (True, {"a/m": 100})
    plain = state(MAX, operator=None, tenant=_row({"a/m": 5}), workspace=None, in_workspace=False)
    assert plain.tenant is not None
    assert plain.tenant.clamped is False
    odd = state(MAX, operator=None, tenant=_row(["a/m"]), workspace=None, in_workspace=False)
    assert odd.tenant is not None
    assert odd.tenant.clamped is True, "a list is no amounts: the floor applies"


def test_a_person_is_the_last_layer_and_each_layer_narrows() -> None:
    value = resolved(AT, operator=90, tenant=_row(70), workspace=_row(60), person=_row(50))
    assert value == 50
    assert resolved(AT, operator=90, tenant=_row(70), workspace=_row(40), person=_row(50)) == 40
    assert resolved(AT, operator=None, tenant=None, workspace=None, person=None) == 80
    unset = _row(None, version=2)
    assert resolved(AT, operator=None, tenant=unset, workspace=unset, person=unset) == 80
    assert resolved(AUTO, operator=None, tenant=None, workspace=None, person=_row(False)) is False
    assert resolved(AUTO, operator=False, tenant=None, workspace=None, person=_row(True)) is False


def test_a_persons_own_state_is_the_ceiling_their_tenant_sets_and_their_own_row() -> None:
    mine = person_state(AT, operator=90, tenant=_row(70, 3), person=_row(50, 2))
    assert (mine.ceiling, mine.ceiling_set_by, mine.effective, mine.version) == (
        70,
        "tenant",
        50,
        2,
    )
    assert mine.person is not None
    assert (mine.person.value, mine.person.clamped) == (50, False)
    operators = person_state(AT, operator=90, tenant=None, person=None)
    assert (operators.ceiling, operators.ceiling_set_by, operators.person) == (90, "operator", None)
    assert operators.version == 0
    default = person_state(AT, operator=None, tenant=_row(80), person=None)
    assert (default.ceiling, default.ceiling_set_by) == (80, "default"), "no narrower than it was"
    over = person_state(AT, operator=None, tenant=None, person=_row(90))
    assert over.person is not None
    assert (over.person.clamped, over.effective) == (True, 80), "above the default"
    low = person_state(AT, operator=60, tenant=None, person=_row(90))
    assert low.person is not None
    assert (low.person.clamped, low.effective) == (True, 60)
    assert "tenant" not in mine.model_dump(), "nothing of the admin's layers but the ceiling"
    assert CONTEXT_MAX == "context-max"


def test_a_preference_is_the_nearest_layers_and_no_layer_bounds_it() -> None:
    """Which way a chat is compacted lets nobody do more, so a person has theirs (ADR-0052)."""
    cups = Setting(
        "cups", IntRange(1, 9), 3, "person", "How many.", fails_to="base", rule="nearest"
    )
    for setting, tenant, workspace, person in ((DRINK, "tea", "water", "coffee"), (cups, 2, 1, 9)):
        rows = {"tenant": _row(tenant), "workspace": _row(workspace), "person": _row(person)}
        assert resolved(setting, operator=None, **rows) == person
        assert resolved(setting, operator=None, **(rows | {"person": None})) == workspace
        assert resolved(setting, operator=None, **(rows | {"person": _row(None)})) == workspace
        at = state(
            setting,
            operator=None,
            tenant=rows["tenant"],
            workspace=rows["workspace"],
            in_workspace=True,
        )
        assert (at.effective, at.ceiling) == (workspace, tenant)
        assert at.workspace is not None
        assert not at.workspace.clamped
        own = person_state(setting, operator=None, tenant=rows["tenant"], person=rows["person"])
        assert (own.effective, own.ceiling) == (person, tenant)
        assert own.person is not None
        assert not own.person.clamped


def test_a_stored_choice_that_is_no_longer_one_is_shown_as_clamped() -> None:
    gone = state(DRINK, operator=None, tenant=_row("juice"), workspace=None, in_workspace=False)
    assert gone.tenant is not None
    assert (gone.tenant.value, gone.tenant.clamped, gone.effective) == ("juice", True, "tea")
