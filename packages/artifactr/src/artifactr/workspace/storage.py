"""The storage protocol: where a workspace's state and log live.

artifactr ships two implementations: :class:`~artifactr.workspace.InMemoryStorage` for tests
and examples, and ``artifactr.sql.SqlStorage`` for production. Applications with other needs
implement :class:`Storage` themselves; the workspace behaviour suite in the test tree shows
what an implementation must do.
"""

import dataclasses
import uuid
from collections.abc import AsyncGenerator, Collection, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from artifactr.core import (
    Artifact,
    ArtifactId,
    CommitResult,
    Envelope,
    KnownEvent,
    Needs,
    Proposal,
    ProposalId,
    Revision,
    Run,
    RunId,
    RunStatus,
    Said,
    SaidKind,
    Search,
    State,
    TenantId,
    Thread,
    ThreadId,
    Versioned,
    WorkspaceId,
    scope_of,
)
from artifactr.core.actors import Actor


@dataclass(frozen=True)
class HistoryChunk:
    """Serialized model messages from one run segment, and the ``seq`` they were saved at."""

    seq: int
    """The log's head when the chunk was saved: everything up to it happened before."""

    messages: bytes


@dataclass(frozen=True)
class Scope:
    """A tenant's workspace: the unit of isolation, ordering and locking."""

    tenant_id: TenantId
    workspace_id: WorkspaceId


@dataclass(frozen=True)
class Heard:
    """One thing said, with the envelope that said it and as the log keeps that."""

    envelope: Envelope
    kind: SaidKind
    text: str
    """What was said, whole: the log's own summary of a tool's result is a cut of it."""


@dataclass(frozen=True)
class Match:
    """What a search found: a thing said, and how well it matches."""

    heard: Heard
    score: float
    """Higher is better. Only a storage's own scores compare with each other, and 0 is no score:
    what the text as typed finds has none."""


class Transaction(Protocol):
    """One atomic unit of work on a workspace.

    A transaction must be serialized with respect to every other transaction on the same
    scope from the moment it begins, so what it loads cannot change before it saves. The
    in-memory storage holds a per-workspace lock; SQL storage locks the workspace row.
    """

    async def load(self, needs: Needs) -> State:
        """Load the requested entities, and whether the requested message ids are used.

        Entity ids that do not exist map to ``None``.
        """
        ...

    async def save(
        self, result: CommitResult, *, actor: Actor, traceparent: str | None = None
    ) -> list[Envelope]:
        """Persist a result's entities, revisions and used message ids, and log its events.

        Args:
            result: What core decided.
            actor: Who the envelopes are attributed to.
            traceparent: The W3C trace context the envelopes record.

        Returns:
            The appended envelopes, with their ``seq`` numbers assigned.
        """
        ...

    async def append_history(self, thread_id: ThreadId, messages: bytes) -> None:
        """Append serialized model messages to a thread's history."""
        ...

    async def save_cursor(self, name: str, seq: int) -> None:
        """Save a named cursor with this transaction: it moves forward, if the transaction commits.

        It is :meth:`Storage.save_cursor`, made atomic with the transaction's writes.
        """
        ...

    async def holds_lease(self, key: str, holder: str) -> bool:
        """Whether ``holder`` has the lease ``key``, expired or not, until the transaction ends.

        A write fenced by a claim asks it first: :meth:`Storage.acquire_lease` for another
        holder must not take the lease between the answer and the commit. SQL storage locks the
        lease's row; in-memory storage's ``acquire_lease`` waits for the workspace's lock, which
        the transaction holds.
        """
        ...


