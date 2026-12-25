"""The older turns of a long chat, as lines the model reads in their place (ADR-0112, RFC-0018).

A summary is written once by a model, checked by lattice, and then is data: lines, each a
statement with the quote from the conversation it rests on. A request reads it from the thread's
compaction and renders it as one message at the start, the same bytes every time (no times, no
counts), so a provider's prompt cache keeps it as it keeps everything else (ADR-0109).

- :func:`view` is what each request does, to the messages it sends alone.
- :func:`instruction` is the one message the request for a summary ends with.
- :func:`sources` and :func:`check` find the message each quote is in, and keep the lines whose
  quote is in one that may be the source of that line's section.
"""

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, cast

from pydantic_ai import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextContent,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from artifactr.agent.compaction import PEOPLES_WORDS
from artifactr.agent.shown import shown_artifact
from artifactr.core import (
    PEOPLES_SECTIONS,
    SECTIONS,
    ArtifactId,
    Carried,
    DroppedLine,
    Origin,
    Section,
    SummaryLine,
    Thread,
)
from artifactr.workspace import Workspace

__all__ = [
    "MAX_QUOTE",
    "MIN_QUOTE",
    "Source",
    "carried",
    "check",
    "instruction",
    "sources",
]

MIN_QUOTE: Final = 8
"""The fewest characters a quote may have: a shorter one is in too many messages to say which."""

MAX_QUOTE: Final = 300
MAX_STATEMENT: Final = 600

SUMMARY_MARK: Final = "artifactr.summary"
_ARTIFACT_ID: Final = re.compile(r"art_[0-9a-f]{16}")
_QUOTESUMMARY_MARKS: Final = "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb`"


def _normal(text: str) -> str:
    return " ".join(text.split())


# ─── asking for a summary ─────────────────────────────────────────────────────


def instruction(note: str, upto: str | None, *, earlier: bool) -> str:
    """The one message the thread's own next request ends with, to ask for a summary.

    Args:
        note: What the person asked to keep.
        upto: How the first message that stays word for word begins; the lines stop before it.
        earlier: Whether a summary of still older turns is already at the start.
    """
    sections = ", ".join(SECTIONS)
    stop = (
        f' Cover everything before the message that begins "{upto}", and nothing from it on.'
        if upto
        else " Leave out the newest two turns."
    )
    before = (
        " The summary at the start already covers what came before it: write no line for that."
        if earlier
        else ""
    )
    asked = f"\nWhat the person asked you to keep: {note.strip()}" if note.strip() else ""
    return (
        "<summary-request>\n"
        "Do not continue the conversation and do not call any tool. Write a summary of the "
        f"conversation so far, as plain text, one line each, in exactly this form:\n"
        '  section | statement | "quote"\n'
        f"The sections are {sections}. goal: what the people want. decided: what was decided, "
        "and by whom. limits: what must not be done. open: what is still unanswered or "
        "unfinished. facts: exact values such as names, numbers, links and paths.\n"
        f"The quote is copied letter for letter from one message in the conversation, "
        f"{MIN_QUOTE} to 200 characters. A goal, decided, limits or open line must quote what a "
        "person wrote or answered, not what the agent replied or a tool returned."
        f"{stop}{before}{asked}\n"
        "Begin with the first line and add nothing else.\n"
        "</summary-request>"
    )


# ─── checking what came back ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Source:
    """The text of one part of a message: whose words it is, and the artifacts it is tied to."""

    text: str
    """Normalized: white space collapsed to single spaces."""

    origin: Origin
    artifacts: frozenset[ArtifactId] = field(default_factory=frozenset[ArtifactId])


def sources(
    messages: Iterable[ModelMessage], followed: Collection[ArtifactId] = ()
) -> list[Source]:
    """Each part of the messages that a quote may be in, in order.

    A person's words are a prompt they wrote and what they answered to a question. What the
    application told the agent of the workspace, what changed in it, and every tool's result are
    not. An artifact's content reaches the model as a shown piece and as a ``read_artifact``
    result, and other results may name one, so each part is tied to the artifacts it shows, the
    ones its call named, and any it names in its text.
    """
    found = list(messages)
    arguments: dict[str, Mapping[str, Any]] = {
        part.tool_call_id: part.args_as_dict()
        for message in found
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    }
    known = set(followed) | {
        value
        for args in arguments.values()
        for value in [args.get("artifact_id")]
        if isinstance(value, str)
    }

    known |= {
        artifact
        for message in found
        for part in (message.parts if isinstance(message, ModelRequest) else ())
        if (artifact := shown_artifact(part)) is not None
    }
    made: list[Source] = []

    def add(text: str, origin: Origin, tied: Iterable[str] = ()) -> None:
        normal = _normal(text)
        if not normal:
            return
        named = set(_ARTIFACT_ID.findall(text)) | {k for k in known if k in text}
        made.append(Source(normal, origin, frozenset({*tied, *named})))

    for message in found:
        if isinstance(message, ModelResponse):
            for part in message.parts:
                if isinstance(part, TextPart):
                    add(part.content, "agent")
        else:
            for part in message.parts:
                _request_part(part, arguments, add)
    return made


