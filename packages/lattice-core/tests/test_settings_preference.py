"""A preference: a setting whose nearest layer decides, and the choice of one name (ADR-0052)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lattice_core.settings import (
    COMPACT_HOW,
    COMPACT_KEEP,
    KNOWN_SETTINGS,
    AmountMap,
    Choice,
    IntRange,
    Setting,
    SettingsDefaults,
    failed_read,
    floor,
    registry,
)

HOW = Setting(
    "drink",
    Choice(("tea", "coffee", "water")),
    default="tea",
    lowest="person",
    description="What to drink.",
    labels={"tea": "With milk"},
    fails_to="base",
    rule="nearest",
)
KEEP = Setting(
    "cups", IntRange(1, 9), 3, "person", "How many cups.", fails_to="base", rule="nearest"
)


@pytest.mark.parametrize("given", ["juice", "Tea", "", 1, True, None, ["tea"], {"tea": 1}])
def test_a_choice_is_one_of_its_names(given: object) -> None:
    with pytest.raises(ValueError, match="one of tea, coffee, water"):
        HOW.value(given)
    assert HOW.value("water") == "water"


@pytest.mark.parametrize("options", [(), ("tea",), ("tea", "tea")])
def test_a_choice_is_between_two_names_or_more_each_once(options: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="two names or more, each once"):
        Choice(options)


def test_a_choice_keeps_the_order_its_names_are_listed_in() -> None:
    assert Choice(("b", "a")).options == ("b", "a")
    assert Choice(("b", "a")).universe == {"a", "b"}


@given(st.sampled_from(["tea", "coffee", "water"]), st.sampled_from(["tea", "coffee", "water"]))
def test_the_nearest_layer_decides_a_choice(above: str, below: str) -> None:
    assert HOW.narrow(above, below) == below
    assert HOW.narrow(above, None) == above
    assert HOW.within(below, above), "nothing above bounds it"


@given(st.integers(1, 9), st.integers(1, 9))
def test_the_nearest_layer_decides_a_number_that_is_a_preference(above: int, below: int) -> None:
    assert KEEP.narrow(above, below) == below
    assert KEEP.within(below, above)
    assert KEEP.narrow(above, None) == above


def test_a_preference_has_no_floor_so_its_default_stands_in() -> None:
    assert floor(HOW) == "tea"
    assert floor(KEEP) == 3
    assert failed_read(HOW, None) == "tea"
    assert failed_read(HOW, "water") == "water"


def test_a_stored_choice_that_is_no_longer_one_is_the_default() -> None:
    assert HOW.kept("coffee") == "coffee"
    for stored in ("juice", 1, None, ["tea"], AmountMap()):
        assert HOW.kept(stored) == "tea"
    assert KEEP.kept(40) == 9, "a number is still held to the bounds everyone has"
    assert KEEP.kept("tea") == 3


def test_a_preference_is_declared_well() -> None:
    names = Choice(("a", "b"))
    with pytest.raises(ValueError, match="how is a choice, which no layer can narrow"):
        Setting("how", names, "a", "person", "How.", fails_to="base")
    with pytest.raises(ValueError, match="how is a preference, which has no floor to fail to"):
        Setting("how", names, "a", "person", "How.", rule="nearest")
    with pytest.raises(ValueError, match="how's default isn't one of a, b"):
        Setting("how", names, "c", "person", "How.", fails_to="base", rule="nearest")
    with pytest.raises(ValueError, match="how labels names it doesn't have: c"):
        Setting(
            "how",
            names,
            "a",
            "person",
            "How.",
            labels={"c": "See"},
            fails_to="base",
            rule="nearest",
        )


async def test_the_operators_choice_replaces_the_default() -> None:
    known = registry(HOW, KEEP)
    port = SettingsDefaults(known, {"drink": "water"})
    assert await port.values("t", "w", "p", ["drink", "cups"]) == {"drink": "water", "cups": 3}
    with pytest.raises(ValueError, match="drink is one of tea, coffee, water"):
        SettingsDefaults(known, {"drink": "juice"})


def test_every_preference_is_listed_here_so_that_adding_one_is_seen() -> None:
    """A layer that may widen the one above it would undo a limit: none of these is one."""
    preferences = {key for key, setting in KNOWN_SETTINGS.items() if setting.rule == "nearest"}
    assert preferences == {COMPACT_HOW, COMPACT_KEEP}
