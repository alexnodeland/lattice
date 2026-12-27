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
from typing import Final

from pydantic_ai import ModelMessage, ModelResponse, TextPart, ToolReturnPart

from artifactr.agent.compaction import boundary_index, is_summary, said_in, turns_of
from artifactr.agent.shown import ties
from artifactr.core import (
    PEOPLES_SECTIONS,
    SEARCH_TOOLS,
    SECTIONS,
    ArtifactId,
    Carried,
    Compaction,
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
    "listed",
    "looked_up",
    "replies",
    "rests_on_lookup",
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


MOST_LINES: Final = 80
"""The most lines a summary is asked for at once: about what a model writes in one answer."""

_BEGINNING: Final = 60


def listed(covered: Sequence[ModelMessage]) -> list[str]:
    """How each message a person wrote begins, in order, of those a summary is to cover.

    A model told only where to stop writes of what it read last, or of the whole; given the
    messages by number, it goes through them (ADR-0116).
    """
    turns = turns_of([message for message in covered if not is_summary(message)])
    return [_beginning(turn) for turn in turns]


def _beginning(turn: Sequence[ModelMessage]) -> str:
    said = (t for part in turn[0].parts for t, origin in said_in(part) if origin == "person")
    return _normal(next(said, ""))[:_BEGINNING] or "(no words)"


def instruction(note: str, older: Sequence[str], *, earlier: bool) -> str:
    """The one message the thread's own next request ends with, to ask for a summary.

    Args:
        note: What the person asked to keep.
        older: How each message it is to cover begins, as :func:`listed` says.
        earlier: Whether a summary of still older turns is already at the start.
    """
    messages = "\n".join(f'{number}. "{text}"' for number, text in enumerate(older, 1))
    before = (
        "What stands before message 1, the summary among it, is kept as it is: quote nothing "
        "from there.\n"
        if earlier
        else ""
    )
    most = (
        f" Write {MOST_LINES} lines at most: choose what matters most, from the whole list."
        if len(older) * 2 > MOST_LINES
        else ""
    )
    asked = f"What the person asked you to keep: {note.strip()}\n" if note.strip() else ""
    return (
        "<summary-request>\n"
        "Do not continue the conversation and do not call any tool. Write down what must be "
        "remembered of its older part. The older part is these messages, with the replies and the "
        f"results that belong to them, and nothing else:\n{messages}\n"
        "Write plain text, one line each, in exactly this form:\n"
        '  number | section | statement | "quote"\n'
        "For example, for message 4:\n"
        '  4 | decided | The hall is booked for the 3rd of May | "I booked the hall for 3 May"\n'
        "The number is the message's in the list. The sections are goal (what the people want), "
        "decided (what was decided), limits (what must not be done), open (what is unanswered or "
        "unfinished) and facts (exact values: names, numbers, dates, links).\n"
        f"The quote is copied letter for letter, {MIN_QUOTE} to 200 characters, from that "
        "message, from the reply to it or from what a tool returned for it. A goal, decided, "
        "limits or open line quotes the message itself.\n"
        f"{before}{asked}"
        f"Start with message 1 and end with message {len(older)}: one or two lines for each that "
        f"says anything worth keeping, and none for one that doesn't.{most} Add nothing else.\n"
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


def looked_up(messages: Iterable[ModelMessage]) -> bool:
    """Whether the messages hold a result of a lookup of the chat.

    What a model wrote after reading one may be of anything: its lines are marked, and no
    artifact is named (ADR-0121).
    """
    return any(
        isinstance(part, ToolReturnPart) and part.tool_name in SEARCH_TOOLS
        for message in messages
        for part in message.parts
    )


def rests_on_lookup(sent: Iterable[ModelMessage], compaction: Compaction | None) -> bool:
    """Whether what the model for a summary is sent holds what a lookup found.

    That is a lookup's result in the messages it is sent, or, in the summary in effect that
    stands for older ones, a line marked ``looked_up`` that is sent with its words: one a reader
    with something hidden reads as a quote alone says nothing of it (ADR-0121).
    """
    if looked_up(sent):
        return True
    return compaction is not None and any(
        line.looked_up and line.text and not line.faded for line in compaction.lines
    )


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
            if isinstance(part, ToolReturnPart) and part.tool_name in SEARCH_TOOLS:
                continue  # what a lookup found was said elsewhere: that is where it is quoted
            of = frozenset(tied.get((i, j), ()))
            made += [
                Source(normal, origin, of)
                for text, origin in said_in(part)
                if (normal := _normal(text))
            ]
    return made


_LINE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:(?:message\s*)?\d+[.)]?\s*\|\s*)?([a-z]+)\s*\|(.*)$", re.IGNORECASE
)
"""A line of an answer. The number of the message it is of is not looked at: its quote says."""

