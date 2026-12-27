"""The packaged migrations build exactly the schema the models describe."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import (
    JSON,
    Connection,
    column,
    func,
    insert,
    inspect,
    select,
    table,
    text,
    update,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from artifactr.core import (
    Actor,
    AgentActor,
    AppEvent,
    ArtifactCreated,
    CreateThread,
    Envelope,
    Event,
    ExternalAgentActor,
    MessagePosted,
    Needs,
    SystemActor,
    Thread,
    ThreadCreated,
    UnknownEvent,
    UserActor,
)
from artifactr.sql import SqlStorage, create_schema, migrate
from artifactr.sql.schema import _alembic_config
from artifactr.sql.tables import PRIVATE_TABLES, VERSION_TABLE, EventRow, MessageRow, metadata
from artifactr.workspace import Reader, Scope, Workspaces
from tests.databases import empty_database, row_level_security


def _apart(name: str | None, type_: str) -> bool:
    """Whether the models leave a table or column of the database to the database: what finds words.

    SQLite's FTS5 table and the tables it keeps its index in, and PostgreSQL's generated ``words``
    column, are made with the table of what was said and are no part of its model.
    """
    return not (
        (type_ == "table" and name is not None and name.startswith("artifactr_said_fts"))
        or (type_ == "column" and name == "words")
    )


def _differences(connection: Connection) -> list[Any]:
    context = MigrationContext.configure(
        connection,
        opts={
            "version_table": VERSION_TABLE,
            "include_object": lambda _, name, type_, *rest: _apart(name, type_),
        },
    )
    return compare_metadata(context, metadata)


def _tables(connection: Connection) -> set[str]:
    return {
        name
        for name in inspect(connection).get_table_names()
        if not name.startswith("artifactr_said_fts")
    }


async def test_migrations_build_the_models_schema(engine: AsyncEngine) -> None:
    await migrate(engine)
    async with engine.connect() as connection:
        assert await connection.run_sync(_differences) == []
        assert await connection.run_sync(_tables) == {*metadata.tables, VERSION_TABLE}


async def test_migrating_an_up_to_date_database_changes_nothing(engine: AsyncEngine) -> None:
    await migrate(engine)
    await migrate(engine)
    async with engine.connect() as connection:
        assert await connection.run_sync(_differences) == []


async def test_migrations_downgrade_to_an_empty_database(engine: AsyncEngine) -> None:
    await migrate(engine)
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "base"))
        assert await connection.run_sync(_tables) == {VERSION_TABLE}


async def test_create_schema_builds_the_same_schema(engine: AsyncEngine) -> None:
    await create_schema(engine)
    async with engine.connect() as connection:
        assert await connection.run_sync(_tables) == set(metadata.tables)
        assert await connection.run_sync(_differences) == []


def _stored(seq: int, event: Event, thread_id: str | None = None) -> dict[str, Any]:
    """An events row as artifactr 0001 wrote it: the envelope's JSON, with no other columns."""
    envelope = Envelope(
        seq=seq,
        id=f"e{seq}",
        ts=datetime(2026, 9, 28, tzinfo=UTC),
        workspace_id="ws_1",
        thread_id=thread_id,
        actor=UserActor(id="alice"),
        event=event,
    )
    return {
        "tenant_id": "tenant_a",
        "workspace_id": "ws_1",
        "seq": seq,
        "envelope": envelope.model_dump(mode="json"),
    }


async def test_upgrading_fills_the_new_columns_from_the_stored_envelopes(
    engine: AsyncEngine,
) -> None:
    events = table(
        "artifactr_events",
        column("tenant_id"),
        column("workspace_id"),
        column("seq"),
        column("envelope", JSON()),
    )
    stored = [
        _stored(1, ThreadCreated(thread_id="t1", title="one"), "t1"),
        _stored(2, ArtifactCreated(artifact_id="n1", kind="note", version=1, data={}), "t2"),
        _stored(3, AppEvent(name="exported")),
        _stored(4, UnknownEvent.model_validate({"type": "thread_pinned"}), "t2"),
    ]
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.upgrade(_alembic_config(c), "0001"))
        await connection.execute(insert(events), stored)
    await migrate(engine)
    async with engine.connect() as connection:
        query = select(EventRow.seq, EventRow.event_type, EventRow.thread_id).order_by(EventRow.seq)
        assert (await connection.execute(query)).all() == [
            (1, "thread_created", "t1"),
            (2, "artifact_created", "t2"),
            (3, "app_event", None),
            (4, "thread_pinned", "t2"),
        ]
    followers_of_t1 = await SqlStorage(engine).read(
        Scope("tenant_a", "ws_1"), threads={"t1"}, reader=Reader()
    )
    assert [envelope.seq for envelope in followers_of_t1] == [1, 2, 3]
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0001"))
        assert await connection.scalar(select(func.count()).select_from(events)) == 4, (
            "the rows outlive the columns"
        )


