"""What a model holds and how full a chat is: unknown is a value, never a guess."""

import pytest
from pydantic import ValidationError

from lattice_core.context import (
    UNKNOWN_WINDOW,
    ContextWindow,
    context_fill,
    estimate_tokens,
    gateway_windows,
    window_of,
)


def test_the_operators_figure_wins_over_the_gateways_which_wins_over_none() -> None:
    operator, gateway = {"local": 4096}, {"local": 262144, "claude": 1000000}
    assert window_of("local", operator=operator, gateway=gateway) == ContextWindow(
        tokens=4096, source="operator"
    ), "a local model's nominal size is not what its server was started with"
    assert window_of("claude", operator=operator, gateway=gateway) == ContextWindow(
        tokens=1000000, source="gateway"
    )
    assert window_of("mystery", operator=operator, gateway=gateway) is UNKNOWN_WINDOW
    assert window_of(None, operator=operator, gateway=gateway) is UNKNOWN_WINDOW


def test_a_window_has_a_source_exactly_when_it_has_a_figure() -> None:
    assert UNKNOWN_WINDOW.tokens is None
    assert UNKNOWN_WINDOW.source is None
    with pytest.raises(ValidationError, match="a source exactly when"):
        ContextWindow(tokens=10)
    with pytest.raises(ValidationError, match="a source exactly when"):
        ContextWindow(source="operator")
    with pytest.raises(ValidationError):
        ContextWindow(tokens=0, source="operator")


def test_the_gateways_figures_are_read_defensively() -> None:
    payload = {
        "data": [
            {"id": "claude", "max_input_tokens": 1000000},
            {"model_group": "local", "max_input_tokens": 4096.0},
            {"id": "float", "max_input_tokens": 100.5},
            {"id": "zero", "max_input_tokens": 0},
            {"id": "negative", "max_input_tokens": -5},
            {"id": "flag", "max_input_tokens": True},
            {"id": "text", "max_input_tokens": "4096"},
            {"id": "silent"},
            {"max_input_tokens": 10},
            "not an object",
        ]
    }
    assert gateway_windows(payload) == {"claude": 1000000, "local": 4096}


@pytest.mark.parametrize("payload", [None, [], "x", {}, {"data": None}, {"data": {"id": "a"}}])
def test_anything_but_a_model_list_gives_no_figures(payload: object) -> None:
    assert gateway_windows(payload) == {}


def test_the_estimate_counts_bytes_and_each_messages_frame() -> None:
    assert estimate_tokens() == 0
    assert estimate_tokens("") == 5, "an empty message still has its frame"
    assert estimate_tokens("a" * 36) == 10 + 5
    assert estimate_tokens("a" * 37) == 11 + 5, "rounded up"
    assert estimate_tokens("a" * 36, "a" * 36) == 30
    assert estimate_tokens("é" * 18) == estimate_tokens("a" * 36), "bytes, not characters"


def test_a_measured_chat_is_the_measured_request_plus_what_was_said_since() -> None:
    window = ContextWindow(tokens=1000, source="operator")
    fill = context_fill(window, measured_tokens=300, estimated_tokens=100)
    assert (fill.basis, fill.measured_tokens, fill.estimated_tokens) == ("measured", 300, 100)
    assert (fill.used_tokens, fill.fraction) == (400, 0.4)
    assert fill.window == window


def test_a_chat_no_request_has_measured_has_no_fullness_rather_than_a_small_one() -> None:
    fill = context_fill(
        ContextWindow(tokens=1000, source="gateway"), measured_tokens=None, estimated_tokens=20
    )
    assert fill.basis == "not_measured"
    assert fill.measured_tokens is None
    assert fill.estimated_tokens == 20
    assert fill.used_tokens is None, "the instructions and tools aren't in the messages' estimate"
    assert fill.fraction is None


def test_a_chat_measured_by_another_model_says_so() -> None:
    window = ContextWindow(tokens=1000, source="gateway")
    fill = context_fill(window, measured_tokens=500, estimated_tokens=0, same_model=False)
    assert (fill.basis, fill.used_tokens, fill.fraction) == ("other_model", 500, 0.5)


def test_a_model_whose_window_is_unknown_has_tokens_but_no_fraction() -> None:
    fill = context_fill(UNKNOWN_WINDOW, measured_tokens=12_000, estimated_tokens=40)
    assert (fill.basis, fill.used_tokens, fill.fraction) == ("measured", 12_040, None)
    assert fill.window is UNKNOWN_WINDOW


def test_a_chat_that_outgrew_its_model_is_over_one() -> None:
    fill = context_fill(
        ContextWindow(tokens=100, source="operator"), measured_tokens=150, estimated_tokens=0
    )
    assert fill.fraction == 1.5


@pytest.mark.parametrize("measured", [None, 0, 4_000])
def test_a_chat_whose_requests_nobody_counted_has_no_size_whatever_the_estimate(
    measured: int | None,
) -> None:
    window = ContextWindow(tokens=1000, source="operator")
    fill = context_fill(window, measured_tokens=measured, estimated_tokens=900, uncounted=True)
    assert fill.basis == "uncounted"
    assert fill.measured_tokens is None, "not even a count that was passed"
    assert fill.used_tokens is None
    assert fill.fraction is None, "900 of 1000 would say nearly full: it is only part of the chat"
    assert fill.estimated_tokens == 900, "the caller's messages are kept, for a display to say"
    assert fill.window == window


def test_a_chat_is_counted_unless_it_is_said_not_to_be() -> None:
    fill = context_fill(UNKNOWN_WINDOW, measured_tokens=10, estimated_tokens=0, uncounted=False)
    assert fill.basis == "measured"
