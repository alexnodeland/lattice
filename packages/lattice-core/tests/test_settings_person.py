"""A person's own layer, and the switch and the amounts a chat's settings need (ADR-0051)."""

from typing import cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lattice_core.settings import (
    CHAT_NAME,
    COMPACT_AT,
    COMPACT_AUTO,
    COMPACT_HOW,
    COMPACT_KEEP,
    CONTEXT_MAX,
    KNOWN_SETTINGS,
    TIERS,
    TURN_REQUESTS,
    AmountMap,
    Amounts,
    FailedRead,
    IntRange,
    PersonSettings,
    Setting,
    Settings,
    SettingsDefaults,
    Subset,
    Superset,
    Switch,
    context_max,
    failed_read,
    floor,
    registry,
)

MODELS = ("anthropic/fast", "openai/gpt-5.2")
MAX = context_max(MODELS, high=200_000)
AUTO = KNOWN_SETTINGS[COMPACT_AUTO]
AT = KNOWN_SETTINGS[COMPACT_AT]
SPREAD = registry(*KNOWN_SETTINGS.values(), MAX)
FAST, GPT = MODELS


def test_a_person_is_the_lowest_tier() -> None:
    assert TIERS == ("operator", "tenant", "workspace", "person")


def test_each_tier_sets_a_setting_that_a_person_may_and_only_the_operator_those_it_keeps() -> None:
    for setting in (AUTO, AT, MAX):
        assert [setting.settable_by(tier) for tier in TIERS] == [True] * 4
    operator = Setting("a", IntRange(0, 9), 1, "operator", "A.")
    assert [operator.settable_by(tier) for tier in TIERS] == [True, False, False, False]


@pytest.mark.parametrize("key", [k for k, s in KNOWN_SETTINGS.items() if s.lowest != "person"])
def test_no_person_sets_a_setting_that_exists_already(key: str) -> None:
    assert not KNOWN_SETTINGS[key].settable_by("person")


def test_exactly_the_chats_settings_are_a_persons() -> None:
    assert {k for k, s in SPREAD.items() if s.lowest == "person"} == {
        CHAT_NAME,
        COMPACT_AUTO,
        COMPACT_AT,
        COMPACT_HOW,
        COMPACT_KEEP,
        CONTEXT_MAX,
        TURN_REQUESTS,
    }


# ─── the switch ───────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("given", [0, 1, "on", None, [True], {"on": True}, 1.0])
def test_a_switch_is_on_or_off_and_a_number_is_not_one(given: object) -> None:
    with pytest.raises(ValueError, match="on or off"):
        AUTO.value(given)


def test_a_switch_is_a_bool() -> None:
    assert (AUTO.value(True), AUTO.value(False)) == (True, False)


@pytest.mark.parametrize("given", [True, False, -1, 20, 95, 96, "80", None])
def test_a_number_is_not_a_switch_and_a_bool_is_not_a_number(given: object) -> None:
    if isinstance(given, int) and not isinstance(given, bool) and 20 <= given <= 95:
        assert AT.value(given) == given
    else:
        with pytest.raises(ValueError, match=r"whole number|from 20 to 95"):
            AT.value(given)


def test_a_switch_is_only_turned_off_down_the_layers() -> None:
    assert AUTO.narrow(True, True) is True
    assert AUTO.narrow(True, False) is False
    assert AUTO.narrow(False, True) is False, "nobody turns on what a layer above turned off"
    assert AUTO.narrow(True, None) is True
    assert AUTO.within(False, True)
    assert AUTO.within(True, True)
    assert AUTO.within(False, False)
    assert not AUTO.within(True, False)


@given(st.booleans(), *[st.none() | st.booleans()] * 3)
def test_a_switch_is_never_wider_than_a_layer_above(
    operator: bool, tenant: bool | None, workspace: bool | None, person: bool | None
) -> None:
    value = operator
    for layer in (tenant, workspace, person):
        above = value
        value = AUTO.narrow(above, layer)
        assert AUTO.within(value, above)
        assert not value or above


def test_a_switchs_floor_is_off_and_it_fails_to_its_floor() -> None:
    assert floor(AUTO) is False
    assert AUTO.fails_to == "floor"
    assert failed_read(AUTO, None) is False
    assert failed_read(AUTO, True) is False, "base would turn it on for someone who turned it off"


