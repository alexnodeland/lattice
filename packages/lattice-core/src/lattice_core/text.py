"""Checks on text: before it is stored, and before it is shown.

PostgreSQL's text can't hold a NUL character, so a storage that may be PostgreSQL refuses one
before anything is stored. :func:`holds_nul` finds one, and the caller raises its own error.

What names an item hidden from someone isn't shown to them: :func:`names` is the one rule for
that, artifactr's in a thread and grantr's on an approval.
"""

import json
from collections.abc import Collection, Mapping
from typing import cast

from pydantic import BaseModel, JsonValue

__all__ = ["holds_nul", "names"]


def names(value: JsonValue, ids: Collection[str]) -> bool:
    """Whether a text, or any text within JSON data, names one of the items: holds its id.

    An id counts within a longer word too, and as JSON would write it. That can find more than
    it must where ids are short, and never less.
    """
    match value:
        case str():
            return any(item in value or json.dumps(item)[1:-1] in value for item in ids)
        case dict():
            return any(names(key, ids) or names(item, ids) for key, item in value.items())
        case list():
            return any(names(item, ids) for item in value)
        case _:
            return False


def holds_nul(*values: object) -> bool:
    """Whether any string ``values`` hold, as models, mappings or collections, has a NUL character.

    A model is read as its ``model_dump()``, and a mapping's keys are read as well as its values.
    Bytes are not text, and are passed over.
    """
    pending: list[object] = list(values)  # a stack, so deep data can't exhaust recursion
    while pending:
        value = pending.pop()
        found = value.model_dump() if isinstance(value, BaseModel) else value
        if isinstance(found, str):
            if "\x00" in found:
                return True
        elif isinstance(found, Mapping):
            pending += cast("Mapping[object, object]", found).items()
        elif isinstance(found, Collection) and not isinstance(found, bytes):
            pending += cast("Collection[object]", found)
    return False
