"""What a model can read at once, and how full a chat is of it (artifactr ADR-0108).

A chat may grow longer than its model can read, so lattice has to know two things: how many
tokens the model holds, and how many the chat uses. Neither is always known, and this module
never guesses: *unknown* is a value of its own (:data:`UNKNOWN_WINDOW`), and a fullness that
can't be worked out says why, in ``ContextFill.basis``, instead of being 0 or 100%.

The functions are pure, so that the compaction to come (RFC-0018) and the portal's display ask
the same question of the same code.
"""

import math
from collections.abc import Mapping
from typing import Final, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "BYTES_PER_TOKEN",
    "MESSAGE_TOKENS",
    "UNKNOWN_WINDOW",
    "ContextFill",
    "ContextWindow",
    "estimate_tokens",
    "gateway_windows",
    "window_of",
]

BYTES_PER_TOKEN: Final = 3.6
"""How many bytes of UTF-8 text an estimate takes for a token. Measured against llama.cpp's own
tokenizer (Qwen3.5) on what people write: English prose, code and JSON came out 0 to 13% over,
so an estimate errs toward a fuller chat, which is the safe side; Japanese and Russian, whose
characters are several bytes each, 90% over; text of emoji 32% under."""

MESSAGE_TOKENS: Final = 5
"""What each message costs beyond its text: the chat template's markers around it, 4 to 6 tokens
in the template measured."""

WindowSource = Literal["operator", "gateway"]
"""Who gave a model's figure: the operator's own setting, or the gateway's model list."""


class ContextWindow(BaseModel):
    """What a model can read at once: a number of tokens, or unknown.

    Unknown is ``tokens=None``, with no source. It is not unlimited, and not small: nothing
    treats it as either, and a display says it is not known.
    """

    model_config = ConfigDict(frozen=True)

    tokens: int | None = Field(default=None, gt=0)
    """The most tokens a request may hold, prompt and answer alike, as far as the figure says;
    for a local server, the size it was started with and not the model's nominal one."""

    source: WindowSource | None = None
    """Who gave the figure; ``None`` exactly when it is unknown."""

    @model_validator(mode="after")
    def _source_says_known(self) -> Self:
        if (self.tokens is None) != (self.source is None):
            raise ValueError("a context window has a source exactly when it has a figure")
        return self


UNKNOWN_WINDOW: Final = ContextWindow()
"""A model whose figure neither the operator nor the gateway gave."""


def window_of(
    model: str | None,
    *,
    operator: Mapping[str, int],
    gateway: Mapping[str, int],
) -> ContextWindow:
    """What ``model`` holds: the operator's figure, else the gateway's, else unknown.

    The operator's wins, because the gateway's figure for a local server may be the model's
    nominal size, many times what it was started with. ``None``, a request for the application's
    own model, has no name to look up and is unknown here; the application names it first.

    Args:
        model: The gateway's model group.
        operator: The operator's figures, by model.
        gateway: The gateway's figures, by model (:func:`gateway_windows`).
    """
    if model is None:
        return UNKNOWN_WINDOW
    if (tokens := operator.get(model)) is not None:
        return ContextWindow(tokens=tokens, source="operator")
    if (tokens := gateway.get(model)) is not None:
        return ContextWindow(tokens=tokens, source="gateway")
    return UNKNOWN_WINDOW


def gateway_windows(payload: object) -> dict[str, int]:
    """Read the figures out of a gateway's model list, ignoring what it doesn't say.

    The list is LiteLLM's ``/v1/models`` (``data``: one object per model group with an ``id``)
    or its ``/model_group/info`` (one with a ``model_group``). A model's figure is its
    ``max_input_tokens``, which LiteLLM gives from its bundled prices or from a group's
    ``model_info``, and as a float in one of the two. A figure that is missing, not a whole
    number, or not above 0 is left out, so a model it names is unknown rather than wrong.
    Anything but a list of such objects gives no figure at all.
    """
    data = cast("dict[str, object]", payload).get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return {}
    found: dict[str, int] = {}
    for entry in cast("list[object]", data):
        if not isinstance(entry, dict):
            continue
        fields = cast("dict[str, object]", entry)
        name = fields.get("id", fields.get("model_group"))
        tokens = fields.get("max_input_tokens")
        if isinstance(tokens, float) and tokens.is_integer():
            tokens = int(tokens)
        if isinstance(name, str) and type(tokens) is int and tokens > 0:
            found[name] = tokens
    return found