def _request_part(part: Any, arguments: Mapping[str, Mapping[str, Any]], add: Any) -> None:
    if isinstance(part, ToolReturnPart):
        if part.tool_name in PEOPLES_WORDS:
            add("\n".join(_strings(part.content)), "person")
            return
        args = arguments.get(part.tool_call_id, {})
        tied = [value] if isinstance(value := args.get("artifact_id"), str) else []
        add(part.model_response_str(), "tool", tied)
    elif isinstance(part, UserPromptPart):
        if isinstance(part.content, str):
            wrapper = part.content.startswith("<workspace-changes>")
            add(part.content, "tool" if wrapper else "person")
            return

        for item in part.content:
            if isinstance(item, str):
                add(item, "person")
            elif isinstance(item, TextContent):
                artifact = shown_artifact(part)
                if item.metadata and SUMMARY_MARK in item.metadata:
                    continue  # a summary is no source of another
                add(
                    item.content,
                    "person" if not item.metadata else "tool",
                    [artifact] if artifact else [],
                )


def _strings(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in cast("list[object]", value):
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in cast("dict[str, object]", value).values():
            yield from _strings(item)


_LINE = re.compile(r"^\s*(?:[-*•]\s*)?([A-Za-z]+)\s*\|(.*)$")


def check(answer: str, found: Sequence[Source]) -> tuple[list[SummaryLine], list[DroppedLine]]:
    """The lines of a model's answer whose quotes are in the sources, and those that are not.

    A line is kept when its quote, letter for letter once white space is normalized, is in a
    source, and, for a line of a section that needs a person's words, in a person's. A line
    is tied to every artifact any message holding its quote is tied to.
    """
    kept: list[SummaryLine] = []
    dropped: list[DroppedLine] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in answer.splitlines():
        if not raw.strip():
            continue
        match = _LINE.match(raw)
        if match is None or "|" not in match.group(2) or match.group(1).lower() not in SECTIONS:
            dropped.append(DroppedLine(text=_normal(raw)[:MAX_STATEMENT], reason="not in the form"))
            continue
        section: Section = next(s for s in SECTIONS if s == match.group(1).lower())
        statement, _, quote_text = match.group(2).rpartition("|")
        text, quote = _normal(statement), _normal(quote_text).strip(_QUOTESUMMARY_MARKS)
        quote = quote.strip()
        reason = _refusal(section, text, quote, found)
        if reason is not None:
            dropped.append(DroppedLine(text=_normal(raw)[:MAX_STATEMENT], reason=reason))
            continue
        holding = [source for source in found if quote in source.text]
        allowed = [
            source
            for source in holding
            if section not in PEOPLES_SECTIONS or source.origin == "person"
        ]
        key = (section, text, quote)
        if key in seen:
            dropped.append(DroppedLine(text=text, reason="said twice"))
            continue
        seen.add(key)
        origin: Origin = (
            "person" if any(s.origin == "person" for s in allowed) else allowed[0].origin
        )
        tied = sorted({artifact for source in holding for artifact in source.artifacts})
        kept.append(
            SummaryLine(
                section=section, text=text, quote=quote, origin=origin, artifacts=tuple(tied)
            )
        )
    return kept, dropped


def _refusal(section: str, text: str, quote: str, found: Sequence[Source]) -> str | None:
    if not text or len(text) > MAX_STATEMENT:
        return "its statement is empty or too long"
    if not MIN_QUOTE <= len(quote) <= MAX_QUOTE:
        return f"its quote is not {MIN_QUOTE} to {MAX_QUOTE} characters"
    holding = [source for source in found if quote in source.text]
    if not holding:
        return "its quote is in no message"
    if section in PEOPLES_SECTIONS and not any(s.origin == "person" for s in holding):
        return "it needs a person's own words, and its quote is not in any"
    return None


# ─── what is open ─────────────────────────────────────────────────────────────


async def carried(workspace: Workspace, thread: Thread) -> tuple[Carried, ...]:
    """The thread's open items, by id, as the log has them now.

    They are proposals awaiting review, calls awaiting approval, questions awaiting an answer,
    and the artifacts the thread follows.
    """
    items: list[Carried] = [
        Carried(kind="proposal", id=proposal.id, artifact_id=proposal.artifact_id)
        for proposal in await workspace.proposals()
        if proposal.thread_id == thread.id
    ]
    for run in await workspace.runs(thread_id=thread.id, status="paused"):
        for request in run.pending:
            if request.tool_call_id in run.answers:
                continue
            about = request.args.get("artifact_id")
            items.append(
                Carried(
                    kind=request.kind,
                    id=request.tool_call_id,
                    tool=request.tool_name,
                    artifact_id=about if isinstance(about, str) else None,
                )
            )
    items += [Carried(kind="artifact", id=a, artifact_id=a) for a in thread.focus]
    return tuple(items)
