"""SQL storage: workspaces in a database, through SQLAlchemy's asyncio extension.

It implements the full :class:`~artifactr.workspace.Storage` protocol with the same code on
PostgreSQL and SQLite. A transaction locks its workspace's row before it reads anything, so
transactions on one workspace run one at a time, across processes; ``seq`` is assigned under
that lock. Subscriptions poll the log, and wake at once for commits made through the same
:class:`SqlStorage`.

A row that is private to a person (ADR-0124) is read and written only by a transaction whose reader
may read it. Every statement says so itself, with a filter, and on PostgreSQL with row-level
security on, the policies say so as well: the storage tells each transaction whom it reads for, once
it knows (a handle narrowed to threads is asked what those threads are).

Every database call is awaited to its end, even when its caller is cancelled, and the
cancellation is raised after it. SQLAlchemy takes a statement cancelled part-way for a lost
connection, which on SQLite can keep the database's write lock, or the pool's one connection.
"""

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Sequence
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
    literal,
    or_,
    select,
    text,
    union_all,
    update,
)
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute, Session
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
    PrivateRow,
    ProposalRow,
    RevisionRow,
    RunRow,
    SaidRow,
    ScopedRow,
    ThreadRow,
    WorkspaceRow,
)
from artifactr.sql.tenancy import KEEPER, READER
from artifactr.workspace import Heard, HistoryChunk, Match, Scope, dated, said_rows, seal
from artifactr.workspace.marks import (
    NOTHING_PRIVATE,
    Marks,
    Owners,
    Privately,
    Touched,
    derive,
    refuse,
    refuse_history,
    touched,
)
from artifactr.workspace.reader import Reader, Seen, lookup_needed, resolve
from lattice_core.sql.sessions import awaited_to_the_end, lock_row, to_the_end
from lattice_core.sql.tenancy import TENANT_KEY, TenantSession

Clock = Callable[[], datetime]
"""Returns the current time; injectable so tests control expiry."""

