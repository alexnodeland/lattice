"""SQL storage: workspaces in a database, through SQLAlchemy's asyncio extension.

It implements the full :class:`~artifactr.workspace.Storage` protocol with the same code on
PostgreSQL and SQLite. A transaction locks its workspace's row before it reads anything, so
transactions on one workspace run one at a time, across processes; ``seq`` is assigned under
that lock. Subscriptions poll the log, and wake at once for commits made through the same
:class:`SqlStorage`.

Every database call is awaited to its end, even when its caller is cancelled, and the
cancellation is raised after it. SQLAlchemy takes a statement cancelled part-way for a lost
connection, which on SQLite can keep the database's write lock, or the pool's one connection.
"""

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Callable, Collection, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal, cast

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Float,
    Select,
    delete,
    event,
    func,
    insert,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import TextualSelect

from artifactr.core import (
    WORKSPACE_SCOPED,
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
    SaidKind,
    Search,
    State,
    TenantId,
    Thread,
    ThreadId,
    Versioned,
    WorkspaceId,
    load_versioned,
    score_of,
)
from artifactr.core.actors import Actor
from artifactr.sql.tables import (
    ArtifactRow,
    CursorRow,
    EntityRow,
    EventRow,
    HistoryRow,
    LeaseRow,
    MessageRow,
    ProposalRow,
    RevisionRow,
    RunRow,
    SaidRow,
    ScopedRow,
    ThreadRow,
    WorkspaceRow,
)
from artifactr.workspace import Heard, HistoryChunk, Match, Scope, dated, said_rows, seal
from lattice_core.sql.sessions import awaited_to_the_end, lock_row, to_the_end
from lattice_core.sql.tenancy import TENANT_KEY, TenantSession

Clock = Callable[[], datetime]
"""Returns the current time; injectable so tests control expiry."""

