"""The older turns of a long chat, as lines the model reads in their place (ADR-0112, RFC-0018).

A summary is written once by a model, checked by lattice, and then is data: lines, each a
statement with the quote from the conversation it rests on. A request reads it from the thread's
compaction and renders it as one message at the start, the same bytes every time (no times, no
counts), so a provider's prompt cache keeps it as it keeps everything else (ADR-0109).

- :func:`~artifactr.agent.compaction.view` is what each request does, to what it sends alone.
- :func:`instruction` is the one message the request for a summary ends with.
- :func:`sources` and :func:`check` find the message each quote is in, and keep the lines whose
  quote is in one that may be the source of that line's section.
"""

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, cast

from pydantic_ai import (
    ModelMessage,
    ModelRequestPart,
    ModelResponsePart,
    TextContent,
    TextPart,
    ToolReturnPart,
    UserPromptPart,
)

from artifactr.agent.compaction import PEOPLES_WORDS, boundary_index, is_summary
from artifactr.agent.shown import CHANGES, ties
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
from lattice_core.text import names

__all__ = [
    "MAX_QUOTE",
    "MIN_QUOTE",
    "Source",
    "carried",
    "check",
    "instruction",
    "known",
    "sources",
    "unseen",
]

MIN_QUOTE: Final = 8
"""The fewest characters a quote may have: a shorter one is in too many messages to say which."""

MAX_QUOTE: Final = 300
MAX_STATEMENT: Final = 600

_QUOTE_MARKS: Final = "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb`"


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
    """The text of one part of a message: whose words it is, and the artifacts it shows."""

    text: str
    """Normalized: white space collapsed to single spaces."""

    origin: Origin
    artifacts: frozenset[ArtifactId] = field(default_factory=frozenset[ArtifactId])


async def known(workspace: Workspace) -> dict[ArtifactId, set[str]]:
    """Every artifact the workspace's actor may read, with the ids that name it.

    They are its own and those of the proposals about it, as a call that proposed one returned
    the proposal's alone.
    """
    ids = {a.id: {a.id} for a in await workspace.artifacts(include_archived=True)}
    for proposal in await workspace.proposals(status=None):
        ids.setdefault(proposal.artifact_id, {proposal.artifact_id}).add(proposal.id)
    return ids


def unseen(
    history: Sequence[ModelMessage],
    after: str | None,
    upto: str,
    hidden: Mapping[ArtifactId, Collection[str]],
) -> tuple[ArtifactId, ...]:
    """The hidden artifacts that the turns a summary newly covers show, by id, in order.

    What was read of them isn't in the request for the summary, so no line is of it, and once the
    summary stands in for those turns nothing says that it was there. The turns are looked at as
    they were saved: an earlier compaction may have cleared the very result that names one.

    Args:
        history: The thread's messages, whole.
        after: The ``run_id`` the summary in effect ends at, or ``None`` before the first.
        upto: The ``run_id`` the new one ends at.
        hidden: The artifacts hidden from whom it is written for, each with the ids that name it.
    """
    if not hidden:
        return ()
    start = None if after is None else boundary_index(history, after)
    covered = history[start or 0 : boundary_index(history, upto)]
    found = ties(covered, hidden).values()
    return tuple(sorted({artifact for artifacts in found for artifact in artifacts}))


def sources(
    messages: Sequence[ModelMessage], tied: Mapping[tuple[int, int], Collection[ArtifactId]]
) -> list[Source]:
    """Each part of the messages that a quote may be in, in order.

    A person's words are a prompt they wrote and what they answered to a question. What the
    application told the agent of the workspace, what changed in it, and every tool's result are
    not.

    Args:
        messages: The messages the model was sent. A summary among them is no source of another.
        tied: The artifacts each part shows, as :func:`~artifactr.agent.shown.ties` says.
    """
    made: list[Source] = []
    for i, message in enumerate(messages):
        if is_summary(message):
            continue
        for j, part in enumerate(message.parts):
            of = frozenset(tied.get((i, j), ()))
            made += [
                Source(normal, origin, of)
                for text, origin in _said(part)
                if (normal := _normal(text))
            ]
    return made


