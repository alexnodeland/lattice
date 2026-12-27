"""In-memory storage, for tests, examples and single-process prototypes.

It implements the full :class:`~artifactr.workspace.storage.Storage` protocol, including
transactions that roll back, a live log subscription and leases, but keeps nothing across
restarts and cannot be shared between processes.
"""

import asyncio
from collections.abc import AsyncGenerator, Callable, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from artifactr.core import (
    Artifact,
    ArtifactId,
    CommitResult,
    Envelope,
    MessageId,
    Needs,
    Proposal,
    ProposalId,
    Revision,
    Run,
    RunId,
    RunStatus,
    Search,
    State,
    TenantId,
    Thread,
    ThreadId,
    Versioned,
    WorkspaceId,
    delivered_to,
    score_of,
    words_of,
)
from artifactr.core.actors import Actor
from artifactr.workspace.marks import (
    NOTHING_PRIVATE,
    Marks,
    Owners,
    Privately,
    derive,
    refuse,
    refuse_history,
    touched,
)
from artifactr.workspace.reader import Reader, Seen, lookup_needed, resolve
from artifactr.workspace.storage import Heard, HistoryChunk, Match, Scope, dated, seal

Clock = Callable[[], datetime]
"""Returns the current time; injectable so tests control expiry."""

type Mark = tuple[str | None, str | None]
"""What a row is private to, and whose private chat it came from."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class _Data:
    artifacts: dict[ArtifactId, Versioned[Artifact]] = field(
        default_factory=dict[ArtifactId, Versioned[Artifact]]
    )
    revisions: dict[ArtifactId, list[Revision]] = field(
        default_factory=dict[ArtifactId, list[Revision]]
    )
    revision_marks: dict[ArtifactId, list[Mark]] = field(
        default_factory=dict[ArtifactId, list[Mark]]
    )
    """What each of ``revisions`` is private to, and its origin, in the same order."""
    proposals: dict[ProposalId, Proposal] = field(default_factory=dict[ProposalId, Proposal])
    threads: dict[ThreadId, Thread] = field(default_factory=dict[ThreadId, Thread])
    runs: dict[RunId, Run] = field(default_factory=dict[RunId, Run])
    messages: set[MessageId] = field(default_factory=set[MessageId])
    log: list[Envelope] = field(default_factory=list[Envelope])
    log_marks: list[Mark] = field(default_factory=list[Mark])
    """What each envelope of ``log`` is private to, and its origin, in the same order."""
    history: dict[ThreadId, list[tuple[HistoryChunk, str | None]]] = field(
        default_factory=dict[ThreadId, list[tuple[HistoryChunk, str | None]]]
    )
    said: dict[ThreadId, list[tuple[Heard, str | None]]] = field(
        default_factory=dict[ThreadId, list[tuple[Heard, str | None]]]
    )
    owners: Owners = field(default_factory=Owners)
    """Whom each stored artifact, proposal, thread and run is private to."""
    origins: dict[str, str | None] = field(default_factory=dict[str, str | None])
    """Whose private chat changed an artifact, or made a proposal, by ``artifact:`` or
    ``proposal:`` and the id."""
    leases: dict[str, tuple[str, datetime]] = field(default_factory=dict[str, tuple[str, datetime]])
    cursors: dict[str, int] = field(default_factory=dict[str, int])
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    appended: asyncio.Condition = field(default_factory=asyncio.Condition)


def _seen_by(data: _Data, reader: Reader) -> Seen:
    """What a reader reads of this workspace right now: its threads looked at as it is asked."""
    privacy = (
        {t: data.owners.threads.get(t) for t in reader.within} if lookup_needed(reader) else {}
    )
    return resolve(reader, privacy)


@dataclass
class _Saved:
    """One save of a transaction: what it wrote, and how it marked it."""

    result: CommitResult
    marks: Marks
    envelopes: list[Envelope]


class _Transaction:
    def __init__(self, data: _Data, scope: Scope, clock: Clock, reader: Reader) -> None:
        self._data = data
        self._scope = scope
        self._clock = clock
        self._seen = _seen_by(data, reader)
        self._saved: list[_Saved] = []
        self._history: list[tuple[ThreadId, bytes]] = []
        self._cursors: dict[str, int] = {}

    def _pending(self) -> _Data:
        """What this transaction's saves have written so far, which later loads in it see."""
        pending = _Data()
        for saved in self._saved:
            _apply(pending, saved.result, saved.marks)
        return pending

    def _readable[K, V](
        self,
        pending: dict[K, V],
        committed: dict[K, V],
        owners: tuple[dict[K, str | None], dict[K, str | None]],
        key: K,
    ) -> V | None:
        """The entity as this transaction reads it, or None if it may not, as for one not there.

        What it wrote is read, else what is stored.
        """
        found = _latest(pending, committed, key)
        if found is None:
            return None
        mark = owners[0][key] if key in pending else owners[1].get(key)
        return found if self._seen.reads(mark) else None

    async def load(self, needs: Needs) -> State:
        pending = self._pending()
        data = self._data
        # Earlier saves in this transaction are visible to later loads in it.
        return State(
            artifacts={
                i: self._readable(
                    pending.artifacts,
                    data.artifacts,
                    (pending.owners.artifacts, data.owners.artifacts),
                    i,
                )
                for i in needs.artifacts
            },
            proposals={
                i: self._readable(
                    pending.proposals,
                    data.proposals,
                    (pending.owners.proposals, data.owners.proposals),
                    i,
                )
                for i in needs.proposals
            },
            threads={
                i: self._readable(
                    pending.threads,
                    data.threads,
                    (pending.owners.threads, data.owners.threads),
                    i,
                )
                for i in needs.threads
            },
            runs={
                i: self._readable(
                    pending.runs, data.runs, (pending.owners.runs, data.owners.runs), i
                )
                for i in needs.runs
            },
            messages={i: self._used(pending, i) for i in needs.messages},
        )

    def _used(self, pending: _Data, message_id: MessageId) -> bool:
        """Whether the id is used, as the reader reads it.

        A message id that is private to someone else isn't, to this reader.
        """
        if message_id in pending.messages:
            return self._seen.reads(pending.owners.messages[message_id])
        return message_id in self._data.messages and self._seen.reads(
            self._data.owners.messages[message_id]
        )

    def _stored(self, result: CommitResult) -> Owners:
        """Whom each stored entity that the result touches is private to, readable or not."""
        pending = self._pending()
        made = touched(result)
        owners = Owners()
        for ids, found, earlier, later in (
            (
                made.artifacts,
                owners.artifacts,
                pending.owners.artifacts,
                self._data.owners.artifacts,
            ),
            (
                made.proposals,
                owners.proposals,
                pending.owners.proposals,
                self._data.owners.proposals,
            ),
            (made.threads, owners.threads, pending.owners.threads, self._data.owners.threads),
            (made.runs, owners.runs, pending.owners.runs, self._data.owners.runs),
            (made.messages, owners.messages, pending.owners.messages, self._data.owners.messages),
        ):
            for entity_id in ids:
                if entity_id in earlier:
                    found[entity_id] = earlier[entity_id]
                elif entity_id in later:
                    found[entity_id] = later[entity_id]
        return owners

    async def save(
        self,
        result: CommitResult,
        *,
        actor: Actor,
        traceparent: str | None = None,
        privately: Privately = NOTHING_PRIVATE,
    ) -> list[Envelope]:
        ts = self._clock()
        result = dated(result, ts)
        envelopes = seal(
            result.events,
            after_seq=len(self._data.log) + sum(len(s.envelopes) for s in self._saved),
            scope=self._scope,
            actor=actor,
            ts=ts,
            traceparent=traceparent,
        )
        owners = self._stored(result)
        refuse(result, owners, privately, self._seen)
        marks = derive(result, envelopes, owners, privately)
        self._saved.append(_Saved(result, marks, envelopes))
        return envelopes

    async def append_history(self, thread_id: ThreadId, messages: bytes) -> None:
        owners = Owners()
        for stored in (self._data.owners.threads, self._pending().owners.threads):
            if thread_id in stored:
                owners.threads[thread_id] = stored[thread_id]
        refuse_history(thread_id, owners, self._seen)
        self._history.append((thread_id, messages))

    async def save_cursor(self, name: str, seq: int) -> None:
        self._cursors[name] = max(self._cursors.get(name, 0), seq)

    async def holds_lease(self, key: str, holder: str) -> bool:
        lease = self._data.leases.get(key)
        return lease is not None and lease[0] == holder

    def commit(self) -> None:
        data = self._data
        for saved in self._saved:
            _apply(data, saved.result, saved.marks)
            data.log.extend(saved.envelopes)
            data.log_marks.extend(saved.marks.events)
            for said, private in zip(saved.result.said, saved.marks.said, strict=True):
                envelope = saved.envelopes[said.event]
                assert envelope.thread_id is not None, "what is said is said in a thread"
                heard = Heard(envelope, said.kind, said.text)
                data.said.setdefault(envelope.thread_id, []).append((heard, private))
        head = len(data.log)
        for thread_id, messages in self._history:
            chunk = HistoryChunk(seq=head, messages=messages)
            private = data.owners.threads.get(thread_id)
            data.history.setdefault(thread_id, []).append((chunk, private))
        for name, seq in self._cursors.items():
            data.cursors[name] = max(data.cursors.get(name, 0), seq)