def test_a_stored_switch_is_kept_as_a_bool_and_otherwise_is_off() -> None:
    assert AUTO.kept(True) is True
    assert AUTO.kept(False) is False
    for stored in (1, 0, "true", None, [True]):
        assert AUTO.kept(stored) is False


def test_the_two_kinds_of_number_and_switch_are_never_mixed_up_in_a_layer() -> None:
    with pytest.raises(TypeError, match="holds a number"):
        AT.narrow(True, 50)
    with pytest.raises(TypeError, match="holds a number"):
        AT.within(80, True)
    with pytest.raises(TypeError, match="holds on or off"):
        AUTO.narrow(1, 0)
    with pytest.raises(TypeError, match="holds on or off"):
        AUTO.within(True, 1)
    with pytest.raises(TypeError, match="holds amounts"):
        MAX.narrow((FAST,), AmountMap())
    with pytest.raises(TypeError, match="holds amounts"):
        MAX.within(AmountMap(), 3)
    names = Setting("n", Subset(frozenset({"a"})), (), "tenant", "N.")
    with pytest.raises(TypeError, match="holds names"):
        names.within(AmountMap(), ("a",))


# ─── amounts ──────────────────────────────────────────────────────────────────────────────


def test_amounts_are_a_number_for_each_name() -> None:
    value = Amounts(frozenset(MODELS), 1, 200_000).value({GPT: 100_000, FAST: 50_000})
    assert value == AmountMap({FAST: 50_000, GPT: 100_000})
    assert list(value) == [FAST, GPT], "canonical: in order of name"
    assert dict(value) == {FAST: 50_000, GPT: 100_000}
    assert len(value) == 2
    assert MAX.value(AmountMap({FAST: 5})) == AmountMap({FAST: 5}), "its own form is accepted"
    assert MAX.value({}) == AmountMap()


def test_amounts_are_immutable_and_hashable() -> None:
    value = MAX.value({FAST: 1})
    assert hash(value) == hash(MAX.value({FAST: 1}))
    assert {value: 1}[AmountMap({FAST: 1})] == 1
    assert value != AmountMap({FAST: 2})
    assert "AmountMap" in repr(value)
    assert not hasattr(value, "__setitem__")