async def test_upgrading_keeps_the_ids_of_the_messages_already_posted(
    engine: AsyncEngine,
) -> None:
    events = table(
        "artifactr_events",
        column("tenant_id"),
        column("workspace_id"),
        column("seq"),
        column("event_type"),
        column("thread_id"),
        column("envelope", JSON()),
    )

    def posted(seq: int, message_id: str, thread_id: str, workspace_id: str) -> dict[str, Any]:
        event = MessagePosted(thread_id=thread_id, message_id=message_id, content="hi")
        row = _stored(seq, event, thread_id)
        return {
            **row,
            "workspace_id": workspace_id,
            "event_type": event.type,
            "thread_id": thread_id,
        }

    thread = ThreadCreated(thread_id="t2", title="two")
    stored = [
        posted(1, "m1", "t1", "ws_1"),
        {**_stored(2, thread, "t2"), "event_type": thread.type, "thread_id": "t2"},
        posted(3, "m2", "t2", "ws_1"),
        posted(4, "m1", "t2", "ws_1"),  # the same id again, which nothing refused before
        posted(1, "m1", "t9", "ws_2"),
    ]
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.upgrade(_alembic_config(c), "0002"))
        await connection.execute(insert(events), stored)
    await migrate(engine)
    async with engine.connect() as connection:
        query = select(MessageRow.workspace_id, MessageRow.id).order_by(
            MessageRow.workspace_id, MessageRow.id
        )
        assert (await connection.execute(query)).all() == [
            ("ws_1", "m1"),
            ("ws_1", "m2"),
            ("ws_2", "m1"),
        ], "each id once in its workspace"
    async with SqlStorage(engine).transaction(
        Scope("tenant_a", "ws_1"), reader=Reader()
    ) as transaction:
        loaded = await transaction.load(Needs(messages=frozenset({"m1", "m3"})))
    assert loaded.messages == {"m1": True, "m3": False}
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0002"))
        assert "artifactr_messages" not in await connection.run_sync(_tables)
        assert await connection.scalar(select(func.count()).select_from(events)) == 5


async def test_upgrading_records_where_each_workspace_stood(engine: AsyncEngine) -> None:
    upgraded = "artifactr.runner/upgraded"
    storage = SqlStorage(engine)
    await migrate(engine)
    existing = await Workspaces(storage).open("tenant_a", "ws_1", actor=UserActor(id="alice"))
    for title in ("one", "two"):
        await existing.create_thread(title)
    async with engine.begin() as connection:  # back to before the workspace was upgraded
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0004"))
    await migrate(engine)
    assert await storage.cursor(Scope("tenant_a", "ws_1"), upgraded, reader=Reader()) == 2
    later = await Workspaces(storage).open("tenant_a", "ws_2", actor=UserActor(id="alice"))
    await later.create_thread("three")
    assert await storage.cursor(Scope("tenant_a", "ws_2"), upgraded, reader=Reader()) == 0, (
        "it is new"
    )
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0004"))
    assert await storage.cursor(Scope("tenant_a", "ws_1"), upgraded, reader=Reader()) == 0


ROW_SECURITY = text(
    "SELECT relrowsecurity FROM pg_class"
    " WHERE relnamespace = current_schema()::regnamespace AND relkind = 'r'"
)
POLICIES = text(
    "SELECT policyname, cmd, qual, with_check FROM pg_policies"
    " WHERE schemaname = current_schema() ORDER BY policyname"
)


