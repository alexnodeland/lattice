"""What was said in a chat, and how it is looked for (ADR-0121, RFC-0018).

Every envelope that says something leaves one row of text, written in the transaction that logs
it: a message, a notice, a tool's result. Core decides what the text is, and a storage keeps it.
A search is by words; this module is the one place that says what a word is, what the query
means and what an extract shows, so memory, SQLite and PostgreSQL answer alike.
"""

import itertools
import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, JsonValue

from artifactr.core.actors import Actor
from artifactr.core.events import DeferredAnswered, KnownEvent, MessagePosted, ToolReturned
from artifactr.core.ids import RunId
from artifactr.core.questions import ASK_USER

__all__ = [
    "MAX_EXTRACT",
    "MAX_QUERY",
    "MAX_SAID",
    "MOST_HITS",
    "SEARCH_TOOLS",
    "Hit",
    "Line",
    "Said",
    "SaidKind",
    "Search",
    "Searched",
    "Span",
    "accents",
    "answer_text",
    "extract_of",
    "fold",
    "said_by",
    "score_of",
    "search_of",
    "words_of",
]

SaidKind = Literal["message", "notice", "result", "answer"]
"""What a row of text is: a message or a notice a person or agent posted, a tool's result, or a
person's answer to the agent's questions."""

MAX_SAID: Final = 100_000
"""The most characters kept of one thing said: what a compaction takes out of a chat is a tool's
result, which the log keeps 2,000 characters of."""

MAX_QUERY: Final = 500
"""The most characters a query may have."""

MAX_EXTRACT: Final = 300
"""The most characters of an extract."""

MOST_HITS: Final = 50
"""The most hits a page holds."""

SEARCH_TOOLS: Final = frozenset({"search_conversation", "read_conversation", "read_summaries"})
"""The agent's tools that look a chat up. Their results aren't kept as said, or a search would
find the searches before it."""

type Span = tuple[int, int]
"""Where a match is in an extract: the offset it starts at, and the one it ends before."""


@dataclass(frozen=True)
class Said:
    """The text one event of a result leaves for search."""

    event: int
    """The place of the event in the result's ``events``, whose envelope's ``seq`` it takes."""

    kind: SaidKind
    text: str


def said_by(events: Sequence[KnownEvent], *, whole: str | None = None) -> tuple[Said, ...]:
    """What the events say, as rows of text, for the ones that say something.

    Args:
        events: A result's events.
        whole: What a tool returned, all of it: the event keeps the first 2,000 characters.
            Without it a result is its event's summary.

    A tool's result is not kept if the tool looks the chat up, and what is empty isn't kept.
    A NUL character is dropped: PostgreSQL's text can't hold one.
    """
    rows: list[Said] = []
    for place, event in enumerate(events):
        match event:
            case MessagePosted():
                kind: SaidKind = event.kind
                text = event.content
            case ToolReturned() if event.tool_name not in SEARCH_TOOLS:
                kind, text = "result", event.summary if whole is None else whole
            case DeferredAnswered() if event.tool_name == ASK_USER and not event.by_message:
                kind, text = "answer", answer_text(event.answer)
            case _:
                continue
        text = text.replace("\x00", "")[:MAX_SAID]
        if text.strip():
            rows.append(Said(event=place, kind=kind, text=text))
    return tuple(rows)


def answer_text(answer: JsonValue) -> str:
    """The words of a person's answer to the agent's questions, as one text.

    What the answer holds that is text, in order: the labels chosen, the person's own words, or
    their reply. Which question each answers is in the request, which the answer doesn't carry.
    """
    if isinstance(answer, str):
        return answer
    if isinstance(answer, list):
        return "\n".join(part for each in answer if (part := answer_text(each)))
    if isinstance(answer, dict):
        return "\n".join(part for each in answer.values() if (part := answer_text(each)))
    return ""


# ─── what a query means ───────────────────────────────────────────────────────

_WORD: Final = re.compile(r"[^\W_]+")
"""A word is a run of letters and digits: what ``unicode61`` splits at, and what the PostgreSQL
storage's text is cut into before it is indexed."""


def accents() -> tuple[str, str]:
    """The lower case letters of Latin-1 that have an accent, and each one without it.

    Only these are folded by memory and PostgreSQL, where folding costs a pass over every
    character of every text for each letter listed; SQLite's FTS5 folds every accent there is.
    """
    found: dict[str, str] = {}
    for code in range(0xC0, 0x100):
        letter = chr(code).lower()
        plain = "".join(
            c for c in unicodedata.normalize("NFD", letter) if not unicodedata.combining(c)
        )
        if plain != letter and len(plain) == 1:
            found.setdefault(letter, plain)
    return "".join(found), "".join(found.values())


