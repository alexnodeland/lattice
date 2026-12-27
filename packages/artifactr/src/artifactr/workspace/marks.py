"""Whose private rows a save writes: the rule every storage keeps, in one place (ADR-0124).

A row is private to one person, or to no one. A storage keeps the mark in a column beside the row
and works it out here, from what it already holds and what the save makes, so memory, SQLite and
PostgreSQL agree. Nothing here makes anything private: a mark is only ever *carried*, from the rows
a save is about to the rows it writes, or given by whoever calls :meth:`Transaction.save`, which no
command or setting does yet.

- **An entity** (an artifact, a proposal or a thread) keeps its mark once stored; a new one has the
  mark it is given. A run has its thread's.
- **What a chat says is the chat's.** The events of a thread and of a run in it (messages, tool
  calls and results, runs, summaries, focus, mode, settings, feedback, application events) are as
  private as the thread, whatever they name; so are the history, what was said, the runs and the
  message ids it uses. A tool's result about a shared file is the chat's, not the file's.
- **Only what is about an item itself is the item's:** a revision is its artifact's, and the events
  that create, change or archive an artifact, or create or resolve a proposal, are the artifact's
  or the proposal's, or else the thread's (:data:`EVENT_RULE` says which for every type).
- **A change that a private chat made to something shared** is public, and says where it came
  from: its ``origin`` is the person whose private chat did it, so that what only that chat knew
  can be left out.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from artifactr.core import (
    AlreadyExists,
    ArtifactId,
    CommitResult,
    Envelope,
    MessageId,
    NotFound,
    ProposalId,
    RunId,
    ThreadId,
)
from artifactr.workspace.reader import Seen

__all__ = [
    "EVENT_RULE",
    "NOTHING_PRIVATE",
    "Marks",
    "Owners",
    "Privately",
    "Touched",
    "derive",
    "refuse",
    "touched",
]


EVENT_RULE: Final[Mapping[str, Literal["item", "thread"]]] = {
    "thread_created": "thread",
    "thread_mode_changed": "thread",
    "thread_renamed": "thread",
    "thread_setting_changed": "thread",
    "thread_compacted": "thread",
    "focus_changed": "thread",
    "message_posted": "thread",
    "artifact_created": "item",
    "artifact_changed": "item",
    "artifact_archived": "item",
    "proposal_created": "item",
    "proposal_resolved": "item",
    "run_started": "thread",
    "tool_called": "thread",
    "tool_returned": "thread",
    "run_paused": "thread",
    "deferred_answered": "thread",
    "run_ended": "thread",
    "feedback_given": "thread",
    "app_event": "thread",
}
"""Whose mark each type of event takes: ``item``, the artifact's or proposal's it is about, or
``thread``, its thread's, whatever it names. A type that isn't here (an unknown one) takes its
thread's, which is the safer; a test fails for a type of :data:`~artifactr.core.Event` that has no
row."""


@dataclass(frozen=True)
class Privately:
    """What a save makes private, for the entities it creates: the person each is private to.

    A stored entity keeps its own mark, whatever is said here. Only whoever calls
    :meth:`~artifactr.workspace.Transaction.save` gives it, and nothing in artifactr does yet.
    """

    artifacts: Mapping[ArtifactId, str] = field(default_factory=dict[ArtifactId, str])
    proposals: Mapping[ProposalId, str] = field(default_factory=dict[ProposalId, str])
    threads: Mapping[ThreadId, str] = field(default_factory=dict[ThreadId, str])


NOTHING_PRIVATE: Final = Privately()
"""Makes nothing private."""


@dataclass
class Owners:
    """Whom each stored entity is private to: an entry for every one that is stored at all.

    An id that isn't here isn't stored. This is what is stored, whether the reader may read it or
    not.
    """

    artifacts: dict[ArtifactId, str | None] = field(default_factory=dict[ArtifactId, str | None])
    proposals: dict[ProposalId, str | None] = field(default_factory=dict[ProposalId, str | None])
    threads: dict[ThreadId, str | None] = field(default_factory=dict[ThreadId, str | None])
    runs: dict[RunId, str | None] = field(default_factory=dict[RunId, str | None])
    messages: dict[MessageId, str | None] = field(default_factory=dict[MessageId, str | None])


@dataclass(frozen=True)
class Touched:
    """The ids of the entities a save writes, and of those that what it writes names."""

    artifacts: frozenset[ArtifactId]
    proposals: frozenset[ProposalId]
    threads: frozenset[ThreadId]
    runs: frozenset[RunId]
    messages: frozenset[MessageId] = frozenset()


@dataclass(frozen=True)
class Marks:
    """What a save's rows are private to, and whose private chat each change came from."""

    artifacts: Mapping[ArtifactId, str | None]
    proposals: Mapping[ProposalId, str | None]
    threads: Mapping[ThreadId, str | None]
    runs: Mapping[RunId, str | None]
    messages: Mapping[MessageId, str | None]
    artifact_origin: Mapping[ArtifactId, str | None]
    """For each artifact the save writes: the person whose private chat changed it, if one did."""
    proposal_origin: Mapping[ProposalId, str | None]
    events: tuple[tuple[str | None, str | None], ...]
    """For each envelope, in order: what it is private to, and its origin."""
    revisions: tuple[tuple[str | None, str | None], ...]
    """For each revision, in order: what it is private to, and its origin."""
    said: tuple[str | None, ...]
    """For each thing said, in order: what it is private to."""