_PAGE = 500
"""How many envelopes a subscription reads at a time."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


class _Transaction:
    """Loads and saves one workspace's rows in the session that holds its row's lock.

    Each method is awaited to its end.
    """

    def __init__(
        self, session: AsyncSession, scope: Scope, workspace: WorkspaceRow, clock: Clock
    ) -> None:
        self._session = session
        self._scope = scope
        self._workspace = workspace
        self._clock = clock
        self._history: list[tuple[ThreadId, bytes]] = []

    @awaited_to_the_end
    async def load(self, needs: Needs) -> State:
        # The session flushes earlier saves before it queries, so later loads see them.
        return State(
            artifacts=await self._load(ArtifactRow, needs.artifacts, _versioned),
            proposals=await self._load(ProposalRow, needs.proposals, _proposal),
            threads=await self._load(ThreadRow, needs.threads, _thread),
            runs=await self._load(RunRow, needs.runs, _run),
            messages=await self._used(needs.messages),
        )

    async def _used(self, message_ids: frozenset[MessageId]) -> dict[MessageId, bool]:
        if not message_ids:
            return {}
        rows = await self._session.scalars(
            _scoped(MessageRow, self._scope).where(MessageRow.id.in_(message_ids))
        )
        used = {row.id for row in rows}
        return {i: i in used for i in message_ids}

    async def _load[R: EntityRow, T](
        self, model: type[R], ids: frozenset[str], convert: Callable[[R], T]
    ) -> dict[str, T | None]:
        if not ids:
            return {}
        rows = await self._session.scalars(_scoped(model, self._scope).where(model.id.in_(ids)))
        found = {row.id: convert(row) for row in rows}
        return {i: found.get(i) for i in ids}

    @awaited_to_the_end
    async def save(
        self, result: CommitResult, *, actor: Actor, traceparent: str | None = None
    ) -> list[Envelope]:
        head = self._workspace.head_seq
        ts = self._clock()
        result = dated(result, ts)
        envelopes = seal(
            result.events,
            after_seq=head,
            scope=self._scope,
            actor=actor,
            ts=ts,
            traceparent=traceparent,
        )
        self._workspace.head_seq = head + len(envelopes)
        for artifact in result.artifacts:
            artifact_row = await self._entity(ArtifactRow, artifact.id)
            artifact_row.kind = artifact.kind
            artifact_row.version = artifact.version
            artifact_row.archived = artifact.archived
            artifact_row.data = artifact.data.to_json()
            artifact_row.updated_by = artifact.updated_by.model_dump(mode="json")
        for proposal in result.proposals:
            proposal_row = await self._entity(ProposalRow, proposal.id)
            proposal_row.status = proposal.status
            proposal_row.body = proposal.model_dump(mode="json")
        for thread in result.threads:
            thread_row = await self._entity(ThreadRow, thread.id)
            thread_row.body = thread.model_dump(mode="json")
        for run in result.runs:
            run_row = await self._entity(RunRow, run.id)
            run_row.thread_id = run.thread_id
            run_row.status = run.status
            run_row.body = run.model_dump(mode="json")
        self._session.add_all(
            MessageRow(**self._key, id=message_id) for message_id in result.messages
        )
        self._session.add_all(
            RevisionRow(
                **self._key,
                artifact_id=revision.artifact_id,
                version=revision.version,
                body=revision.model_dump(mode="json"),
            )
            for revision in result.revisions
        )
        self._session.add_all(
            SaidRow(
                **self._key,
                thread_id=envelope.thread_id,
                seq=envelope.seq,
                kind=said.kind,
                text=said.text,
            )
            for envelope, said in said_rows(result, envelopes)
        )
        self._session.add_all(
            EventRow(
                **self._key,
                seq=envelope.seq,
                event_type=envelope.event.type,
                thread_id=envelope.thread_id,
                envelope=envelope.model_dump(mode="json"),
            )
            for envelope in envelopes
        )
        return envelopes

    @awaited_to_the_end
    async def append_history(self, thread_id: ThreadId, messages: bytes) -> None:
        self._history.append((thread_id, messages))

    @awaited_to_the_end
    async def save_cursor(self, name: str, seq: int) -> None:
        new = CursorRow(**self._key, name=name, seq=seq)
        key = (self._scope.tenant_id, self._scope.workspace_id, name)
        cursor = await lock_row(self._session, CursorRow, key, new)
        cursor.seq = max(cursor.seq, seq)

    @awaited_to_the_end
    async def holds_lease(self, key: str, holder: str) -> bool:
        # Locked, so acquire_lease's update waits for this transaction to end.
        row = (self._scope.tenant_id, self._scope.workspace_id, key)
        lease = await self._session.get(LeaseRow, row, with_for_update=True)
        return lease is not None and lease.holder == holder

    def finish(self) -> int:
        """Add the history appended in this transaction at the log's final head; return it."""
        head = self._workspace.head_seq
        self._session.add_all(
            HistoryRow(
                **self._key,
                position=self._next_position(),
                thread_id=thread_id,
                seq=head,
                messages=messages,
            )
            for thread_id, messages in self._history
        )
        return head

    @property
    def _key(self) -> dict[str, str]:
        return {"tenant_id": self._scope.tenant_id, "workspace_id": self._scope.workspace_id}

    async def _entity[R: EntityRow](self, model: type[R], entity_id: str) -> R:
        """Return the entity's row, adding it in creation order if it is new."""
        key = (self._scope.tenant_id, self._scope.workspace_id, entity_id)
        row = await self._session.get(model, key)
        if row is None:
            row = model(**self._key, id=entity_id, position=self._next_position())
            self._session.add(row)
        return row

    def _next_position(self) -> int:
        self._workspace.last_position += 1
        return self._workspace.last_position


async def _lock_workspace(session: AsyncSession, scope: Scope) -> WorkspaceRow:
    """Lock the workspace's row, creating it first if the workspace is new."""
    new = WorkspaceRow(
        tenant_id=scope.tenant_id, workspace_id=scope.workspace_id, head_seq=0, last_position=0
    )
    return await lock_row(session, WorkspaceRow, (scope.tenant_id, scope.workspace_id), new)


def _scoped[R: ScopedRow](model: type[R], scope: Scope) -> Select[R]:
    return select(model).where(
        model.tenant_id == scope.tenant_id, model.workspace_id == scope.workspace_id
    )


def _entities[R: EntityRow](model: type[R], scope: Scope) -> Select[R]:
    return _scoped(model, scope).order_by(model.position)


def _versioned(row: ArtifactRow) -> Versioned[Artifact]:
    return load_versioned(
        id=row.id,
        kind=row.kind,
        version=row.version,
        data=row.data,
        updated_by=row.updated_by,
        archived=row.archived,
    )


