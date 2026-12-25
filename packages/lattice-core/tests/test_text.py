"""What a value's text holds: a NUL character anywhere, or the id of an item."""

import pytest
from pydantic import BaseModel, JsonValue

from lattice_core.text import holds_nul, names

NUL = "a\x00b"


class Note(BaseModel):
    title: str
    tags: list[str] = []


@pytest.mark.parametrize(
    "values",
    [
        (NUL,),
        ("fine", NUL),
        (Note(title=NUL),),
        (Note(title="fine", tags=["x", NUL]),),
        ({"key": NUL},),
        ({NUL: "value"},),
        ([["deep", [NUL]]],),
        ({("a", NUL)},),
    ],
)
def test_a_nul_anywhere_is_found(values: tuple[object, ...]) -> None:
    assert holds_nul(*values)


@pytest.mark.parametrize(
    "values",
    [(), ("fine",), (Note(title="fine", tags=["x"]),), ({"key": ["v"]},), (b"a\x00b",), (1, None)],
)
def test_text_without_a_nul_and_bytes_pass(values: tuple[object, ...]) -> None:
    assert not holds_nul(*values)


def test_deep_data_cannot_exhaust_recursion() -> None:
    nested: list[object] = ["fine"]
    for _ in range(10_000):
        nested = [nested]
    assert not holds_nul(nested)


@pytest.mark.parametrize(
    "value",
    [
        "art_1",
        "see art_1.",
        {"artifact": "art_1"},
        {"art_1": None},
        [1, True, {"deep": ["art_1"]}],
        '{"id": "a\\"b"}',
    ],
)
def test_an_items_id_anywhere_names_it(value: JsonValue) -> None:
    assert names(value, {"art_1", 'a"b'})


@pytest.mark.parametrize("value", ["art_2", {"artifact": "art_2"}, [], {}, 1, 1.5, True, None])
def test_what_holds_no_id_names_nothing(value: JsonValue) -> None:
    assert not names(value, {"art_1"})
    assert not names("art_1", frozenset())