def _subjects(event: object) -> tuple[ArtifactId | None, ProposalId | None]:
    """The artifact and proposal an event is about; a thread's own events have neither."""
    return getattr(event, "artifact_id", None), getattr(event, "proposal_id", None)


def _thread_of(event: object) -> ThreadId | None:
    return getattr(event, "thread_id", None)


def touched(result: CommitResult) -> Touched:
    """The ids whose marks a save needs: what it writes, and what each thing it writes names."""
    artifacts = {a.id for a in result.artifacts} | {r.artifact_id for r in result.revisions}
    proposals = {p.id for p in result.proposals}
    threads = {t.id for t in result.threads} | {r.thread_id for r in result.runs}
    threads |= {p.thread_id for p in result.proposals if p.thread_id is not None}
    for event in result.events:
        artifact_id, proposal_id = _subjects(event)
        artifacts |= {artifact_id} if artifact_id is not None else set()
        proposals |= {proposal_id} if proposal_id is not None else set()
        thread_id = _thread_of(event)
        threads |= {thread_id} if thread_id is not None else set()
    return Touched(
        artifacts=frozenset(artifacts),
        proposals=frozenset(proposals),
        threads=frozenset(threads),
        runs=frozenset(r.id for r in result.runs),
        messages=frozenset(result.messages),
    )


def refuse(result: CommitResult, owners: Owners, privately: Privately, seen: Seen) -> None:
    """Refuse a save that would write a row private to someone else than this transaction reads as.

    Whatever core decided: an id that a create names may be that of a private row that core was
    never shown. The refusal says what is said of any used id, or any missing thread, so it tells
    nothing of what the row is. A keeper reads, and so writes, everything.

    Raises:
        AlreadyExists: If it writes an entity or a message id whose stored row is private to
            someone else.
        NotFound: If something it writes, an event, a revision, a proposal or a run, names a
            thread, artifact or proposal that is.
        ValueError: If it makes a row private to anyone but this transaction's own reader.
    """
    if seen.everyone:
        return
    for kind, stored, written in (
        ("artifact", owners.artifacts, [a.id for a in result.artifacts]),
        ("proposal", owners.proposals, [p.id for p in result.proposals]),
        ("thread", owners.threads, [t.id for t in result.threads]),
        ("run", owners.runs, [r.id for r in result.runs]),
        ("message", owners.messages, list(result.messages)),
    ):
        for entity_id in written:
            if entity_id in stored and not seen.reads(stored[entity_id]):
                raise AlreadyExists(kind, entity_id)
    names = [(_subjects(e), _thread_of(e)) for e in result.events]
    names += [((None, None), p.thread_id) for p in result.proposals]
    names += [((None, None), r.thread_id) for r in result.runs]
    names += [((r.artifact_id, None), None) for r in result.revisions]
    for (artifact_id, proposal_id), thread_id in names:
        for kind, entity_id, stored in (
            ("artifact", artifact_id, owners.artifacts),
            ("proposal", proposal_id, owners.proposals),
            ("thread", thread_id, owners.threads),
        ):
            if entity_id is not None and entity_id in stored and not seen.reads(stored[entity_id]):
                raise NotFound(kind, entity_id)
    for person in (*privately.artifacts.values(), *privately.proposals.values()):
        _own(person, seen)
    for person in privately.threads.values():
        _own(person, seen)