def _proposal(row: ProposalRow) -> Proposal:
    return Proposal.model_validate(row.body)


def _thread(row: ThreadRow) -> Thread:
    return Thread.model_validate(row.body)


def _run(row: RunRow) -> Run:
    return Run.model_validate(row.body)


DROPPED_AT_ONCE: Final = 500
"""The most revisions one statement forgets: a database takes a bounded number of parameters."""


class SqlStorage:
    """Storage in a SQL database, through SQLAlchemy's asyncio extension.

    Create the tables with :func:`~artifactr.sql.migrate` first. The same code runs on
    PostgreSQL (with its default ``READ COMMITTED`` isolation) and on SQLite, whose engines
    must come from :func:`~artifactr.sql.create_sqlite_engine`.

    Args:
        engine: The database to use. The storage does not dispose of it.
        clock: Returns the current time, for envelope timestamps and lease expiry. Defaults
            to the system clock in UTC.
        poll_interval: How often a subscription checks the log for envelopes committed by
            other processes. Commits made through this storage wake its subscriptions at once.
        row_level_security: Whether each transaction names its tenant to PostgreSQL, whose
            policies, which the migrations create, then show it only that tenant's rows
            (:mod:`artifactr.sql.tenancy`). Every read is in one tenant, so it needs no other
            engine.
    """

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        clock: Clock = _utc_now,
        poll_interval: timedelta = timedelta(seconds=0.5),
        row_level_security: bool = False,
    ) -> None:
        self._sessions = async_sessionmaker(
            engine,
            expire_on_commit=False,
            sync_session_class=TenantSession if row_level_security else Session,
        )
        self._clock = clock
        self._dialect = engine.dialect.name
        if self._dialect == "sqlite":
            # On every checkout, as a connection the engine already made has none of them.
            event.listen(engine.sync_engine.pool, "checkout", _sqlite_functions)
        self._poll_interval = poll_interval.total_seconds()
        self._heads: dict[Scope, int] = {}
        self._committed = asyncio.Condition()

    def _session(self, tenant_id: TenantId) -> AsyncSession:
        """A session in a tenant."""
        return self._sessions(info={TENANT_KEY: tenant_id})

    @asynccontextmanager
    async def transaction(self, scope: Scope) -> AsyncGenerator[_Transaction]:
        """Begin a transaction; it holds the workspace row's lock until it ends.

        Closing the session rolls back whatever it did not commit, and returns its connection.
        """
        session = self._session(scope.tenant_id)
        try:
            workspace = await to_the_end(_lock_workspace(session, scope))
            transaction = _Transaction(session, scope, workspace, self._clock)
            yield transaction
            head = transaction.finish()
            await to_the_end(session.commit())
        finally:
            await to_the_end(session.close())
        async with self._committed:
            self._heads[scope] = max(head, self._heads.get(scope, 0))
            self._committed.notify_all()

    @awaited_to_the_end
    async def workspaces(
        self, tenant_id: TenantId, *, after: WorkspaceId | None = None, limit: int = 100
    ) -> list[WorkspaceId]:
        """Return a page of a tenant's workspaces with an event in their logs, by id."""
        query = (
            select(WorkspaceRow.workspace_id)
            .where(WorkspaceRow.tenant_id == tenant_id, WorkspaceRow.head_seq > 0)
            .order_by(WorkspaceRow.workspace_id)
            .limit(limit)
        )
        if after is not None:
            query = query.where(WorkspaceRow.workspace_id > after)
        async with self._session(tenant_id) as session:
            return list(await session.scalars(query))

    async def artifact(self, scope: Scope, artifact_id: ArtifactId) -> Versioned[Artifact] | None:
        """Return an artifact's current version, or None."""
        return await self._one(ArtifactRow, scope, artifact_id, _versioned)

    async def artifacts(
        self, scope: Scope, *, kind: str | None = None, include_archived: bool = False
    ) -> list[Versioned[Artifact]]:
        """Return current artifacts, optionally of one kind, oldest first."""
        query = _entities(ArtifactRow, scope)
        if kind is not None:
            query = query.where(ArtifactRow.kind == kind)
        if not include_archived:
            query = query.where(ArtifactRow.archived.is_(False))
        return [_versioned(row) for row in await self._all(scope, query)]

    async def revisions(self, scope: Scope, artifact_id: ArtifactId) -> list[Revision]:
        """Return an artifact's revisions, oldest first."""
        query = (
            _scoped(RevisionRow, scope)
            .where(RevisionRow.artifact_id == artifact_id)
            .order_by(RevisionRow.version)
        )
        return [Revision.model_validate(row.body) for row in await self._all(scope, query)]

    @awaited_to_the_end
    async def drop_revisions(
        self, scope: Scope, artifact_id: ArtifactId, versions: Collection[int]
    ) -> int:
        """Forget some of an artifact's earlier revisions; never its current version.

        In one transaction, a statement for each 500 versions, so no
        statement holds more parameters than a database takes.
        """
        chosen = sorted(set(versions))
        if not chosen:
            return 0
        dropped = 0
        async with self._session(scope.tenant_id) as session, session.begin():
            head = (
                select(ArtifactRow.version)
                .where(
                    ArtifactRow.tenant_id == scope.tenant_id,
                    ArtifactRow.workspace_id == scope.workspace_id,
                    ArtifactRow.id == artifact_id,
                )
                .scalar_subquery()
            )
            connection = await session.connection()
            for at in range(0, len(chosen), DROPPED_AT_ONCE):
                done = await connection.execute(
                    delete(RevisionRow).where(
                        RevisionRow.tenant_id == scope.tenant_id,
                        RevisionRow.workspace_id == scope.workspace_id,
                        RevisionRow.artifact_id == artifact_id,
                        RevisionRow.version.in_(chosen[at : at + DROPPED_AT_ONCE]),
                        RevisionRow.version != func.coalesce(head, 0),
                    )
                )
                dropped += done.rowcount
        return dropped

    async def thread(self, scope: Scope, thread_id: ThreadId) -> Thread | None:
        """Return a thread, or None."""
        return await self._one(ThreadRow, scope, thread_id, _thread)

    async def threads(self, scope: Scope) -> list[Thread]:
        """Return every thread, oldest first."""
        return [_thread(row) for row in await self._all(scope, _entities(ThreadRow, scope))]

    async def proposal(self, scope: Scope, proposal_id: ProposalId) -> Proposal | None:
        """Return a proposal, or None."""
        return await self._one(ProposalRow, scope, proposal_id, _proposal)

    async def proposals(
        self,
        scope: Scope,
        *,
        status: Literal["pending", "accepted", "rejected"] | None = None,
    ) -> list[Proposal]:
        """Return proposals, optionally with one status, oldest first."""
        query = _entities(ProposalRow, scope)
        if status is not None:
            query = query.where(ProposalRow.status == status)
        return [_proposal(row) for row in await self._all(scope, query)]

    async def run(self, scope: Scope, run_id: RunId) -> Run | None:
        """Return a run, or None."""
        return await self._one(RunRow, scope, run_id, _run)

    async def runs(
        self,
        scope: Scope,
        *,
        thread_id: ThreadId | None = None,
        status: RunStatus | None = None,
    ) -> list[Run]:
        """Return runs, optionally of one thread and with one status, oldest first."""
        query = _entities(RunRow, scope)
        if thread_id is not None:
            query = query.where(RunRow.thread_id == thread_id)
        if status is not None:
            query = query.where(RunRow.status == status)
        return [_run(row) for row in await self._all(scope, query)]

    @awaited_to_the_end
    async def head_seq(self, scope: Scope) -> int:
        """Return the log's latest ``seq``, or 0 if it is empty."""
        async with self._session(scope.tenant_id) as session:
            head = await session.scalar(
                select(WorkspaceRow.head_seq).where(
                    WorkspaceRow.tenant_id == scope.tenant_id,
                    WorkspaceRow.workspace_id == scope.workspace_id,
                )
            )
        return head or 0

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

        Of those delivered to ``threads``, if given: the first ``limit`` or the last ``last``.
        The filter and both ends of the window are in the query, and the last are read
        backwards from the end of the log.
        """
        query = _scoped(EventRow, scope).where(EventRow.seq > after_seq)
        if before_seq is not None:
            query = query.where(EventRow.seq < before_seq)
        if threads is not None:
            query = query.where(_delivered_to(threads))
        if last is not None:
            query = query.order_by(EventRow.seq.desc()).limit(last)
        else:
            query = query.order_by(EventRow.seq).limit(limit)
        envelopes = [Envelope.model_validate(row.envelope) for row in await self._all(scope, query)]
        return envelopes if last is None else envelopes[::-1]

    async def subscribe(self, scope: Scope, *, after_seq: int = 0) -> AsyncGenerator[Envelope]:
        """Yield stored envelopes after ``after_seq``, then each new one as it commits.

        New envelopes arrive at once when they were committed through this storage, and
        within ``poll_interval`` otherwise.
        """
        cursor = after_seq
        while True:
            # Read a page and close the session before yielding, so a subscriber that stops
            # iterating holds no connection.
            page = await self.read(scope, after_seq=cursor, limit=_PAGE)
            for envelope in page:
                yield envelope
            if page:
                cursor = page[-1].seq
            else:
                await self._wait_for_commit(scope, cursor)

    async def _wait_for_commit(self, scope: Scope, cursor: int) -> None:
        async with self._committed:
            committed = self._committed.wait_for(lambda: self._heads.get(scope, 0) > cursor)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(committed, self._poll_interval)

    async def history(self, scope: Scope, thread_id: ThreadId) -> Sequence[HistoryChunk]:
        """Return a thread's history chunks, in the order they were appended."""
        query = (
            _scoped(HistoryRow, scope)
            .where(HistoryRow.thread_id == thread_id)
            .order_by(HistoryRow.position)
        )
        return [
            HistoryChunk(seq=row.seq, messages=row.messages)
            for row in await self._all(scope, query)
        ]

    @awaited_to_the_end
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

        PostgreSQL asks its ``words`` column, SQLite its FTS5 table, for the page's ``seq`` and
        score alone; what the text as typed finds is found in the text itself. The page's rows
        are then read, text and envelope, by ``_heard``, the one place the table is read.
        """
        if search.as_typed:
            return await self._typed(scope, thread_id, search, limit, after)
        if not search.words:
            return []
        values: dict[str, object] = {
            "tenant": scope.tenant_id,
            "workspace": scope.workspace_id,
            "thread": thread_id,
            "query": _query(search.words, self._dialect),
            "words": " ".join(search.words),
            "limit": limit,
        }
        if after is not None:
            values |= {"after_score": after[0], "after_seq": after[1]}
        ranked = _RANKED[self._dialect]
        async with self._session(scope.tenant_id) as session:
            page = (await session.execute(ranked(after is not None), values)).all()
        scores = {row.seq: row.score for row in page}
        found = {
            heard.envelope.seq: heard
            for heard in await self._heard(
                scope, self._said_query(scope, thread_id).where(SaidRow.seq.in_(scores))
            )
        }
        return [Match(found[row.seq], row.score) for row in page]

    async def _typed(
        self,
        scope: Scope,
        thread_id: ThreadId,
        search: Search,
        limit: int,
        after: tuple[float, int] | None,
    ) -> list[Match]:
        """What has the text as typed, anywhere in it, newest first."""
        find, lower = ("strpos", "lower") if self._dialect == "postgresql" else ("instr", _LOWER)
        query = self._said_query(scope, thread_id).where(
            getattr(func, find)(getattr(func, lower)(SaidRow.text), search.typed.lower()) > 0
        )
        if after is not None:
            query = query.where(SaidRow.seq < after[1])
        rows = await self._heard(scope, query.order_by(SaidRow.seq.desc()).limit(limit))
        return [Match(heard, 0.0) for heard in rows]

    @awaited_to_the_end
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
        """Return what was said in a thread in the window ``after_seq < seq < before_seq``."""
        query = self._said_query(scope, thread_id).where(SaidRow.seq > after_seq)
        if before_seq is not None:
            query = query.where(SaidRow.seq < before_seq)
        ordered = query.order_by(SaidRow.seq.desc() if last else SaidRow.seq).limit(limit)
        found = await self._heard(scope, ordered)
        return found[::-1] if last else found

    @staticmethod
    def _said_query(scope: Scope, thread_id: ThreadId) -> Select[SaidRow, EventRow]:
        """What a thread said, each with its envelope: the one place a read starts from."""
        return (
            select(SaidRow, EventRow)
            .join(
                EventRow,
                (EventRow.tenant_id == SaidRow.tenant_id)
                & (EventRow.workspace_id == SaidRow.workspace_id)
                & (EventRow.seq == SaidRow.seq),
            )
            .where(
                SaidRow.tenant_id == scope.tenant_id,
                SaidRow.workspace_id == scope.workspace_id,
                SaidRow.thread_id == thread_id,
            )
        )

    async def _heard(self, scope: Scope, query: Select[SaidRow, EventRow]) -> list[Heard]:
        async with self._session(scope.tenant_id) as session:
            rows = (await session.execute(query)).all()
        return [
            Heard(Envelope.model_validate(event.envelope), _kind(said.kind), said.text)
            for said, event in rows
        ]

    @awaited_to_the_end
    async def acquire_lease(self, scope: Scope, key: str, holder: str, ttl: timedelta) -> bool:
        """Take or renew an exclusive lease. Return False if another holder has it."""
        # Normalized to UTC, because SQLite compares timestamps as text.
        now = self._clock().astimezone(UTC)
        lease = _lease(scope, key)
        try:
            async with self._session(scope.tenant_id) as session, session.begin():
                connection = await session.connection()
                taken = await connection.execute(
                    update(LeaseRow)
                    .where(*lease, or_(LeaseRow.holder == holder, LeaseRow.expires_at <= now))
                    .values(holder=holder, expires_at=now + ttl)
                )
                if taken.rowcount == 0:
                    await connection.execute(
                        insert(LeaseRow).values(
                            tenant_id=scope.tenant_id,
                            workspace_id=scope.workspace_id,
                            key=key,
                            holder=holder,
                            expires_at=now + ttl,
                        )
                    )
        except IntegrityError:
            # Another holder has an unexpired lease, or took it first.
            return False
        return True

    @awaited_to_the_end
    async def renew_lease(self, scope: Scope, key: str, holder: str, ttl: timedelta) -> bool:
        """Renew a lease only if ``holder`` still has it, expired or not; never take one."""
        # Normalized to UTC, because SQLite compares timestamps as text.
        now = self._clock().astimezone(UTC)
        async with self._session(scope.tenant_id) as session, session.begin():
            connection = await session.connection()
            renewed = await connection.execute(
                update(LeaseRow)
                .where(*_lease(scope, key), LeaseRow.holder == holder)
                .values(expires_at=now + ttl)
            )
        return renewed.rowcount > 0

    @awaited_to_the_end
    async def release_lease(self, scope: Scope, key: str, holder: str) -> None:
        """Release a lease if ``holder`` has it."""
        async with self._session(scope.tenant_id) as session, session.begin():
            await session.execute(
                delete(LeaseRow).where(*_lease(scope, key), LeaseRow.holder == holder)
            )

    @awaited_to_the_end
    async def lease(self, scope: Scope, key: str) -> tuple[str, datetime] | None:
        """Return who holds a lease and when it expires, or None if no one holds it now."""
        # Normalized to UTC, because SQLite compares timestamps as text.
        now = self._clock().astimezone(UTC)
        async with self._session(scope.tenant_id) as session:
            found = (
                await session.execute(
                    select(LeaseRow.holder, LeaseRow.expires_at).where(
                        *_lease(scope, key), LeaseRow.expires_at > now
                    )
                )
            ).one_or_none()
        # SQLite returns the expiry without its zone, which is UTC.
        return None if found is None else (found.holder, found.expires_at.replace(tzinfo=UTC))

    @awaited_to_the_end
    async def cursor(self, scope: Scope, name: str) -> int:
        """Return how far a named consumer of the log has got: the ``seq`` saved, or 0."""
        async with self._session(scope.tenant_id) as session:
            cursor = await session.get(CursorRow, (scope.tenant_id, scope.workspace_id, name))
        return 0 if cursor is None else cursor.seq

    @awaited_to_the_end
    async def save_cursor(self, scope: Scope, name: str, seq: int) -> None:
        """Save how far a named consumer of the log has got; a cursor only moves forward.

        The cursor's row is locked while it is compared, so saves from several processes
        leave the furthest.
        """
        key = (scope.tenant_id, scope.workspace_id, name)
        new = CursorRow(
            tenant_id=scope.tenant_id, workspace_id=scope.workspace_id, name=name, seq=seq
        )
        async with self._session(scope.tenant_id) as session, session.begin():
            cursor = await lock_row(session, CursorRow, key, new)
            cursor.seq = max(cursor.seq, seq)

    @awaited_to_the_end
    async def _one[R: EntityRow, T](
        self, model: type[R], scope: Scope, entity_id: str, convert: Callable[[R], T]
    ) -> T | None:
        async with self._session(scope.tenant_id) as session:
            row = await session.get(model, (scope.tenant_id, scope.workspace_id, entity_id))
        return None if row is None else convert(row)

    @awaited_to_the_end
    async def _all[R: ScopedRow](self, scope: Scope, query: Select[R]) -> Sequence[R]:
        async with self._session(scope.tenant_id) as session:
            return (await session.scalars(query)).all()


def _query(words: Sequence[str], dialect: str) -> str:
    """A query's words as the database reads them: all of them, the last as a beginning.

    Each word is letters and digits alone, so nothing in it is syntax; it is quoted all the same.
    """
    if dialect == "postgresql":
        return " & ".join(f"'{word}'" for word in words) + ":*"
    return " ".join(f'"{word}"' for word in words) + "*"


_LOWER: Final = "artifactr_lower"
"""SQLite's own ``lower`` folds ASCII only: this is Python's, as memory's and the as-typed look
of every storage are."""


def _sqlite_functions(dbapi_connection: Any, _record: object, _proxy: object) -> None:
    """Give a SQLite connection the two functions a search asks.

    They are a row's score, from the row alone (``bm25`` depends on every row in the database),
    and a full lower case.
    """

    def score(text: str, words: str) -> float:
        return score_of(text, words.split())

    dbapi_connection.create_function("artifactr_score", 2, score, deterministic=True)
    dbapi_connection.create_function(_LOWER, 1, str.lower, deterministic=True)


def _after(column: str) -> str:
    return f"WHERE {column} < :after_score OR ({column} = :after_score AND seq < :after_seq)"


def _postgres(after: bool) -> TextualSelect:
    """The page of a search on PostgreSQL: ``seq`` and score, best first."""
    return text(
        "SELECT seq, score FROM ("
        " SELECT seq, ts_rank(words, to_tsquery('simple', :query), 2)::float8 AS score"
        " FROM artifactr_said"
        " WHERE tenant_id = :tenant AND workspace_id = :workspace AND thread_id = :thread"
        " AND words @@ to_tsquery('simple', :query)) AS ranked "
        + (_after("score") if after else "")
        + " ORDER BY score DESC, seq DESC LIMIT :limit"
    ).columns(seq=BigInteger, score=Float)


def _sqlite(after: bool) -> TextualSelect:
    """The page of a search on SQLite: ``seq`` and score, best first."""
    return text(
        "WITH hits AS MATERIALIZED ("
        " SELECT seq, artifactr_score(text, :words) AS score FROM artifactr_said_fts"
        " WHERE artifactr_said_fts MATCH :query AND tenant_id = :tenant"
        " AND workspace_id = :workspace AND thread_id = :thread) "
        "SELECT seq, score FROM hits "
        + (_after("score") if after else "")
        + " ORDER BY score DESC, seq DESC LIMIT :limit"
    ).columns(seq=BigInteger, score=Float)


_RANKED: Final[dict[str, Callable[[bool], TextualSelect]]] = {
    "postgresql": _postgres,
    "sqlite": _sqlite,
}


def _kind(kind: str) -> SaidKind:
    return cast("SaidKind", kind)


def _delivered_to(threads: Collection[ThreadId]) -> ColumnElement[bool]:
    """Whether a subscriber following ``threads`` receives an event, as ``delivered_to`` says."""
    return or_(
        EventRow.thread_id.is_(None),
        EventRow.event_type.in_(sorted(WORKSPACE_SCOPED)),
        EventRow.thread_id.in_(sorted(threads)),
    )


def _lease(scope: Scope, key: str) -> tuple[ColumnElement[bool], ...]:
    return (
        LeaseRow.tenant_id == scope.tenant_id,
        LeaseRow.workspace_id == scope.workspace_id,
        LeaseRow.key == key,
    )
