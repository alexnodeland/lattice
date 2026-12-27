"""The defaults of the limits on a request's body and a WebSocket's message, and their bounds."""

import pytest

from lattice_core.limits import BODY, LARGEST, MESSAGE, Limits


def test_the_defaults_leave_room_for_what_people_send() -> None:
    limits = Limits()
    assert (limits.body, limits.message) == (BODY, MESSAGE) == (4 * 1024 * 1024,) * 2
    assert LARGEST == 64 * 1024 * 1024
    assert MESSAGE == BODY < LARGEST, "a command is as large over a WebSocket as in a body"


@pytest.mark.parametrize("name", ["body", "message"])
def test_a_limit_is_from_one_byte_to_the_largest(name: str) -> None:
    assert getattr(Limits(**{name: 1}), name) == 1
    assert getattr(Limits(**{name: LARGEST}), name) == LARGEST
    for bad in (0, -1, LARGEST + 1):
        with pytest.raises(ValueError, match=f"the {name} limit is from 1 to"):
            Limits(**{name: bad})