@pytest.fixture
async def postgres(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    async with empty_database("postgres", tmp_path) as database:
        yield database.engine()


async def _row_security(engine: AsyncEngine) -> list[bool]:
    async with engine.connect() as connection:
        return list(await connection.scalars(ROW_SECURITY))


async def _policies(engine: AsyncEngine) -> list[tuple[Any, ...]]:
    async with engine.connect() as connection:
        return [tuple(row) for row in await connection.execute(POLICIES)]


@pytest.mark.postgres
async def test_migrations_keep_tenants_apart_on_postgresql(postgres: AsyncEngine) -> None:
    await migrate(postgres)
    # A tenant's policy on every table, a private one on each that can hold a private row, and the
    # revisions' keeper's alone to delete.
    assert len(await _policies(postgres)) == len(metadata.tables) + len(PRIVATE_TABLES) + 1
    async with postgres.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0005"))
    assert await _policies(postgres) == []
    assert not any(await _row_security(postgres)), "every table's row-level security is off"


@pytest.mark.postgres
async def test_create_schema_keeps_tenants_apart_as_the_migrations_do(
    postgres: AsyncEngine, tmp_path: Path
) -> None:
    await migrate(postgres)
    async with empty_database("postgres", tmp_path) as other:
        engine = other.engine()
        await create_schema(engine)
        assert await _policies(engine) == await _policies(postgres)


# ─── 0007: who started each thread ───

THREADS = table(
    "artifactr_threads",
    column("tenant_id"),
    column("workspace_id"),
    column("id"),
    column("position"),
    column("body", JSON()),
)
EVENTS = table(
    "artifactr_events",
    column("tenant_id"),
    column("workspace_id"),
    column("seq"),
    column("event_type"),
    column("thread_id"),
    column("envelope", JSON()),
)
ALICE = {"kind": "user", "id": "alice", "name": "Alice"}
ZOE = {"kind": "user", "id": "zoe", "name": None}


def _to(version: str) -> Callable[[Connection], None]:
    return lambda connection: command.upgrade(_alembic_config(connection), version)


def _old_thread(tenant: str, thread_id: str, position: int = 1) -> dict[str, Any]:
    """A thread's row as a version before 0007 wrote it, with fields it must keep."""
    body = {
        "id": thread_id,
        "title": f"{tenant}'s",
        "mode": "suggest",
        "focus": ["plan"],
        "compaction": None,
    }
    return {
        "tenant_id": tenant,
        "workspace_id": "ws_1",
        "id": thread_id,
        "position": position,
        "body": body,
    }


def _created(tenant: str, seq: int, thread_id: str, actor: dict[str, Any]) -> dict[str, Any]:
    envelope = {
        "seq": seq,
        "id": f"e{seq}",
        "ts": "2026-10-20T09:00:00Z",
        "workspace_id": "ws_1",
        "thread_id": thread_id,
        "actor": actor,
        "event": {"type": "thread_created", "thread_id": thread_id, "title": ""},
    }
    return {
        "tenant_id": tenant,
        "workspace_id": "ws_1",
        "seq": seq,
        "event_type": "thread_created",
        "thread_id": thread_id,
        "envelope": envelope,
    }


async def _before_0007(engine: AsyncEngine) -> None:
    """Two tenants' chats with the same id, and one whose creation isn't in the log."""
    async with engine.begin() as connection:
        await connection.run_sync(_to("0006"))
        await connection.execute(
            insert(THREADS),
            [_old_thread("acme", "t1"), _old_thread("bolt", "t1"), _old_thread("acme", "lost")],
        )
        await connection.execute(
            insert(EVENTS), [_created("acme", 1, "t1", ALICE), _created("bolt", 1, "t1", ZOE)]
        )


async def test_upgrading_finds_who_started_each_chat(engine: AsyncEngine) -> None:
    await _before_0007(engine)
    await migrate(engine)
    storage = SqlStorage(engine)
    acmes = await storage.thread(Scope("acme", "ws_1"), "t1", reader=Reader())
    assert acmes == Thread(
        id="t1",
        title="acme's",
        mode="suggest",
        focus=("plan",),
        started_by=UserActor(id="alice", name="Alice"),
    )
    bolts = await storage.thread(Scope("bolt", "ws_1"), "t1", reader=Reader())
    assert bolts is not None
    assert bolts.started_by == UserActor(id="zoe"), "each tenant's own, though the ids are alike"
    lost = await storage.thread(Scope("acme", "ws_1"), "lost", reader=Reader())
    assert lost is not None
    assert lost.started_by is None, "it follows its workspace"


async def test_upgrading_finds_the_same_as_a_thread_keeps_when_it_is_created(
    engine: AsyncEngine,
) -> None:
    person = UserActor(id="alice", name="Alice")
    actors: dict[str, Actor] = {
        "person": person,
        "agent": AgentActor(thread_id="t0", run_id="r0", on_behalf_of=person),
        "client": ExternalAgentActor(client_id="ide", on_behalf_of=person),
        "system": SystemActor(name="reflexr"),
    }
    await migrate(engine)
    workspaces, scope = Workspaces(SqlStorage(engine)), Scope("tenant_a", "ws_1")
    for thread_id, actor in actors.items():
        ws = await workspaces.open(scope.tenant_id, scope.workspace_id, actor=actor)
        await ws.commit(CreateThread(thread_id=thread_id))
    kept = {
        thread.id: thread.started_by
        for thread in await SqlStorage(engine).threads(scope, reader=Reader())
    }
    assert kept == {"person": person, "agent": None, "client": None, "system": None}
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0006"))
        written = await connection.execute(select(THREADS.c.id, THREADS.c.body))
        for thread_id, body in written.all():
            older = {k: v for k, v in body.items() if k not in {"started_by", "settings"}}
            await connection.execute(
                update(THREADS).where(THREADS.c.id == thread_id).values(body=older)
            )
    await migrate(engine)
    found = {
        thread.id: thread.started_by
        for thread in await SqlStorage(engine).threads(scope, reader=Reader())
    }
    assert found == kept


async def test_upgrading_fills_every_chat_and_changes_none_that_has_a_starter(
    engine: AsyncEngine,
) -> None:
    ids = [f"t{number:04}" for number in range(1203)]  # more than two batches of them
    async with engine.begin() as connection:
        await connection.run_sync(_to("0006"))
        await connection.execute(insert(THREADS), [_old_thread("acme", id) for id in ids])
        await connection.execute(
            insert(EVENTS),
            [_created("acme", seq, id, ALICE) for seq, id in enumerate(ids, start=1)],
        )
        kept = _old_thread("acme", ids[0])["body"] | {"started_by": ZOE}
        await connection.execute(update(THREADS).where(THREADS.c.id == ids[0]).values(body=kept))
    await migrate(engine)

    async def starters() -> list[str]:
        async with engine.connect() as connection:
            bodies = await connection.scalars(select(THREADS.c.body).order_by(THREADS.c.id))
            return [body["started_by"]["id"] for body in bodies]

    assert await starters() == ["zoe", *["alice"] * 1202]
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0006"))
    await migrate(engine)
    assert await starters() == ["zoe", *["alice"] * 1202], "a second time changes nothing"


async def nothing_yet(_engine: AsyncEngine, /, *, application_role: str | None = None) -> None:
    """Migrate nothing: the test does."""
    assert application_role is not None


@pytest.fixture
async def owned() -> AsyncIterator[AsyncEngine]:
    """An empty schema on PostgreSQL whose owner is no superuser, as a hosted database's is."""
    async with row_level_security(nothing_yet) as (admin, application):
        async with admin.begin() as connection:
            schema = await connection.scalar(text("SELECT current_schema()"))
            role = application.url.username
            await connection.execute(text(f'ALTER SCHEMA "{schema}" OWNER TO {role}'))
        yield application


@pytest.mark.postgres
async def test_upgrading_past_the_policies_sees_every_tenants_chats(owned: AsyncEngine) -> None:
    await _before_0007(owned)
    await migrate(owned)
    for tenant, starter in (("acme", "alice"), ("bolt", "zoe")):
        found = await SqlStorage(owned).thread(Scope(tenant, "ws_1"), "t1", reader=Reader())
        assert found is not None
        assert found.started_by is not None
        assert found.started_by.id == starter
        assert found.title == f"{tenant}'s", "the rest of the chat is as it was"


@pytest.mark.postgres
async def test_a_role_the_policies_hold_is_refused_and_not_recorded_as_done(
    owned: AsyncEngine,
) -> None:
    await _before_0007(owned)
    async with owned.begin() as connection:
        await connection.execute(text("ALTER TABLE artifactr_threads FORCE ROW LEVEL SECURITY"))
    with pytest.raises(DBAPIError, match="row-level security"):
        await migrate(owned)
    async with owned.connect() as connection:
        version = await connection.scalar(text(f"SELECT version_num FROM {VERSION_TABLE}"))
    assert version == "0006"