_PAGE = 500
"""How many envelopes a subscription reads at a time."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


_KEEPER_SEES: Final = Seen(everyone=True)
"""What a transaction reads as, to ask what is stored whoever it is private to."""

_SETTINGS: Final = text(
    f"SELECT set_config('{READER}', :reader, true), set_config('{KEEPER}', :keeper, true)"
)
"""Tells PostgreSQL, for the transaction only, whose private rows it reads."""


def _readable[R: PrivateRow](model: type[R], seen: Seen) -> tuple[ColumnElement[bool], ...]:
    """What keeps a query to the rows ``seen`` reads: nothing for a keeper, which reads all."""
    if seen.everyone:
        return ()
    if seen.person is None:
        return (model.private_to.is_(None),)
    return (or_(model.private_to.is_(None), model.private_to == seen.person),)


class _Transaction:
    """Loads and saves one workspace's rows in the session that holds its row's lock.

    Each method is awaited to its end.
    """

    def __init__(
        self,
        session: AsyncSession,
        scope: Scope,
        workspace: WorkspaceRow,
        clock: Clock,
        seen: Seen,
        *,
        settings: Callable[[Seen], Awaitable[None]],
    ) -> None:
        self._session = session
        self._scope = scope
        self._workspace = workspace
        self._clock = clock
        self._seen = seen
        self._settings = settings
        self._history: list[tuple[ThreadId, bytes]] = []
        self._known: dict[tuple[str, str], str | None] = {}
        """Whom each entity this transaction has read or written is private to, by kind and id."""

    @awaited_to_the_end
    async def load(self, needs: Needs) -> State:
        # The session flushes earlier saves before it queries, so later loads see them.
        return State(
            artifacts=await self._load("artifact", ArtifactRow, needs.artifacts, _versioned),
            proposals=await self._load("proposal", ProposalRow, needs.proposals, _proposal),
            threads=await self._load("thread", ThreadRow, needs.threads, _thread),
            runs=await self._load("run", RunRow, needs.runs, _run),
            messages=await self._used(needs.messages),
        )

    async def _used(self, message_ids: frozenset[MessageId]) -> dict[MessageId, bool]:
        if not message_ids:
            return {}
        rows = await self._session.scalars(
            _scoped(MessageRow, self._scope).where(
                MessageRow.id.in_(message_ids), *_readable(MessageRow, self._seen)
            )
        )
        used = {row.id for row in rows}
        return {i: i in used for i in message_ids}

    async def _load[R: EntityRow, T](
        self, kind: str, model: type[R], ids: frozenset[str], convert: Callable[[R], T]
    ) -> dict[str, T | None]:
        """What the reader may read of these ids: the row, or nothing, as for one not there."""
        if not ids:
            return {}
        query = _scoped(model, self._scope).where(model.id.in_(ids), *_readable(model, self._seen))
        found: dict[str, T] = {}
        for row in await self._session.scalars(query):
            found[row.id] = convert(row)
            self._known[kind, row.id] = row.private_to
        return {i: found.get(i) for i in ids}

    async def _stored(self, made: Touched) -> Owners:
        """Whom each stored entity that a save touches is private to, readable or not.

        What is read or written here already is known. The rest is asked of the database as a
        keeper, in one statement: what a reader may not read still decides whether a row may be
        written, and what it names.
        """
        wanted = {
            "artifact": made.artifacts,
            "proposal": made.proposals,
            "thread": made.threads,
            "run": made.runs,
            "message": made.messages,
        }
        unknown = {k: {i for i in ids if (k, i) not in self._known} for k, ids in wanted.items()}
        if any(unknown.values()):
            await self._ask_as_keeper(unknown)
        owners = Owners()
        for kind, found in (
            ("artifact", owners.artifacts),
            ("proposal", owners.proposals),
            ("thread", owners.threads),
            ("run", owners.runs),
            ("message", owners.messages),
        ):
            for entity_id in wanted[kind]:
                if (kind, entity_id) in self._known:
                    found[entity_id] = self._known[kind, entity_id]
        return owners

    async def _ask_as_keeper(self, unknown: dict[str, set[str]]) -> None:
        """Read whom the entities it names are private to; those it doesn't find aren't stored."""
        models: dict[str, tuple[type[PrivateRow], InstrumentedAttribute[str]]] = {
            "artifact": (ArtifactRow, ArtifactRow.id),
            "proposal": (ProposalRow, ProposalRow.id),
            "thread": (ThreadRow, ThreadRow.id),
            "run": (RunRow, RunRow.id),
            "message": (MessageRow, MessageRow.id),
        }
        query = union_all(
            *(
                select(literal(kind), models[kind][1], models[kind][0].private_to).where(
                    models[kind][0].tenant_id == self._scope.tenant_id,
                    models[kind][0].workspace_id == self._scope.workspace_id,
                    models[kind][1].in_(sorted(ids)),
                )
                for kind, ids in unknown.items()
                if ids
            )
        )
        await self._settings(_KEEPER_SEES)
        rows = (await self._session.execute(query)).all()
        await self._settings(self._seen)
        for kind, entity_id, private_to in rows:
            self._known[kind, entity_id] = private_to

    @awaited_to_the_end
    async def save(
        self,
        result: CommitResult,
        *,
        actor: Actor,
        traceparent: str | None = None,
        privately: Privately = NOTHING_PRIVATE,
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
        owners = await self._stored(touched(result))
        refuse(result, owners, privately, self._seen)
        marks = derive(result, envelopes, owners, privately)
        self._workspace.head_seq = head + len(envelopes)
        for artifact in result.artifacts:
            private = marks.artifacts[artifact.id]
            artifact_row = await self._entity(ArtifactRow, artifact.id, owners.artifacts, private)
            artifact_row.kind = artifact.kind
            artifact_row.version = artifact.version
            artifact_row.archived = artifact.archived
            artifact_row.data = artifact.data.to_json()
            artifact_row.updated_by = artifact.updated_by.model_dump(mode="json")
            artifact_row.origin_private_to = marks.artifact_origin[artifact.id]
            self._known["artifact", artifact.id] = private
        for proposal in result.proposals:
            private = marks.proposals[proposal.id]
            proposal_row = await self._entity(ProposalRow, proposal.id, owners.proposals, private)
            proposal_row.status = proposal.status
            proposal_row.body = proposal.model_dump(mode="json")
            proposal_row.origin_private_to = marks.proposal_origin[proposal.id]
            self._known["proposal", proposal.id] = private
        for thread in result.threads:
            private = marks.threads[thread.id]
            thread_row = await self._entity(ThreadRow, thread.id, owners.threads, private)
            thread_row.body = thread.model_dump(mode="json")
            self._known["thread", thread.id] = private
        for run in result.runs:
            private = marks.runs[run.id]
            run_row = await self._entity(RunRow, run.id, owners.runs, private)
            run_row.thread_id = run.thread_id
            run_row.status = run.status
            run_row.body = run.model_dump(mode="json")
            self._known["run", run.id] = private
        for thread_id, private in marks.threads.items():
            self._known["thread", thread_id] = private
        self._session.add_all(
            MessageRow(**self._key, id=message_id, private_to=marks.messages[message_id])
            for message_id in result.messages
        )
        self._session.add_all(
            RevisionRow(
                **self._key,
                artifact_id=revision.artifact_id,
                version=revision.version,
                body=revision.model_dump(mode="json"),
                private_to=private,
                origin_private_to=origin,
            )
            for revision, (private, origin) in zip(result.revisions, marks.revisions, strict=True)
        )
        self._session.add_all(_said_rows(self._key, result, envelopes, marks))
        self._session.add_all(
            EventRow(
                **self._key,
                seq=envelope.seq,
                event_type=envelope.event.type,
                thread_id=envelope.thread_id,
                envelope=envelope.model_dump(mode="json"),
                private_to=private,
                origin_private_to=origin,
            )
            for envelope, (private, origin) in zip(envelopes, marks.events, strict=True)
        )
        return envelopes

    @awaited_to_the_end
    async def append_history(self, thread_id: ThreadId, messages: bytes) -> None:
        owners = await self._stored(
            Touched(frozenset(), frozenset(), frozenset({thread_id}), frozenset())
        )
        refuse_history(thread_id, owners, self._seen)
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

    async def finish(self) -> int:
        """Add the history appended in this transaction at the log's final head; return it.

        Each chunk is private to its thread, as the thread is now.
        """
        head = self._workspace.head_seq
        threads = {thread_id for thread_id, _ in self._history}
        owners = await self._stored(
            Touched(frozenset(), frozenset(), frozenset(threads), frozenset())
        )
        self._session.add_all(
            HistoryRow(
                **self._key,
                position=self._next_position(),
                thread_id=thread_id,
                seq=head,
                messages=messages,
                private_to=owners.threads.get(thread_id),
            )
            for thread_id, messages in self._history
        )
        return head

    @property
    def _key(self) -> dict[str, str]:
        return {"tenant_id": self._scope.tenant_id, "workspace_id": self._scope.workspace_id}

    async def _entity[R: EntityRow](
        self, model: type[R], entity_id: str, stored: dict[str, str | None], private: str | None
    ) -> R:
        """Return the entity's row, adding it in creation order, private as given, if it is new.

        An id that is stored is read through the session, which finds it as the identity map holds
        it, or as the reader reads it: ``refuse`` has seen to it that the reader may.
        """
        if entity_id in stored:
            row = await self._session.get(model, (*self._key.values(), entity_id))
            assert row is not None, "a stored entity that the reader may read is there"
            return row
        row = model(**self._key, id=entity_id, position=self._next_position(), private_to=private)
        self._session.add(row)
        return row

    def _next_position(self) -> int:
        self._workspace.last_position += 1
        return self._workspace.last_position


def _said_rows(
    key: dict[str, str], result: CommitResult, envelopes: list[Envelope], marks: Marks
) -> list[SaidRow]:
    """The rows of what a save said, each private as the envelope that said it is."""
    return [
        SaidRow(
            **key,
            thread_id=envelope.thread_id,
            seq=envelope.seq,
            kind=said.kind,
            text=said.text,
            private_to=private,
        )
        for (envelope, said), private in zip(said_rows(result, envelopes), marks.said, strict=True)
    ]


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


def _entities[R: EntityRow](model: type[R], scope: Scope, seen: Seen) -> Select[R]:
    return _scoped(model, scope).where(*_readable(model, seen)).order_by(model.position)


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
            policies, which the migrations create, then show it only that tenant's rows, and
            only the private rows of the person it reads for (:mod:`artifactr.sql.tenancy`).
            Every read is in one tenant, so it needs no other engine.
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
        self._rls = row_level_security and self._dialect == "postgresql"
        if self._dialect == "sqlite":
            # On every checkout, as a connection the engine already made has none of them.
            event.listen(engine.sync_engine.pool, "checkout", _sqlite_functions)
        self._poll_interval = poll_interval.total_seconds()
        self._heads: dict[Scope, int] = {}
        self._committed = asyncio.Condition()

    def _session(self, tenant_id: TenantId) -> AsyncSession:
        """A session in a tenant."""
        return self._sessions(info={TENANT_KEY: tenant_id})

    async def _set(self, session: AsyncSession, seen: Seen) -> None:
        """Tell PostgreSQL, for this transaction, whose private rows it reads.

        Where row-level security is off, or on SQLite, every statement's own filter holds alone.
        """
        if self._rls:
            keeper = "on" if seen.everyone else ""
            await session.execute(_SETTINGS, {"reader": seen.person or "", "keeper": keeper})

    async def _settle(self, session: AsyncSession, scope: Scope, reader: Reader) -> Seen:
        """Work out what the reader reads now, in the transaction that is about to use it.

        A reader that isn't narrowed to threads reads as it says. One that is reads a person's
        private rows if each of its threads is private to them, which is looked at here, as a
        keeper does, since a policy can't: one on the threads' table would ask itself.
        """
        privacy: dict[ThreadId, str | None] = {}
        if lookup_needed(reader):
            await self._set(session, _KEEPER_SEES)
            found = await session.execute(
                select(ThreadRow.id, ThreadRow.private_to).where(
                    ThreadRow.tenant_id == scope.tenant_id,
                    ThreadRow.workspace_id == scope.workspace_id,
                    ThreadRow.id.in_(sorted(reader.within)),
                )
            )
            privacy = dict(found.all())
        seen = resolve(reader, privacy)
        await self._set(session, seen)
        return seen

    @asynccontextmanager
    async def _reading(
        self, scope: Scope, reader: Reader
    ) -> AsyncGenerator[tuple[AsyncSession, Seen]]:
        """A session in the scope's tenant, and what the reader reads in it."""
        async with self._session(scope.tenant_id) as session:
            yield session, await self._settle(session, scope, reader)

    @asynccontextmanager
    async def transaction(self, scope: Scope, *, reader: Reader) -> AsyncGenerator[_Transaction]:
        """Begin a transaction; it holds the workspace row's lock until it ends.

        Closing the session rolls back whatever it did not commit, and returns its connection.
        """
        session = self._session(scope.tenant_id)
        try:
            workspace = await to_the_end(_lock_workspace(session, scope))
            seen = await to_the_end(self._settle(session, scope, reader))
            transaction = _Transaction(
                session,
                scope,
                workspace,
                self._clock,
                seen,
                settings=lambda wanted: self._set(session, wanted),
            )
            yield transaction
            head = await to_the_end(transaction.finish())
            await to_the_end(session.commit())
        except DBAPIError as error:
            # What the database refuses may name a row the reader can't read, and the statement's
            # parameters are that row's own: they are left out of what the error says.
            error.hide_parameters = True
            raise
        finally:
            await to_the_end(session.close())
        async with self._committed:
            self._heads[scope] = max(head, self._heads.get(scope, 0))
            self._committed.notify_all()

    @awaited_to_the_end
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

    async def artifact(
        self, scope: Scope, artifact_id: ArtifactId, *, reader: Reader
    ) -> Versioned[Artifact] | None:
        """Return an artifact's current version, or None."""
        return await self._one(ArtifactRow, scope, artifact_id, _versioned, reader)

    async def artifacts(
        self,
        scope: Scope,
        *,
        reader: Reader,
        kind: str | None = None,
        include_archived: bool = False,
    ) -> list[Versioned[Artifact]]:
        """Return current artifacts, optionally of one kind, oldest first."""

        def query(seen: Seen) -> Select[ArtifactRow]:
            found = _entities(ArtifactRow, scope, seen)
            if kind is not None:
                found = found.where(ArtifactRow.kind == kind)
            if not include_archived:
                found = found.where(ArtifactRow.archived.is_(False))
            return found

        return [_versioned(row) for row in await self._all(scope, reader, query)]

    async def revisions(
        self, scope: Scope, artifact_id: ArtifactId, *, reader: Reader
    ) -> list[Revision]:
        """Return an artifact's revisions, oldest first."""

        def query(seen: Seen) -> Select[RevisionRow]:
            return (
                _scoped(RevisionRow, scope)
                .where(RevisionRow.artifact_id == artifact_id, *_readable(RevisionRow, seen))
                .order_by(RevisionRow.version)
            )

        return [Revision.model_validate(row.body) for row in await self._all(scope, reader, query)]

    @awaited_to_the_end
    async def drop_revisions(
        self,
        scope: Scope,
        artifact_id: ArtifactId,
        versions: Collection[int],
        *,
        reader: Reader,
    ) -> int:
        """Forget some of an artifact's earlier revisions; never its current version.

        In one transaction, a statement for each 500 versions, so no
        statement holds more parameters than a database takes. Only a keeper forgets: the
        revisions of a private file are no one else's to thin, and on PostgreSQL its policy
        deletes for no one else.

        Raises:
            ValueError: If the reader is not everyone's.
        """
        if not reader.everyone:
            raise ValueError("only a keeper forgets revisions")
        chosen = sorted(set(versions))
        if not chosen:
            return 0
        dropped = 0
        async with self._session(scope.tenant_id) as session, session.begin():
            await self._settle(session, scope, reader)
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

    async def thread(self, scope: Scope, thread_id: ThreadId, *, reader: Reader) -> Thread | None:
        """Return a thread, or None."""
        return await self._one(ThreadRow, scope, thread_id, _thread, reader)

    async def threads(self, scope: Scope, *, reader: Reader) -> list[Thread]:
        """Return every thread, oldest first."""
        rows = await self._all(scope, reader, lambda seen: _entities(ThreadRow, scope, seen))
        return [_thread(row) for row in rows]

    async def proposal(
        self, scope: Scope, proposal_id: ProposalId, *, reader: Reader
    ) -> Proposal | None:
        """Return a proposal, or None."""
        return await self._one(ProposalRow, scope, proposal_id, _proposal, reader)

    async def proposals(
        self,
        scope: Scope,
        *,
        reader: Reader,
        status: Literal["pending", "accepted", "rejected"] | None = None,
    ) -> list[Proposal]:
        """Return proposals, optionally with one status, oldest first."""

        def query(seen: Seen) -> Select[ProposalRow]:
            found = _entities(ProposalRow, scope, seen)
            return found if status is None else found.where(ProposalRow.status == status)

        return [_proposal(row) for row in await self._all(scope, reader, query)]

    async def run(self, scope: Scope, run_id: RunId, *, reader: Reader) -> Run | None:
        """Return a run, or None."""
        return await self._one(RunRow, scope, run_id, _run, reader)

    @awaited_to_the_end
    async def runs(
        self,
        scope: Scope,
        *,
        reader: Reader,
        thread_id: ThreadId | None = None,
        status: RunStatus | None = None,
    ) -> list[Run]:
        """Return runs, optionally of one thread and with one status, oldest first."""
        async with self._reading(scope, reader) as (session, seen):
            if thread_id is not None and not await _chat_is_read(session, scope, thread_id, seen):
                return []  # as quick as for a thread that isn't there
            found = _entities(RunRow, scope, seen)
            if thread_id is not None:
                found = found.where(RunRow.thread_id == thread_id)
            if status is not None:
                found = found.where(RunRow.status == status)
            rows = (await session.scalars(found)).all()
        return [_run(row) for row in rows]

    @awaited_to_the_end
    async def head_seq(self, scope: Scope, *, reader: Reader) -> int:
        """Return the log's latest ``seq``, or 0 if it is empty."""
        del reader  # the log's numbers go on, whoever reads (RFC-0020)
        async with self._session(scope.tenant_id) as session:
            head = await session.scalar(
                select(WorkspaceRow.head_seq).where(
                    WorkspaceRow.tenant_id == scope.tenant_id,
                    WorkspaceRow.workspace_id == scope.workspace_id,
                )
            )
        return head or 0

    @awaited_to_the_end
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
        or the last ``last``. The filters and both ends of the window are in the query, and the
        last are read backwards from the end of the log, so what the reader may not read doesn't
        count towards either.
        """

        def window(entity: Any, *readable: ColumnElement[bool]) -> Select[Any]:
            found = select(entity).where(
                EventRow.tenant_id == scope.tenant_id,
                EventRow.workspace_id == scope.workspace_id,
                EventRow.seq > after_seq,
                *readable,
            )
            if before_seq is not None:
                found = found.where(EventRow.seq < before_seq)
            if threads is not None:
                found = found.where(_delivered_to(threads))
            if last is not None:
                return found.order_by(EventRow.seq.desc()).limit(last)
            return found.order_by(EventRow.seq).limit(limit)

        async def shared_and_own(session: AsyncSession, seen: Seen) -> list[EventRow]:
            # Two ranges of two indexes, the shared rows and the person's own, each for as many as
            # are wanted: the keys of both are found, and cut again, in ONE statement, so one
            # snapshot. Two would each see what is committed when it starts (PostgreSQL's READ
            # COMMITTED), and a stream that pages by ``seq`` could be given 102 (private to them)
            # without 101 (shared) which committed between the two, and never be given 101. One
            # read of "shared or theirs" is one statement, but walks the log for as long as most
            # of it is others'.
            halves = (
                window(EventRow.seq, EventRow.private_to.is_(None)).subquery(),
                window(EventRow.seq, EventRow.private_to == seen.person).subquery(),
            )
            keys = union_all(*(select(half.c.seq) for half in halves)).subquery()
            wanted = (
                await session.scalars(
                    select(keys.c.seq)
                    .order_by(keys.c.seq.desc() if last is not None else keys.c.seq)
                    .limit(last if last is not None else limit)
                )
            ).all()
            # The rows of those keys are read by their keys, a second statement of the session,
            # which can miss none: what the first found is committed. It asks again who may read
            # them, as it sees what is committed since. As one statement
            # (``seq IN (SELECT ...)``) the planner may run the keys again for each row of the
            # workspace's log, as a nested loop, which is the generic plan a prepared statement
            # gets from its fifth use: 25 ms for a page that takes 0.3.
            rows: list[EventRow] = []
            for at in range(0, len(wanted), _PAGE):
                one = _scoped(EventRow, scope).where(
                    EventRow.seq.in_(wanted[at : at + _PAGE]), *_readable(EventRow, seen)
                )
                rows.extend((await session.scalars(one)).all())
            return sorted(rows, key=lambda row: row.seq, reverse=last is not None)

        async with self._reading(scope, reader) as (session, seen):
            if seen.person is None or seen.everyone or (limit is None and last is None):
                found = window(EventRow, *_readable(EventRow, seen))
                rows = list((await session.scalars(found)).all())
            else:
                rows = await shared_and_own(session, seen)
        envelopes = [Envelope.model_validate(row.envelope) for row in rows]
        return envelopes if last is None else envelopes[::-1]

    async def subscribe(
        self, scope: Scope, *, reader: Reader, after_seq: int = 0
    ) -> AsyncGenerator[Envelope]:
        """Yield stored envelopes after ``after_seq``, then each new one as it commits.

        New envelopes arrive at once when they were committed through this storage, and
        within ``poll_interval`` otherwise.

        What it moves past is what it looked at: the log's head from before it read, and not
        only the last envelope it yielded. With the newest of the log private to others, it
        reads none of them, and must not look again until there is more.
        """
        cursor = after_seq
        while True:
            # The head first: everything up to it is committed before the page is read.
            head = await self.head_seq(scope, reader=reader)
            # Read a page and close the session before yielding, so a subscriber that stops
            # iterating holds no connection.
            page = await self.read(scope, reader=reader, after_seq=cursor, limit=_PAGE)
            for envelope in page:
                yield envelope
            if len(page) == _PAGE:
                cursor = page[-1].seq  # more may follow
                continue
            cursor = max(cursor, head, page[-1].seq if page else 0)
            if not page:
                await self._wait_for_commit(scope, cursor)

    async def _wait_for_commit(self, scope: Scope, cursor: int) -> None:
        async with self._committed:
            committed = self._committed.wait_for(lambda: self._heads.get(scope, 0) > cursor)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(committed, self._poll_interval)

    @awaited_to_the_end
    async def history(
        self, scope: Scope, thread_id: ThreadId, *, reader: Reader
    ) -> Sequence[HistoryChunk]:
        """Return a thread's history chunks, in the order they were appended."""
        async with self._reading(scope, reader) as (session, seen):
            if not await _chat_is_read(session, scope, thread_id, seen):
                return []
            query = (
                _scoped(HistoryRow, scope)
                .where(HistoryRow.thread_id == thread_id, *_readable(HistoryRow, seen))
                .order_by(HistoryRow.position)
            )
            rows = (await session.scalars(query)).all()
        return [HistoryChunk(seq=row.seq, messages=row.messages) for row in rows]

    @awaited_to_the_end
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

        PostgreSQL asks its ``words`` column, SQLite its FTS5 table, for the page's ``seq`` and
        score alone, among the rows the reader may read; what the text as typed finds is found in
        the text itself. The page's rows are then read, text and envelope, by ``_heard``, the one
        place the table is read.
        """
        async with self._reading(scope, reader) as (session, seen):
            if not await _chat_is_read(session, scope, thread_id, seen):
                return []
            if search.as_typed:
                return await self._typed(session, seen, scope, thread_id, search, limit, after)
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
            ranked = _RANKED[self._dialect](after is not None, seen)
            if seen.person is not None and not seen.everyone:
                values["reader"] = seen.person
            page = (await session.execute(ranked, values)).all()
            scores = {row.seq: row.score for row in page}
            found = {
                heard.envelope.seq: heard
                for heard in await _heard(
                    session, _said_query(scope, thread_id, seen).where(SaidRow.seq.in_(scores))
                )
            }
        return [Match(found[row.seq], row.score) for row in page]

    async def _typed(
        self,
        session: AsyncSession,
        seen: Seen,
        scope: Scope,
        thread_id: ThreadId,
        search: Search,
        limit: int,
        after: tuple[float, int] | None,
    ) -> list[Match]:
        """What has the text as typed, anywhere in it, newest first."""
        find, lower = ("strpos", "lower") if self._dialect == "postgresql" else ("instr", _LOWER)
        query = _said_query(scope, thread_id, seen).where(
            getattr(func, find)(getattr(func, lower)(SaidRow.text), search.typed.lower()) > 0
        )
        if after is not None:
            query = query.where(SaidRow.seq < after[1])
        rows = await _heard(session, query.order_by(SaidRow.seq.desc()).limit(limit))
        return [Match(heard, 0.0) for heard in rows]

    @awaited_to_the_end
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
        async with self._reading(scope, reader) as (session, seen):
            if not await _chat_is_read(session, scope, thread_id, seen):
                return []
            query = _said_query(scope, thread_id, seen).where(SaidRow.seq > after_seq)
            if before_seq is not None:
                query = query.where(SaidRow.seq < before_seq)
            ordered = query.order_by(SaidRow.seq.desc() if last else SaidRow.seq).limit(limit)
            found = await _heard(session, ordered)
        return found[::-1] if last else found

    @awaited_to_the_end
    async def acquire_lease(
        self, scope: Scope, key: str, holder: str, ttl: timedelta, *, reader: Reader
    ) -> bool:
        """Take or renew an exclusive lease. Return False if another holder has it."""
        del reader  # a lease is named by its key, which no one lists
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
    async def renew_lease(
        self, scope: Scope, key: str, holder: str, ttl: timedelta, *, reader: Reader
    ) -> bool:
        """Renew a lease only if ``holder`` still has it, expired or not; never take one."""
        del reader  # a lease is named by its key, which no one lists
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
    async def release_lease(self, scope: Scope, key: str, holder: str, *, reader: Reader) -> None:
        """Release a lease if ``holder`` has it."""
        del reader  # a lease is named by its key, which no one lists
        async with self._session(scope.tenant_id) as session, session.begin():
            await session.execute(
                delete(LeaseRow).where(*_lease(scope, key), LeaseRow.holder == holder)
            )

    @awaited_to_the_end
    async def lease(self, scope: Scope, key: str, *, reader: Reader) -> tuple[str, datetime] | None:
        """Return who holds a lease and when it expires, or None if no one holds it now."""
        del reader  # a lease is named by its key, which no one lists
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
    async def cursor(self, scope: Scope, name: str, *, reader: Reader) -> int:
        """Return how far a named consumer of the log has got: the ``seq`` saved, or 0."""
        del reader  # a cursor is named, which no one lists
        async with self._session(scope.tenant_id) as session:
            cursor = await session.get(CursorRow, (scope.tenant_id, scope.workspace_id, name))
        return 0 if cursor is None else cursor.seq

    @awaited_to_the_end
    async def save_cursor(self, scope: Scope, name: str, seq: int, *, reader: Reader) -> None:
        """Save how far a named consumer of the log has got; a cursor only moves forward.

        The cursor's row is locked while it is compared, so saves from several processes
        leave the furthest.
        """
        del reader  # a cursor is named, which no one lists
        key = (scope.tenant_id, scope.workspace_id, name)
        new = CursorRow(
            tenant_id=scope.tenant_id, workspace_id=scope.workspace_id, name=name, seq=seq
        )
        async with self._session(scope.tenant_id) as session, session.begin():
            cursor = await lock_row(session, CursorRow, key, new)
            cursor.seq = max(cursor.seq, seq)

    @awaited_to_the_end
    async def _one[R: EntityRow, T](
        self,
        model: type[R],
        scope: Scope,
        entity_id: str,
        convert: Callable[[R], T],
        reader: Reader,
    ) -> T | None:
        async with self._reading(scope, reader) as (session, seen):
            row = await session.scalar(
                _scoped(model, scope).where(model.id == entity_id, *_readable(model, seen))
            )
        return None if row is None else convert(row)

    @awaited_to_the_end
    async def _all[R: ScopedRow](
        self, scope: Scope, reader: Reader, build: Callable[[Seen], Select[R]]
    ) -> Sequence[R]:
        """What a query finds, which is built once it is known what the reader reads."""
        async with self._reading(scope, reader) as (session, seen):
            return (await session.scalars(build(seen))).all()


async def _chat_is_read(
    session: AsyncSession, scope: Scope, thread_id: ThreadId, seen: Seen
) -> bool:
    """Whether the reader may read the thread, asked first of its row alone.

    What a search takes to answer must not tell someone who knows a thread's id that it exists,
    or how long it is: where they may not read it, the answer is as quick as for one that isn't
    there. A keeper reads every thread, and is not asked.
    """
    if seen.everyone:
        return True
    found = await session.scalar(
        select(ThreadRow.id).where(
            ThreadRow.tenant_id == scope.tenant_id,
            ThreadRow.workspace_id == scope.workspace_id,
            ThreadRow.id == thread_id,
            *_readable(ThreadRow, seen),
        )
    )
    return found is not None


def _said_query(scope: Scope, thread_id: ThreadId, seen: Seen) -> Select[SaidRow, EventRow]:
    """What a thread said that the reader may read, each with its envelope: where a read starts."""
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
            *_readable(SaidRow, seen),
        )
    )


async def _heard(session: AsyncSession, query: Select[SaidRow, EventRow]) -> list[Heard]:
    rows = (await session.execute(query)).all()
    return [
        Heard(Envelope.model_validate(event.envelope), _kind(said.kind), said.text)
        for said, event in rows
    ]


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


def _visible(seen: Seen, column: str) -> str:
    """What keeps the text of a ranking to the rows ``seen`` reads, and binds ``:reader``."""
    if seen.everyone:
        return ""
    if seen.person is None:
        return f" AND {column} IS NULL"
    return f" AND ({column} IS NULL OR {column} = :reader)"


def _postgres(after: bool, seen: Seen) -> TextualSelect:
    """The page of a search on PostgreSQL: ``seq`` and score, best first, of what ``seen`` reads."""
    return text(
        "SELECT seq, score FROM ("
        " SELECT seq, ts_rank(words, to_tsquery('simple', :query), 2)::float8 AS score"
        " FROM artifactr_said"
        " WHERE tenant_id = :tenant AND workspace_id = :workspace AND thread_id = :thread"
        " AND words @@ to_tsquery('simple', :query)"
        + _visible(seen, "private_to")
        + ") AS ranked "
        + (_after("score") if after else "")
        + " ORDER BY score DESC, seq DESC LIMIT :limit"
    ).columns(seq=BigInteger, score=Float)


def _sqlite(after: bool, seen: Seen) -> TextualSelect:
    """The page of a search on SQLite: ``seq`` and score, best first, of what ``seen`` reads.

    The words' table has no column of who a row is private to, so each row is joined to the one
    that has it.
    """
    return text(
        "WITH hits AS MATERIALIZED ("
        " SELECT f.seq, artifactr_score(f.text, :words) AS score FROM artifactr_said_fts AS f"
        " JOIN artifactr_said AS s ON s.tenant_id = f.tenant_id"
        " AND s.workspace_id = f.workspace_id AND s.thread_id = f.thread_id AND s.seq = f.seq"
        " WHERE artifactr_said_fts MATCH :query AND f.tenant_id = :tenant"
        " AND f.workspace_id = :workspace AND f.thread_id = :thread"
        + _visible(seen, "s.private_to")
        + ") SELECT seq, score FROM hits "
        + (_after("score") if after else "")
        + " ORDER BY score DESC, seq DESC LIMIT :limit"
    ).columns(seq=BigInteger, score=Float)


_RANKED: Final[dict[str, Callable[[bool, Seen], TextualSelect]]] = {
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