def estimate_tokens(*messages: str) -> int:
    """Estimate the tokens that ``messages`` add to a request, one text per message.

    A text's UTF-8 bytes over :data:`BYTES_PER_TOKEN`, rounded up, and :data:`MESSAGE_TOKENS`
    for each message's frame. Only an estimate: it knows no model's tokenizer, so it is the
    part of a chat's fullness that the display calls estimated.
    """
    return sum(
        math.ceil(len(text.encode()) / BYTES_PER_TOKEN) + MESSAGE_TOKENS for text in messages
    )


Basis = Literal["measured", "not_measured", "other_model", "uncounted"]
"""How the chat's size is known: ``measured`` by a request of this model; ``not_measured`` when
no request has measured the chat, so the instructions and tools every request carries are
unknown; ``other_model`` when the request that measured it went to another model, whose
tokenizer counts otherwise; ``uncounted`` when requests were sent and the provider counted none
of them, so the chat has grown by an amount nobody knows (artifactr ADR-0120)."""


class ContextFill(BaseModel):
    """How full a chat is of what its model can read: a measured part and an estimated part."""

    model_config = ConfigDict(frozen=True)

    basis: Basis
    window: ContextWindow
    measured_tokens: int | None = None
    """What the chat's last request really used, prompt and answer, as the provider counted it;
    ``None`` before any request."""
    estimated_tokens: int
    """An estimate (:func:`estimate_tokens`) of what has been said since the measured request,
    or, with none, of everything said: then it leaves out the instructions and tools, and is
    only a lower bound. Below 0 where more was taken out of the chat since than was said.
    Where the basis is ``uncounted`` it is of the messages the caller passed, which is of a part
    of the chat only: what came before the requests nobody counted isn't in it. Nothing stands
    on it, and it is not the chat's size."""
    used_tokens: int | None
    """Measured plus estimated; ``None`` where nothing was measured or counted, since an estimate
    of the messages alone would leave out the instructions and tools, most of a small request."""
    fraction: float | None
    """``used_tokens`` over the window: 1.0 is full, and a chat that has outgrown its model
    is over 1. ``None`` where either is unknown."""


def context_fill(
    window: ContextWindow,
    *,
    measured_tokens: int | None,
    estimated_tokens: int,
    same_model: bool = True,
    uncounted: bool = False,
) -> ContextFill:
    """How full a chat is, from what its last request used and what was said since.

    Args:
        window: What the model that will answer holds.
        measured_tokens: What the chat's last request used, or ``None`` if none has.
        estimated_tokens: What was said since, estimated; or all of it, if nothing was measured.
        same_model: Whether the measuring request went to the model that will answer. If not,
            its count is that of another tokenizer's, and the fill says so.
        uncounted: Whether requests were sent and the provider counted none of them. The fill
            then has no measured, used or fraction whatever the estimate, since the chat has
            grown by an amount nobody knows, and says ``uncounted``. ``measured_tokens`` isn't
            read.
    """
    if uncounted:
        return ContextFill(
            basis="uncounted",
            window=window,
            estimated_tokens=estimated_tokens,
            used_tokens=None,
            fraction=None,
        )
    if measured_tokens is None:
        return ContextFill(
            basis="not_measured",
            window=window,
            estimated_tokens=estimated_tokens,
            used_tokens=None,
            fraction=None,
        )
    used = measured_tokens + estimated_tokens
    return ContextFill(
        basis="measured" if same_model else "other_model",
        window=window,
        measured_tokens=measured_tokens,
        estimated_tokens=estimated_tokens,
        used_tokens=used,
        fraction=None if window.tokens is None else used / window.tokens,
    )