_PLAIN: Final = str.maketrans(*accents())


def fold(word: str) -> str:
    """A word as it is looked up: in lower case, and a Latin-1 letter without its accent."""
    return word.lower().translate(_PLAIN)


def words_of(text: str) -> tuple[str, ...]:
    """The words of a text, folded, in order. A query is nothing but these: never syntax."""
    return tuple(fold(found) for found in _WORD.findall(text))


def score_of(text: str, words: Sequence[str]) -> float:
    """How much of a text its matches are, from the text alone.

    It is the share of the text's words that are one of the query's, or begin the last. Nothing
    else in the database moves it, so a page of a search is the same whatever is written elsewhere
    between two (artifactr ADR-0121).
    """
    found = words_of(text)
    if not found or not words:
        return 0.0
    wanted = set(words)
    return sum(1 for word in found if word in wanted or word.startswith(words[-1])) / len(found)


@dataclass(frozen=True)
class Search:
    """A query, as every storage is asked it."""

    words: tuple[str, ...]
    """What the query holds, folded. Every word must be in a row, and the last may be only the
    beginning of one, so that a query typed so far finds what it is typing."""

    typed: str
    """The query as it was typed, for the second chance: a row that has it, anywhere in its text."""

    as_typed: bool = False
    """Whether it is that second chance: where no row has the words, the query is looked for as
    typed, which finds part numbers, paths and writing that has no spaces."""


def search_of(query: str, *, as_typed: bool = False) -> Search:
    """What a storage is asked for a query: its words, and the text as it was typed."""
    return Search(words=words_of(query), typed=query.strip(), as_typed=as_typed)


# ─── what a hit shows ─────────────────────────────────────────────────────────


def extract_of(text: str, search: Search) -> tuple[str, tuple[Span, ...], int]:
    """Up to :data:`MAX_EXTRACT` characters of ``text`` around its first match, and the matches.

    The matches are offsets in the extract, every one of them that it holds; no markup is put
    in the text. With no match, it is the beginning of the text. The third is where in the text
    the extract begins.
    """
    found = _matches(text, search)
    first = next(found, None)
    at = 0 if first is None else first[0]
    start = max(0, min(at - MAX_EXTRACT // 3, len(text) - MAX_EXTRACT))
    end = start + MAX_EXTRACT
    shown: list[Span] = []
    for a, b in itertools.chain([] if first is None else [first], found):
        if a >= end:
            break  # a long text isn't read on past what is shown
        shown.append((a - start, min(b, end) - start))
    return text[start:end], tuple(shown), start


def _loose(word: str) -> str:
    """A word in lower case and without any accent, as SQLite's FTS5 reads it.

    It marks what that finds. Memory and PostgreSQL find fewer, so what they find is marked too.
    """
    return "".join(
        c for c in unicodedata.normalize("NFKD", word.lower()) if not unicodedata.combining(c)
    )


def _matches(text: str, search: Search) -> Iterator[Span]:
    """Where the words, or the text as typed, are in a text, in order, as far as it is read."""
    if search.as_typed or not search.words:
        pattern = re.compile(re.escape(search.typed), re.IGNORECASE)
        yield from (found.span() for found in pattern.finditer(text))
        return
    last = len(search.words) - 1
    wanted = [_loose(word) for word in search.words]
    for found in _WORD.finditer(text):
        word = _loose(found.group())
        if any(
            word == w or (place == last and word.startswith(w)) for place, w in enumerate(wanted)
        ):
            yield found.span()


# ─── what is returned ─────────────────────────────────────────────────────────


class Line(BaseModel):
    """One thing said in a chat, as its reader may read it."""

    model_config = ConfigDict(frozen=True)

    seq: int
    kind: SaidKind
    actor: Actor
    """Who said it."""

    ts: datetime
    run_id: RunId | None = None
    tool: str | None = None
    """The tool a result is of."""

    text: str


class Hit(BaseModel):
    """One thing said that a search found, with where the words are in it."""

    model_config = ConfigDict(frozen=True)

    seq: int
    kind: SaidKind
    actor: Actor
    ts: datetime
    run_id: RunId | None = None
    tool: str | None = None
    extract: str
    """Up to 300 characters around the first match."""

    offset: int = 0
    """Where in the whole text the extract begins, counting characters from 0."""

    length: int = 0
    """How long the whole text is, which may be long: up to 100,000 characters."""

    matches: tuple[Span, ...] = ()
    """Where the matches are in the extract, as offsets."""


class Searched(BaseModel):
    """A page of a search: its hits, best first, and where the next page starts."""

    model_config = ConfigDict(frozen=True)

    hits: tuple[Hit, ...] = ()
    next: str | None = None
    """What to pass as ``before`` for the next page; ``None`` where there is no more."""