def _said(part: ModelRequestPart | ModelResponsePart) -> Iterable[tuple[str, Origin]]:
    """The texts of a part, and whose words each is."""
    match part:
        case TextPart(content=text):
            yield text, "agent"
        case ToolReturnPart(tool_name=tool) if tool in PEOPLES_WORDS:
            yield "\n".join(_strings(part.content)), "person"
        case ToolReturnPart():
            yield part.model_response_str(), "tool"
        case UserPromptPart(content=str(text)):
            yield text, "tool" if text.startswith(CHANGES) else "person"
        case UserPromptPart(content=content):
            for item in content:
                if isinstance(item, str):
                    yield item, "person"
                elif isinstance(item, TextContent):
                    yield item.content, "tool" if item.metadata else "person"
        case _:
            pass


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


def check(
    answer: str, found: Sequence[Source], read: Iterable[ArtifactId] = ()
) -> tuple[list[SummaryLine], list[DroppedLine]]:
    """The lines of a model's answer whose quotes are in the sources, and those that are not.

    A line is kept when its quote, letter for letter once white space is normalized, is in a
    source, and, for a line of a section that needs a person's words, in a person's. A line
    is tied to every artifact the messages holding its quote show, and to none if one of them
    shows none, since everyone in the thread reads the quote there.

    Args:
        answer: What the model answered.
        found: The parts a quote may be in.
        read: The artifacts that what the model had read shows. Each line has them, since its
            statement may be of any, whatever it quotes.
    """
    had = tuple(sorted(read))
    kept: list[SummaryLine] = []
    dropped: list[DroppedLine] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in answer.splitlines():
        if not raw.strip():
            continue
        match = _LINE.match(raw)
        if match is None or "|" not in match.group(2) or match.group(1).lower() not in SECTIONS:
            dropped.append(
                DroppedLine(text=_normal(raw)[:MAX_STATEMENT], reason="not in the form", read=had)
            )
            continue
        section: Section = next(s for s in SECTIONS if s == match.group(1).lower())
        statement, _, quote_text = match.group(2).rpartition("|")
        text, quote = _normal(statement), _normal(quote_text).strip(_QUOTE_MARKS)
        quote = quote.strip()
        reason = _refusal(section, text, quote, found)
        if reason is not None:
            dropped.append(DroppedLine(text=_normal(raw)[:MAX_STATEMENT], reason=reason, read=had))
            continue
        holding = [source for source in found if quote in source.text]
        key = (section, text, quote)
        if key in seen:
            dropped.append(DroppedLine(text=text, reason="said twice", read=had))
            continue
        seen.add(key)
        origin: Origin = (
            "person" if any(s.origin == "person" for s in holding) else holding[0].origin
        )
        tied = {artifact for source in holding for artifact in source.artifacts}
        if not all(source.artifacts for source in holding):
            tied = set[ArtifactId]()
        kept.append(
            SummaryLine(
                section=section,
                text=text,
                quote=quote,
                origin=origin,
                artifacts=tuple(sorted(tied)),
                read=had,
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


async def carried(
    workspace: Workspace, thread: Thread, ids: Mapping[ArtifactId, Collection[str]]
) -> tuple[Carried, ...]:
    """The thread's open items, by id, as the log has them now.

    They are proposals awaiting review, calls awaiting approval, questions awaiting an answer,
    and the artifacts the thread follows. A call is about each artifact it names, by ``ids``.
    """
    items: list[Carried] = [
        Carried(kind="proposal", id=proposal.id, artifacts=(proposal.artifact_id,))
        for proposal in await workspace.proposals()
        if proposal.thread_id == thread.id
    ]
    for run in await workspace.runs(thread_id=thread.id, status="paused"):
        for request in run.pending:
            if request.tool_call_id in run.answers:
                continue
            said = [request.args, request.review] if request.kind == "approval" else []
            about = [a for a, named in ids.items() if any(names(of, named) for of in said)]
            items.append(
                Carried(
                    kind=request.kind,
                    id=request.tool_call_id,
                    tool=request.tool_name,
                    artifacts=tuple(sorted(about)),
                )
            )
    items += [Carried(kind="artifact", id=a, artifacts=(a,)) for a in thread.focus]
    return tuple(items)