class Storage(Protocol):
    """Persistence for workspaces. Every method is scoped to one tenant's workspace.

    The exception is :meth:`workspaces`, which lists a tenant's.

    A caller can be cancelled at any await, by a stopped run, a timeout or a closed connection,
    so every method is cancel-safe: a cancelled caller leaves no lock or connection behind;
    cancellation may be deferred until the current statement ends. So a cancelled call may still
    have taken effect: a transaction may have committed, or ``acquire_lease`` taken the lease. A
    wait for a pooled connection cannot be interrupted either, so a task that holds a
    transaction must not await a task it cancelled. The event loop's shutdown is not covered: it
    cancels the storage's own tasks too, so stop runs with ``Runner.aclose`` first.
    """

    def transaction(self, scope: Scope) -> AbstractAsyncContextManager[Transaction]:
        """Begin a transaction that commits when the block exits normally."""
        ...

    async def workspaces(
        self, tenant_id: TenantId, *, after: WorkspaceId | None = None, limit: int = 100
    ) -> list[WorkspaceId]:
        """Return a page of a tenant's workspaces, in the order of their ids.

        A workspace is listed once its log has an event. Reading one, or keeping its cursors
        or leases, does not list it. Ids are ordered as the storage orders strings, so one page
        follows on from the last.

        Args:
            tenant_id: The tenant whose workspaces to list.
            after: Only workspaces whose ids come after this one: the last of the previous page.
            limit: At most this many.
        """
        ...

    async def artifact(self, scope: Scope, artifact_id: ArtifactId) -> Versioned[Artifact] | None:
        """Return an artifact's current version, or None."""
        ...

    async def artifacts(
        self, scope: Scope, *, kind: str | None = None, include_archived: bool = False
    ) -> list[Versioned[Artifact]]:
        """Return current artifacts, optionally of one kind, oldest first."""
        ...

    async def revisions(self, scope: Scope, artifact_id: ArtifactId) -> list[Revision]:
        """Return an artifact's revisions, oldest first."""
        ...

    async def drop_revisions(
        self, scope: Scope, artifact_id: ArtifactId, versions: Collection[int]
    ) -> int:
        """Forget some of an artifact's earlier revisions, as retention thins them; how many.

        Its current version is never forgotten, whatever `versions` names: what is read of an
        artifact, its head, stays. The log's events, which say what each revision changed, stay
        too. A version it doesn't hold is passed over.
        """
        ...

    async def thread(self, scope: Scope, thread_id: ThreadId) -> Thread | None:
        """Return a thread, or None."""
        ...

    async def threads(self, scope: Scope) -> list[Thread]:
        """Return every thread, oldest first."""
        ...

    async def proposal(self, scope: Scope, proposal_id: ProposalId) -> Proposal | None:
        """Return a proposal, or None."""
        ...

    async def proposals(
        self,
        scope: Scope,
        *,
        status: Literal["pending", "accepted", "rejected"] | None = None,
    ) -> list[Proposal]:
        """Return proposals, optionally with one status, oldest first."""
        ...

    async def run(self, scope: Scope, run_id: RunId) -> Run | None:
        """Return a run, or None."""
        ...

    async def runs(
        self,
        scope: Scope,
        *,
        thread_id: ThreadId | None = None,
        status: RunStatus | None = None,
    ) -> list[Run]:
        """Return runs, optionally of one thread and with one status, oldest first."""
        ...

    async def head_seq(self, scope: Scope) -> int:
        """Return the log's latest ``seq``, or 0 if it is empty."""
        ...

    async def read(
        self,
        scope: Scope,
        *,
        after_seq: int = 0,
        before_seq: int | None = None,
        threads: Collection[ThreadId] | None = None,
        limit: int | None = None,
        last: int | None = None,
    ) -> list[Envelope]:
        """Return logged envelopes in the window ``after_seq < seq < before_seq``, in order.

        Args:
            scope: The workspace whose log to read.
            after_seq: Only envelopes after this ``seq``.
            before_seq: Only envelopes before this ``seq``; ``None`` reads to the head.
            threads: Only the envelopes a subscriber following these threads receives, by
                :func:`~artifactr.core.delivered_to`'s rule; ``None`` reads every thread.
            limit: At most this many: the first ones in the window that match.
            last: At most this many: the last ones in the window that match, still returned
                in order. This is the tail of the log.

        Callers give at most one of ``limit`` and ``last``, and no negative numbers;
        :meth:`~artifactr.workspace.Workspace.read` checks.
        """
        ...

    def subscribe(self, scope: Scope, *, after_seq: int = 0) -> AsyncGenerator[Envelope]:
        """Yield envelopes with ``seq`` greater than ``after_seq``.

        First the stored ones, then each new one as it is committed. The iterator runs until
        it is closed.
        """
        ...

    async def history(self, scope: Scope, thread_id: ThreadId) -> Sequence[HistoryChunk]:
        """Return a thread's history chunks, in the order they were appended."""
        ...

    async def search(
        self,
        scope: Scope,
        thread_id: ThreadId,
        search: Search,
        *,
        limit: int,
        after: tuple[float, int] | None = None,
    ) -> list[Match]:
        """Find what was said in a thread by words, best match first, the newer first among equals.

        Every word of ``search.words`` must be in what was said, and the last may be the
        beginning of one; where ``search.as_typed``, ``search.typed`` is looked for instead, as it
        was typed, anywhere in the text, and every match scores 0. Words are letters and digits in
        any case: what a query holds is words and never syntax. Nothing is hidden from the
        answer: the caller reads each match through its envelope, as the log is read.

        Args:
            scope: The workspace.
            thread_id: The thread. Only what was said in it is searched.
            search: What to find.
            limit: At most this many.
            after: The score and ``seq`` of the last match of the page before; only those that
                come after it in the order are returned.
        """
        ...

    async def said(
        self,
        scope: Scope,
        thread_id: ThreadId,
        *,
        after_seq: int = 0,
        before_seq: int | None = None,
        limit: int,
        last: bool = False,
    ) -> list[Heard]:
        """Return what was said in a thread in the window ``after_seq < seq < before_seq``.

        In order, the first ``limit``, or with ``last`` the last ``limit``: still in order.
        """
        ...

    async def acquire_lease(self, scope: Scope, key: str, holder: str, ttl: timedelta) -> bool:
        """Take or renew an exclusive lease. Return False if another holder has it."""
        ...

    async def renew_lease(self, scope: Scope, key: str, holder: str, ttl: timedelta) -> bool:
        """Renew a lease only if ``holder`` still has it, expired or not; never take one.

        Return False if the lease is another holder's, or no one's: a holder that took it after
        it expired may have released it since. It checks the holder and renews in one
        statement, and never takes a lease, so a claim renewed late is renewed only if no one
        else had it meanwhile. That needs holders unique to each claim attempt: a holder used
        again could pass for one that had the lease since.
        """
        ...

    async def release_lease(self, scope: Scope, key: str, holder: str) -> None:
        """Release a lease if ``holder`` has it."""
        ...

    async def lease(self, scope: Scope, key: str) -> tuple[str, datetime] | None:
        """Return who holds a lease and when it expires, or None if no one holds it now.

        A lease whose expiry has passed, by the storage's clock, is held by no one, as
        :meth:`acquire_lease` judges it (ADR-0071).
        """
        ...

    async def cursor(self, scope: Scope, name: str) -> int:
        """Return how far a named consumer of the log has got: the ``seq`` saved, or 0."""
        ...

    async def save_cursor(self, scope: Scope, name: str, seq: int) -> None:
        """Save how far a named consumer of the log has got, such as a feedback mirror.

        A cursor only moves forward: saving a ``seq`` below the saved one leaves it, so a
        consumer running in several processes cannot move it back.
        """
        ...


