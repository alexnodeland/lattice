"""Leaving a thread's old tool results out of what its agent is sent (ADR-0110, RFC-0018).

A provider's prompt cache keeps a request's start for as far as it is identical. A compaction
changes the start once; every request after it again starts with the whole of the one before.
So the cut is worked out once, from the thread's history, and recorded as a timestamp (the
thread's ``compaction``); each request only reads it. Nothing that could differ between two
requests is in what replaces a result: the tool's name, and a fixed wording.

- :func:`cleared` is what each request does, to the messages it sends alone. The thread's saved
  history, and the run's own messages, stay whole.
- :func:`cut_of` is what carrying a compaction out does, once, with the thread's whole history.
"""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Final

from pydantic_ai import (
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    RetryPromptPart,
    SystemPromptPart,
    TextContent,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from artifactr.agent.shown import told_before
from artifactr.core import ASK_USER, Compaction, CompactionId, Cut
from lattice_core.context import estimate_tokens

__all__ = ["KEEP_TURNS", "PEOPLES_WORDS", "cleared", "cut_of", "left_out", "message_tokens"]

PEOPLES_WORDS: Final = frozenset({ASK_USER, "ask_form"})
"""The tools whose results are people's own words, answers to the agent's questions: never left
out. ``ask_form`` is artifactr.ui's, which this layer can't import; a test there holds the name."""

KEEP_TURNS: Final = 2
"""How many of the newest turns keep every result whole."""

_FORMS: Final = {1: "[The result of {tool} was left out to make room.]"}
"""The wording of each form. A form is never changed: a later wording is a new form, so that an
old chat's start is never rewritten."""


def left_out(tool: str, form: int) -> str:
    """The line that stands in for a tool's result.

    A form this version doesn't know, from a chat compacted by a newer one, reads as the first.
    """
    return _FORMS.get(form, _FORMS[1]).format(tool=tool)


def cleared(messages: Iterable[ModelMessage], compaction: Compaction | None) -> list[ModelMessage]:
    """The messages a request sends: the thread's, with a compaction's cut applied.

    - A tool result at or before ``clears_to``, longer than the line that replaces it, becomes
      that line. It keeps its tool's name, its call's id, its timestamp and its metadata, so
      each call is still paired with its result, and a taint that goes by the tool's name still
      counts it.
    - What ``ask_user`` returned is people's words, and is never left out.
    - An artifact piece told under another compaction is dropped (:func:`told_before`): the
      lines that changed since a version, or "as ``read_artifact`` returned it", would need what
      was just left out. Its artifacts are shown again, whole, once. Pieces about the thread's
      mode and the agent's proposals stay.
    - Calls, replies, prompts, notes and retries are as they were.

    The messages are not changed: what differs is a copy.
    """
    in_effect = None if compaction is None else compaction.compaction_id
    kept: list[ModelMessage] = []
    for message in messages:
        if not isinstance(message, ModelRequest):
            kept.append(message)
            continue
        parts = [
            _left_out(part, compaction)
            for part in message.parts
            if not told_before(part, in_effect)
        ]
        if len(parts) == len(message.parts) and all(
            new is old for new, old in zip(parts, message.parts, strict=True)
        ):
            kept.append(message)
        elif parts:
            kept.append(replace(message, parts=parts))
    return kept


def _left_out(part: ModelRequestPart, compaction: Compaction | None) -> ModelRequestPart:
    """A tool result as a request sends it."""
    if (
        compaction is None
        or not isinstance(part, ToolReturnPart)
        or part.tool_name in PEOPLES_WORDS
        or part.timestamp > compaction.clears_to
    ):
        return part
    line = left_out(part.tool_name, compaction.form)
    if len(part.model_response_str()) <= len(line):
        return part
    return replace(part, content=line)


def turns(chunks: Sequence[Sequence[ModelMessage]]) -> list[list[ModelMessage]]:
    """A thread's saved history as its turns, oldest first.

    A chunk is one run segment, and a run that paused and went on is two, so a chunk whose first
    request carries tool results, which answer what a paused run asked, belongs to the turn before
    it: a turn is kept whole, a question or an approval it waits for with it.
    """
    found: list[list[ModelMessage]] = []
    for chunk in chunks:
        first = next((m for m in chunk if isinstance(m, ModelRequest)), None)
        answers = first is not None and any(
            isinstance(part, ToolReturnPart | RetryPromptPart) for part in first.parts
        )
        if answers and found:
            found[-1].extend(chunk)
        else:
            found.append(list(chunk))
    return found


def cut_of(
    chunks: Sequence[Sequence[ModelMessage]],
    in_effect: Compaction | None,
    compaction_id: CompactionId,
    *,
    form: int = 1,
) -> Cut | None:
    """Where to cut a thread's history, or ``None`` if there is nothing more to clear.

    The results of the newest :data:`KEEP_TURNS` turns stay whole. The cut is the timestamp of
    the newest result before them that a request would leave out, if it is later than the one in
    effect; each result's own timestamp is saved with it, which a chunk's ``seq``, a message's
    index and a call's id, which a local server may reuse, are not.

    Args:
        chunks: The thread's history, as ``load_history`` reads each chunk.
        in_effect: The compaction in effect, if any.
        compaction_id: The new compaction's id, which the estimate is made under.
        form: The wording to use.
    """
    grouped = turns(chunks)
    older, newer = grouped[:-KEEP_TURNS], grouped[-KEEP_TURNS:]
    first_kept = min(
        (part.timestamp for part in _results(newer)),
        default=None,
    )
    clears = [
        part.timestamp
        for part in _results(older)
        if part.tool_name not in PEOPLES_WORDS
        and len(part.model_response_str()) > len(left_out(part.tool_name, form))
        and (first_kept is None or part.timestamp < first_kept)
    ]
    if not clears or (in_effect is not None and max(clears) <= in_effect.clears_to):
        return None
    clears_to = max(clears)
    everything = [message for turn in grouped for message in turn]
    prospective = Compaction(compaction_id=compaction_id, clears_to=clears_to, form=form)
    return Cut(
        clears_to=clears_to,
        tokens_before=message_tokens(cleared(everything, in_effect)),
        tokens_after=message_tokens(cleared(everything, prospective)),
    )


def _results(turns_: Iterable[Sequence[ModelMessage]]) -> Iterable[ToolReturnPart]:
    return (
        part
        for turn in turns_
        for message in turn
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    )


def message_tokens(messages: Iterable[ModelMessage]) -> int:
    """Estimate the tokens the messages add to a request, without its instructions and tools.

    It is lattice-core's estimate over each message's text. A model's thinking isn't sent back,
    and isn't counted.
    """
    return estimate_tokens(*(_text(message) for message in messages))


def _text(message: ModelMessage) -> str:
    return "\n".join(text for part in message.parts if (text := _part_text(part)))


def _part_text(part: object) -> str:
    match part:
        case SystemPromptPart(content=text) | TextPart(content=text):
            return text
        case UserPromptPart(content=str(text)):
            return text
        case UserPromptPart(content=contents):
            return "\n".join(
                item if isinstance(item, str) else item.content
                for item in contents
                if isinstance(item, str | TextContent)
            )
        case ToolReturnPart() as returned:
            return returned.model_response_str()
        case RetryPromptPart() as retry:
            return retry.model_response()
        case ToolCallPart() as called:
            return called.args_as_json_str()
        case _:
            return ""