@pytest.mark.parametrize(
    ("given", "match"),
    [
        ([FAST], "a number for each of some names"),
        (7, "a number for each of some names"),
        ({1: 5}, "a number for each of some names"),
        ({"gone": 5}, "names it knows, not gone"),
        ({FAST: True}, "a whole number for each name"),
        ({FAST: 1.5}, "a whole number for each name"),
        ({FAST: "5"}, "a whole number for each name"),
        ({FAST: None}, "a whole number for each name"),
        ({FAST: 0}, "from 1 to 200000 for each name"),
        ({FAST: 200_001}, "from 1 to 200000 for each name"),
    ],
)
def test_amounts_refuse_what_is_not_a_known_name_with_a_number_in_bounds(
    given: object, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        MAX.value(given)


def test_amounts_narrow_to_the_lower_for_each_name_in_either() -> None:
    above = AmountMap({FAST: 100, GPT: 50})
    assert MAX.narrow(above, AmountMap({FAST: 80})) == AmountMap({FAST: 80, GPT: 50})
    assert MAX.narrow(above, AmountMap({FAST: 120})) == AmountMap({FAST: 100, GPT: 50})
    assert MAX.narrow(AmountMap({FAST: 9}), AmountMap({GPT: 7})) == AmountMap({FAST: 9, GPT: 7})
    assert MAX.narrow(AmountMap(), AmountMap()) == AmountMap()
    assert MAX.narrow(above, None) == above


def test_amounts_are_within_a_ceiling_for_the_names_it_has() -> None:
    ceiling = AmountMap({FAST: 100})
    assert MAX.within(AmountMap({FAST: 100}), ceiling)
    assert MAX.within(AmountMap({FAST: 1}), ceiling)
    assert not MAX.within(AmountMap({FAST: 101}), ceiling)
    assert MAX.within(AmountMap({GPT: 999}), ceiling), "the ceiling says nothing of this name"
    assert MAX.within(AmountMap(), ceiling)
    assert MAX.within(AmountMap({FAST: 5}), AmountMap())


AMOUNTS = st.dictionaries(st.sampled_from(MODELS), st.integers(1, 200_000)).map(MAX.value)


@given(AMOUNTS, st.none() | AMOUNTS, st.none() | AMOUNTS, st.none() | AMOUNTS)
def test_amounts_are_never_wider_than_a_layer_above(
    operator: AmountMap,
    tenant: AmountMap | None,
    workspace: AmountMap | None,
    person: AmountMap | None,
) -> None:
    value: AmountMap = operator
    for layer in (tenant, workspace, person):
        above = value
        narrowed = MAX.narrow(above, layer)
        assert isinstance(narrowed, AmountMap)
        assert MAX.within(narrowed, above)
        for name, amount in above.items():
            assert narrowed[name] <= amount
        if layer is not None:
            for name, amount in layer.items():
                assert narrowed[name] <= amount
        value = narrowed


@given(AMOUNTS, AMOUNTS, AMOUNTS)
def test_amounts_narrow_in_any_order_to_the_same(a: AmountMap, b: AmountMap, c: AmountMap) -> None:
    left = MAX.narrow(MAX.narrow(a, b), c)
    right = MAX.narrow(a, MAX.narrow(c, b))
    assert left == right


def test_amounts_are_declared_well() -> None:
    with pytest.raises(ValueError, match="runs up"):
        Amounts(frozenset(MODELS), low=5, high=1)
    with pytest.raises(ValueError, match="labels names it doesn't have: x"):
        Setting(
            "a", Amounts(frozenset({"m"}), 1, 9), AmountMap(), "person", "A.", labels={"x": "y"}
        )
    named = Setting(
        "a", Amounts(frozenset({"m"}), 1, 9), AmountMap({"m": 3}), "person", "A.", labels={"m": "M"}
    )
    assert named.labels == {"m": "M"}
    with pytest.raises(ValueError, match="a's default isn't from 1 to 9 for each name"):
        Setting("a", Amounts(frozenset({"m"}), 1, 9), AmountMap({"m": 10}), "person", "A.")


def test_a_default_given_as_a_plain_mapping_is_held_canonical() -> None:
    given: object = {"m": 3}
    plain = Setting("a", Amounts(frozenset({"m"}), 1, 9), cast("AmountMap", given), "person", "A.")
    assert plain.default == AmountMap({"m": 3})
    assert hash(plain.default) == hash(AmountMap({"m": 3}))


def test_context_max_is_the_models_most_tokens_and_empty_by_default() -> None:
    assert MAX.key == CONTEXT_MAX == "context-max"
    assert MAX.kind == Amounts(frozenset(MODELS), low=1, high=200_000)
    assert (MAX.default, MAX.lowest, MAX.fails_to) == (AmountMap(), "person", "base")
    assert context_max(["m"], high=9, low=3).kind == Amounts(frozenset({"m"}), 3, 9)
    assert "context-max" not in KNOWN_SETTINGS, "the application declares it over its models"


def test_a_model_may_hold_what_a_key_cant() -> None:
    assert MAX.value({"openai/gpt-5.2": 5}) == AmountMap({"openai/gpt-5.2": 5})


@pytest.mark.parametrize(
    ("stored", "kept"),
    [
        ({FAST: 50}, {FAST: 50}),
        ({FAST: 999_999}, {FAST: 200_000}),
        ({FAST: -4}, {FAST: 1}),
        ({"gone": 5, FAST: 5}, {FAST: 5}),
        ({FAST: True, GPT: 7}, {GPT: 7}),
        ({FAST: "5", GPT: 1.5}, {}),
        ({1: 5}, {}),
        ({}, {}),
    ],
)
def test_stored_amounts_are_kept_within_todays_models_and_bounds(
    stored: object, kept: dict[str, int]
) -> None:
    assert MAX.kept(stored) == AmountMap(kept)


@pytest.mark.parametrize("stored", [[FAST], "x", 5, None, True])
def test_stored_amounts_of_another_type_stand_as_the_floor(stored: object) -> None:
    assert MAX.kept(stored) == floor(MAX)


def test_amounts_floor_is_each_models_lowest() -> None:
    assert floor(MAX) == AmountMap(dict.fromkeys(MODELS, 1))


# ─── a failed read ────────────────────────────────────────────────────────────────────────


def test_a_failed_read_answers_what_the_setting_declares() -> None:
    assert AT.fails_to == "base"
    assert failed_read(AT, None) == 80, "the default"
    assert failed_read(AT, 60) == 60, "the operator's value"
    assert failed_read(MAX, None) == AmountMap()
    assert failed_read(MAX, AmountMap({FAST: 9})) == AmountMap({FAST: 9})
    permission = KNOWN_SETTINGS["connect-per-hour:freecad"]
    assert permission.fails_to == "floor"
    assert failed_read(permission, 99) == floor(permission) == 0
    assert failed_read(KNOWN_SETTINGS["approve:tiers"], None) == floor(
        KNOWN_SETTINGS["approve:tiers"]
    )


def test_only_a_chats_numbers_and_preferences_fail_to_the_base() -> None:
    assert {k for k, s in SPREAD.items() if s.fails_to == "base"} == {
        COMPACT_AT,
        COMPACT_HOW,
        COMPACT_KEEP,
        CONTEXT_MAX,
        TURN_REQUESTS,
    }


# ─── the port ─────────────────────────────────────────────────────────────────────────────


async def test_without_a_store_a_persons_values_are_the_operators_or_the_defaults() -> None:
    defaults = SettingsDefaults(SPREAD, {COMPACT_AT: 60, CONTEXT_MAX: {FAST: 9}})
    port: PersonSettings = defaults
    got = await port.values("t", "w", "p", [COMPACT_AUTO, COMPACT_AT, CONTEXT_MAX])
    assert got == {COMPACT_AUTO: True, COMPACT_AT: 60, CONTEXT_MAX: AmountMap({FAST: 9})}
    assert await port.values("t", None, None, []) == {}
    plain: Settings = defaults
    assert await plain.value("t", "w", COMPACT_AT) == 60, "Settings keeps its signature"
    with pytest.raises(KeyError):
        await port.values("t", "w", "p", ["nope"])


def test_the_operators_chat_values_are_checked_as_the_deployment_starts() -> None:
    with pytest.raises(ValueError, match="compact:auto is on or off"):
        SettingsDefaults(SPREAD, {COMPACT_AUTO: 1})
    with pytest.raises(ValueError, match="compact:at is from 20 to 95"):
        SettingsDefaults(SPREAD, {COMPACT_AT: 10})
    with pytest.raises(ValueError, match="context-max is names it knows, not gone"):
        SettingsDefaults(SPREAD, {CONTEXT_MAX: {"gone": 5}})


def test_a_setting_of_each_new_kind_is_a_kind() -> None:
    assert isinstance(AUTO.kind, Switch)
    assert isinstance(MAX.kind, Amounts)
    assert not isinstance(AUTO.kind, Superset)


def test_a_refusal_says_what_the_ceiling_allows_in_each_kinds_words() -> None:
    tiers = KNOWN_SETTINGS["approve:tiers"]
    assert tiers.bound(tiers.value(["read"]), tiers.value(["outbound", "read"])) == (
        "must keep outbound, read"
    )
    assert tiers.bound(tiers.value([]), tiers.value([])) == "must keep none"
    assert AUTO.bound(True, False) == "may be off"
    assert AUTO.bound(True, True) == "may be on"
    assert AT.bound(90, 70) == "may be at most 70"
    ceiling = MAX.value({FAST: 100})
    # The first name, in order, that is over: a name the ceiling lacks is free.
    assert MAX.bound(MAX.value({GPT: 9, FAST: 101}), ceiling) == f"may be at most 100 for {FAST}"
    assert MAX.bound(MAX.value({GPT: 9, FAST: 50}), MAX.value({FAST: 100, GPT: 5})) == (
        f"may be at most 5 for {GPT}"
    )


def test_a_failed_read_answers_as_any_other_and_can_be_told_from_one() -> None:
    """A switch that is off since nobody could read it isn't one that somebody turned off."""
    failed = FailedRead({COMPACT_AUTO: failed_read(AUTO, None)})
    assert failed == {COMPACT_AUTO: False}
    assert isinstance(failed, FailedRead)
    assert not isinstance({COMPACT_AUTO: False}, FailedRead)


def test_a_turns_requests_are_a_number_each_layer_only_lowers() -> None:
    requests = KNOWN_SETTINGS[TURN_REQUESTS]
    assert (requests.kind, requests.default, requests.lowest) == (IntRange(1, 1000), 50, "person")
    assert requests.fails_to == "base"
    assert requests.narrow(50, 20) == 20, "a lower layer lowers it"
    assert requests.narrow(20, 50) == 20, "and never raises it"
    assert requests.settable_by("person")
    for bad in (0, 1001, True, "50"):
        with pytest.raises(ValueError, match=r"whole number|from 1 to 1000"):
            requests.value(bad)
    assert failed_read(requests, None) == 50, "an unreadable store gives the default"
    assert failed_read(requests, 30) == 30, "or the operator's value"