def _latest[K, V](pending: dict[K, V], committed: dict[K, V], key: K) -> V | None:
    return pending[key] if key in pending else committed.get(key)


def _apply(data: _Data, result: CommitResult, marks: Marks) -> None:
    for artifact in result.artifacts:
        data.artifacts[artifact.id] = artifact
        data.owners.artifacts[artifact.id] = marks.artifacts[artifact.id]
        data.origins[f"artifact:{artifact.id}"] = marks.artifact_origin[artifact.id]
    for revision, mark in zip(result.revisions, marks.revisions, strict=True):
        data.revisions.setdefault(revision.artifact_id, []).append(revision)
        data.revision_marks.setdefault(revision.artifact_id, []).append(mark)
    for proposal in result.proposals:
        data.proposals[proposal.id] = proposal
        data.owners.proposals[proposal.id] = marks.proposals[proposal.id]
        data.origins[f"proposal:{proposal.id}"] = marks.proposal_origin[proposal.id]
    for thread in result.threads:
        data.threads[thread.id] = thread
        data.owners.threads[thread.id] = marks.threads[thread.id]
    for run in result.runs:
        data.runs[run.id] = run
        data.owners.runs[run.id] = marks.runs[run.id]
    data.messages.update(result.messages)
    data.owners.messages.update(marks.messages)