_ASKED: Final[dict[str, Section]] = {
    **{section: section for section in SECTIONS if section != "replies"},
    "fact": "facts",
    "limit": "limits",
}
"""The sections a model writes, by the names it writes them under."""

_CUT_SHORT = re.compile(r"^(?:\.\.\.|…)\s*|\s*(?:\.\.\.|…)$")
"""Dots at an end of a quote, for what was left out of it. What is between them is looked for as
strictly as any quote is, and is what is kept."""


def check(
    answer: str,
    found: Sequence[Source],
    read: Iterable[ArtifactId] = (),
    *,
    looked: bool = False,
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
        looked: Whether what the model had read holds a lookup of the chat, which may be of
            anything: each line is marked, as it is not tied to any artifact.
    """
    had = tuple(sorted(read))
    kept: list[SummaryLine] = []
    dropped: list[DroppedLine] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in answer.splitlines():
        if not raw.strip():
            continue
        match = _LINE.match(raw)
        if match is None or "|" not in match.group(2) or match.group(1).lower() not in _ASKED:
            dropped.append(
                DroppedLine(
                    text=_normal(raw)[:MAX_STATEMENT],
                    reason="not in the form",
                    read=had,
                    looked_up=looked,
                )
            )
            continue
        section = _ASKED[match.group(1).lower()]
        statement, _, quote_text = match.group(2).rpartition("|")
        text, quote = _normal(statement), _normal(quote_text).strip(_QUOTE_MARKS)
        quote = _CUT_SHORT.sub("", quote.strip())
        reason = _refusal(section, text, quote, found)
        if reason is not None:
            dropped.append(
                DroppedLine(
                    text=_normal(raw)[:MAX_STATEMENT], reason=reason, read=had, looked_up=looked
                )
            )
            continue
        key = (section, text, quote)
        if key in seen:
            dropped.append(DroppedLine(text=text, reason="said twice", read=had, looked_up=looked))
            continue
        seen.add(key)
        origin, tied = _held(quote, found)
        kept.append(
            SummaryLine(
                section=section,
                text=text,
                quote=quote,
                origin=origin,
                artifacts=tied,
                read=had,
                looked_up=looked,
            )
        )
    return kept, dropped


def _held(quote: str, found: Sequence[Source]) -> tuple[Origin, tuple[ArtifactId, ...]]:
    """Whose words a quote is in, and the artifacts it is of: those of every source holding it.

    It is of none if one of them shows none, since everyone in the thread reads it there.
    """
    holding = [source for source in found if quote in source.text]
    origin: Origin = "person" if any(s.origin == "person" for s in holding) else holding[0].origin
    if not all(source.artifacts for source in holding):
        return origin, ()
    return origin, tuple(sorted({artifact for s in holding for artifact in s.artifacts}))


_SENTENCE = re.compile(r"(?<=[.!?])\s")
MAX_REPLY: Final = 200
"""The most characters kept of a reply that no line quotes."""


def replies(
    covered: Sequence[ModelMessage], lines: Sequence[SummaryLine]
) -> tuple[SummaryLine, ...]:
    """How each of the agent's replies began that no line quotes, as a line of its own.

    So a turn a model wrote nothing of still says what was done in it. No model writes these
    (ADR-0116): each is a quote, of no artifact, since everyone in the thread reads what the agent
    replied. One too short to be a quote, such as "Done.", says nothing and is left out.

    Args:
        covered: The messages the summary covers.
        lines: The lines that were kept.
    """
    began: list[SummaryLine] = []
    for turn in turns_of([message for message in covered if not is_summary(message)]):
        said = [
            text
            for message in turn
            if isinstance(message, ModelResponse)
            for part in message.parts
            if isinstance(part, TextPart) and (text := _normal(part.content))
        ]
        if not said or any(line.quote in said[-1] for line in lines):
            continue
        quote = _SENTENCE.split(said[-1], maxsplit=1)[0][:MAX_REPLY].strip()
        if len(quote) >= MIN_QUOTE:
            began.append(SummaryLine(section="replies", text="", quote=quote, origin="agent"))
    return tuple(began)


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