def seal(
    events: Sequence[KnownEvent],
    *,
    after_seq: int,
    scope: Scope,
    actor: Actor,
    ts: datetime,
    traceparent: str | None,
) -> list[Envelope]:
    """Put a result's events in envelopes, numbered on from ``after_seq``, to log them.

    Implementations of :meth:`Transaction.save` call it, so every storage stamps, scopes and
    numbers envelopes alike.
    """
    envelopes: list[Envelope] = []
    for seq, event in enumerate(events, start=after_seq + 1):
        thread_id, run_id = scope_of(event)
        envelopes.append(
            Envelope(
                seq=seq,
                id=str(uuid.uuid4()),
                ts=ts,
                workspace_id=scope.workspace_id,
                thread_id=thread_id,
                run_id=run_id,
                actor=actor,
                traceparent=traceparent,
                event=event,
            )
        )
    return envelopes


def dated(result: CommitResult, ts: datetime) -> CommitResult:
    """Stamp the revisions a result appends with when they were committed: their events' ``ts``.

    Implementations of :meth:`Transaction.save` call it with the ``ts`` they :func:`seal` with.
    """
    if not result.revisions:
        return result
    revisions = tuple(r.model_copy(update={"at": ts}) for r in result.revisions)
    return dataclasses.replace(result, revisions=revisions)


def said_rows(result: CommitResult, envelopes: Sequence[Envelope]) -> list[tuple[Envelope, Said]]:
    """What a result said, with the envelope of each: the rows a transaction keeps for search.

    Implementations of :meth:`Transaction.save` call it with the envelopes they :func:`seal`.
    """
    return [(envelopes[said.event], said) for said in result.said]