def refuse_history(thread_id: ThreadId, owners: Owners, seen: Seen) -> None:
    """Refuse to append history to a thread that isn't stored, or is private to someone else.

    History written before its thread would be public, and read by the agent of whoever the thread
    was later made private to. It says what is said of a thread that is missing, as :func:`refuse`
    does for what names one.

    Raises:
        NotFound: If the thread isn't stored, or is private to someone the reader isn't.
    """
    if thread_id not in owners.threads or not seen.reads(owners.threads[thread_id]):
        raise NotFound("thread", thread_id)


def _own(person: str, seen: Seen) -> None:
    if person != seen.person:
        raise ValueError("a transaction writes only rows that are private to its own reader")


def derive(
    result: CommitResult,
    envelopes: Sequence[Envelope],
    owners: Owners,
    privately: Privately,
) -> Marks:
    """Work out what each row of a save is private to, as the module says.

    ``owners`` holds every stored entity the save touches (:func:`touched`), and ``envelopes`` are
    the save's events, sealed, in the order of ``result.events``.
    """
    made = touched(result)
    artifacts = {i: _mark(i, owners.artifacts, privately.artifacts) for i in made.artifacts}
    proposals = {i: _mark(i, owners.proposals, privately.proposals) for i in made.proposals}
    threads = {i: _mark(i, owners.threads, privately.threads) for i in made.threads}
    runs = {
        run.id: owners.runs[run.id] if run.id in owners.runs else threads[run.thread_id]
        for run in result.runs
    }
    events: list[tuple[str | None, str | None]] = []
    changed_by: dict[ArtifactId, str | None] = {}
    said_in: dict[MessageId, str | None] = {}
    for envelope in envelopes:
        artifact_id, proposal_id = _subjects(envelope.event)
        thread = threads[envelope.thread_id] if envelope.thread_id is not None else None
        if EVENT_RULE.get(envelope.event.type) == "item":
            # An artifact's events are the artifact's alone: that a private proposal is accepted
            # must not hide from others that the file changed. A proposal's own are its, and else
            # the artifact's they name.
            of_artifact = artifacts[artifact_id] if artifact_id is not None else None
            if envelope.event.type.startswith("artifact_"):
                private = of_artifact
            else:
                private = _first(
                    proposals[proposal_id] if proposal_id is not None else None, of_artifact
                )
            origin = None if private is not None else thread
        else:
            private, origin = thread, None  # what a chat says is the chat's, whatever it names
        events.append((private, origin))
        if EVENT_RULE.get(envelope.event.type) == "item" and artifact_id is not None:
            changed_by.setdefault(artifact_id, origin)
        message_id = getattr(envelope.event, "message_id", None)
        if isinstance(message_id, str):
            said_in[message_id] = private
    return Marks(
        artifacts=artifacts,
        proposals=proposals,
        threads=threads,
        runs=runs,
        messages={i: _mark(i, owners.messages, said_in) for i in result.messages},
        artifact_origin={a.id: changed_by.get(a.id) for a in result.artifacts},
        proposal_origin={
            p.id: _origin(proposals[p.id], threads[p.thread_id] if p.thread_id else None)
            for p in result.proposals
        },
        events=tuple(events),
        revisions=tuple(
            (artifacts[r.artifact_id], changed_by.get(r.artifact_id)) for r in result.revisions
        ),
        said=tuple(events[said.event][0] for said in result.said),
    )


def _mark(
    entity_id: str, stored: Mapping[str, str | None], new: Mapping[str, str | None]
) -> str | None:
    """A stored entity keeps its mark; a new one has the one it is given."""
    return stored[entity_id] if entity_id in stored else new.get(entity_id)


def _first(*marks: str | None) -> str | None:
    return next((mark for mark in marks if mark is not None), None)


def _origin(private: str | None, thread: str | None) -> str | None:
    """Where a public row came from: the private chat that made it, if one did."""
    return thread if private is None else None