class InMemoryStorage:
    """Storage that keeps every workspace in process memory.

    Use it from one event loop: its locks are asyncio's, so a caller waiting on one from another
    loop is never woken.

    Args:
        clock: Returns the current time. Defaults to the system clock in UTC.
    """

    def __init__(self, *, clock: Clock = _utc_now) -> None:
        self._workspaces: dict[Scope, _Data] = {}
        self._clock = clock

    def _data(self, scope: Scope) -> _Data:
        return self._workspaces.setdefault(scope, _Data())

    def _seen(self, scope: Scope, reader: Reader) -> tuple[_Data, Seen]:
        data = self._data(scope)
        return data, _seen_by(data, reader)

    @asynccontextmanager
    async def transaction(self, scope: Scope, *, reader: Reader) -> AsyncGenerator[_Transaction]:
        """Begin a transaction; it holds the workspace's lock until it ends."""
        data = self._data(scope)
        async with data.lock:
            transaction = _Transaction(data, scope, self._clock, reader)
            yield transaction
            transaction.commit()
            async with data.appended:
                data.appended.notify_all()

    async def workspaces(
        self,
        tenant_id: TenantId,
        *,
        reader: Reader,
        after: WorkspaceId | None = None,
        limit: int = 100,
    ) -> list[WorkspaceId]:
        """Return a page of a tenant's workspaces with an event in their logs, by id."""
        del reader  # a workspace is listed by its log's having an event: that someone is active
        found = sorted(
            scope.workspace_id
            for scope, data in self._workspaces.items()
            if scope.tenant_id == tenant_id
            and data.log
            and (after is None or scope.workspace_id > after)
        )
        return found[:limit]

    async def artifact(
        self, scope: Scope, artifact_id: ArtifactId, *, reader: Reader
    ) -> Versioned[Artifact] | None:
        """Return an artifact's current version, or None."""
        data, seen = self._seen(scope, reader)
        found = data.artifacts.get(artifact_id)
        return found if seen.reads(data.owners.artifacts.get(artifact_id)) else None

    async def artifacts(
        self,
        scope: Scope,
        *,
        reader: Reader,
        kind: str | None = None,
        include_archived: bool = False,
    ) -> list[Versioned[Artifact]]:
        """Return current artifacts, optionally of one kind, oldest first."""
        data, seen = self._seen(scope, reader)
        return [
            artifact
            for artifact in data.artifacts.values()
            if (kind is None or artifact.kind == kind)
            and (include_archived or not artifact.archived)
            and seen.reads(data.owners.artifacts[artifact.id])
        ]

    async def revisions(
        self, scope: Scope, artifact_id: ArtifactId, *, reader: Reader
    ) -> list[Revision]:
        """Return an artifact's revisions, oldest first."""
        data, seen = self._seen(scope, reader)
        marks = data.revision_marks.get(artifact_id, [])
        held = data.revisions.get(artifact_id, [])
        return [r for r, (private, _) in zip(held, marks, strict=True) if seen.reads(private)]

    async def drop_revisions(
        self,
        scope: Scope,
        artifact_id: ArtifactId,
        versions: Collection[int],
        *,
        reader: Reader,
    ) -> int:
        """Forget some of an artifact's earlier revisions; never its current version.

        Only a keeper forgets, as on the other storages: the revisions of a private file are no
        one else's to thin.

        Raises:
            ValueError: If the reader is not everyone's.
        """
        if not reader.everyone:
            raise ValueError("only a keeper forgets revisions")
        data = self._data(scope)
        held = data.revisions.get(artifact_id)
        if not held:
            return 0
        current = data.artifacts.get(artifact_id)
        head = current.version if current is not None else None
        marks = data.revision_marks[artifact_id]
        dropped = {v for v in versions if v != head}
        keep = [(r, m) for r, m in zip(held, marks, strict=True) if r.version not in dropped]
        data.revisions[artifact_id] = [r for r, _ in keep]
        data.revision_marks[artifact_id] = [m for _, m in keep]
        return len(held) - len(keep)

    async def thread(self, scope: Scope, thread_id: ThreadId, *, reader: Reader) -> Thread | None:
        """Return a thread, or None."""
        data, seen = self._seen(scope, reader)
        found = data.threads.get(thread_id)
        return found if seen.reads(data.owners.threads.get(thread_id)) else None

    async def threads(self, scope: Scope, *, reader: Reader) -> list[Thread]:
        """Return every thread, oldest first."""
        data, seen = self._seen(scope, reader)
        return [t for t in data.threads.values() if seen.reads(data.owners.threads[t.id])]

    async def proposal(
        self, scope: Scope, proposal_id: ProposalId, *, reader: Reader
    ) -> Proposal | None:
        """Return a proposal, or None."""
        data, seen = self._seen(scope, reader)
        found = data.proposals.get(proposal_id)
        return found if seen.reads(data.owners.proposals.get(proposal_id)) else None

    async def proposals(
        self,
        scope: Scope,
        *,
        reader: Reader,
        status: Literal["pending", "accepted", "rejected"] | None = None,
    ) -> list[Proposal]:
        """Return proposals, optionally with one status, oldest first."""
        data, seen = self._seen(scope, reader)
        return [
            p
            for p in data.proposals.values()
            if (status is None or p.status == status) and seen.reads(data.owners.proposals[p.id])
        ]

    async def run(self, scope: Scope, run_id: RunId, *, reader: Reader) -> Run | None:
        """Return a run, or None."""
        data, seen = self._seen(scope, reader)
        found = data.runs.get(run_id)
        return found if seen.reads(data.owners.runs.get(run_id)) else None

    async def runs(
        self,
        scope: Scope,
        *,
        reader: Reader,
        thread_id: ThreadId | None = None,
        status: RunStatus | None = None,
    ) -> list[Run]:
        """Return runs, optionally of one thread and with one status, oldest first."""
        data, seen = self._seen(scope, reader)
        return [
            run
            for run in data.runs.values()
            if (thread_id is None or run.thread_id == thread_id)
            and (status is None or run.status == status)
            and seen.reads(data.owners.runs[run.id])
        ]

    async def head_seq(self, scope: Scope, *, reader: Reader) -> int:
        """Return the log's latest ``seq``, or 0 if it is empty."""
        del reader  # the log's numbers go on, whoever reads (RFC-0020)
        return len(self._data(scope).log)

    async def read(
        self,
        scope: Scope,
        *,
        reader: Reader,
        after_seq: int = 0,
        before_seq: int | None = None,
        threads: Collection[ThreadId] | None = None,
        limit: int | None = None,
        last: int | None = None,
    ) -> list[Envelope]:
        """Return logged envelopes in the window ``after_seq < seq < before_seq``, in order.

        Of those delivered to ``threads``, if given, and the reader may read: the first ``limit``
        or the last ``last``.
        """
        data, seen = self._seen(scope, reader)
        end = len(data.log) if before_seq is None else max(before_seq - 1, 0)
        found = [
            envelope
            for envelope, (private, _) in zip(
                data.log[after_seq:end], data.log_marks[after_seq:end], strict=True
            )
            if seen.reads(private) and delivered_to(envelope, threads)
        ]
        if last is not None:
            return found[max(len(found) - last, 0) :]
        return found if limit is None else found[:limit]

    async def subscribe(
        self, scope: Scope, *, reader: Reader, after_seq: int = 0
    ) -> AsyncGenerator[Envelope]:
        """Yield stored envelopes after ``after_seq``, then each new one as it commits.

        What it moves past is what it looked at, not the last it yielded: with the newest of the
        log private to others it has nothing to yield, and must not look again until there is more.
        """
        data = self._data(scope)
        cursor = after_seq
        while True:
            batch, cursor = await self._next_batch(data, reader, cursor)
            for envelope in batch:
                yield envelope

    @staticmethod
    async def _next_batch(data: _Data, reader: Reader, cursor: int) -> tuple[list[Envelope], int]:
        """The envelopes after the cursor that the reader may read, and where it looked to."""
        async with data.appended:
            await data.appended.wait_for(lambda: len(data.log) > cursor)
            seen = _seen_by(data, reader)
            head = len(data.log)
            batch = [
                envelope
                for envelope, (private, _) in zip(
                    data.log[cursor:head], data.log_marks[cursor:head], strict=True
                )
                if seen.reads(private)
            ]
            return batch, head

    async def history(
        self, scope: Scope, thread_id: ThreadId, *, reader: Reader
    ) -> Sequence[HistoryChunk]:
        """Return a thread's history chunks, in the order they were appended."""
        _, seen = self._seen(scope, reader)
        held = self._data(scope).history.get(thread_id, [])
        return [chunk for chunk, private in held if seen.reads(private)]

    async def acquire_lease(
        self, scope: Scope, key: str, holder: str, ttl: timedelta, *, reader: Reader
    ) -> bool:
        """Take or renew an exclusive lease. Return False if another holder has it.

        It waits for the workspace's transaction, as SQL storage's waits for a lease's row
        that a transaction locked (:meth:`~artifactr.workspace.Transaction.holds_lease`).
        """
        del reader  # a lease is named by its key, which no one lists
        data = self._data(scope)
        async with data.lock:
            now = self._clock()
            current = data.leases.get(key)
            if current is not None and current[0] != holder and current[1] > now:
                return False
            data.leases[key] = (holder, now + ttl)
            return True

    async def renew_lease(
        self, scope: Scope, key: str, holder: str, ttl: timedelta, *, reader: Reader
    ) -> bool:
        """Renew a lease only if ``holder`` still has it, expired or not; never take one."""
        del reader  # a lease is named by its key, which no one lists
        data = self._data(scope)
        async with data.lock:
            current = data.leases.get(key)
            if current is None or current[0] != holder:
                return False
            data.leases[key] = (holder, self._clock() + ttl)
            return True

    async def release_lease(self, scope: Scope, key: str, holder: str, *, reader: Reader) -> None:
        """Release a lease if ``holder`` has it."""
        del reader  # a lease is named by its key, which no one lists
        leases = self._data(scope).leases
        if key in leases and leases[key][0] == holder:
            del leases[key]

    async def lease(self, scope: Scope, key: str, *, reader: Reader) -> tuple[str, datetime] | None:
        """Return who holds a lease and when it expires, or None if no one holds it now."""
        del reader  # a lease is named by its key, which no one lists
        current = self._data(scope).leases.get(key)
        return current if current is not None and current[1] > self._clock() else None

    async def cursor(self, scope: Scope, name: str, *, reader: Reader) -> int:
        """Return how far a named consumer of the log has got: the ``seq`` saved, or 0."""
        del reader  # a cursor is named, which no one lists
        return self._data(scope).cursors.get(name, 0)

    async def save_cursor(self, scope: Scope, name: str, seq: int, *, reader: Reader) -> None:
        """Save how far a named consumer of the log has got; a cursor only moves forward."""
        del reader  # a cursor is named, which no one lists
        cursors = self._data(scope).cursors
        cursors[name] = max(cursors.get(name, 0), seq)

    async def search(
        self,
        scope: Scope,
        thread_id: ThreadId,
        search: Search,
        *,
        reader: Reader,
        limit: int,
        after: tuple[float, int] | None = None,
    ) -> list[Match]:
        """Find what was said in a thread by words, best match first, the newer first among equals.

        A text scores by the share of its words that match, so a short one that is all about the
        word beats a long one that has it once.
        """
        data, seen = self._seen(scope, reader)
        found = [
            Match(heard, _score(heard.text, search))
            for heard, private in data.said.get(thread_id, [])
            if seen.reads(private) and _matches(heard.text, search)
        ]
        found.sort(key=lambda match: (-match.score, -match.heard.envelope.seq))
        if after is not None:
            at = after
            found = [m for m in found if (-m.score, -m.heard.envelope.seq) > (-at[0], -at[1])]
        return found[:limit]

    async def said(
        self,
        scope: Scope,
        thread_id: ThreadId,
        *,
        reader: Reader,
        after_seq: int = 0,
        before_seq: int | None = None,
        limit: int,
        last: bool = False,
    ) -> list[Heard]:
        """Return what was said in a thread in the window ``after_seq < seq < before_seq``."""
        data, seen = self._seen(scope, reader)
        window = [
            heard
            for heard, private in data.said.get(thread_id, [])
            if after_seq < heard.envelope.seq
            and (before_seq is None or heard.envelope.seq < before_seq)
            and seen.reads(private)
        ]
        return window[max(len(window) - limit, 0) :] if last else window[:limit]


def _matches(text: str, search: Search) -> bool:
    """Whether a text has every word of the search, the last as a beginning; or the typed text."""
    if search.as_typed:
        return search.typed.lower() in text.lower()
    if not search.words:
        return False
    found = words_of(text)
    *whole, beginning = search.words
    return all(word in found for word in whole) and any(w.startswith(beginning) for w in found)


def _score(text: str, search: Search) -> float:
    """How much of a text its matches are: 0 for what the text as typed finds."""
    return 0.0 if search.as_typed else score_of(text, search.words)
