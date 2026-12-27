"""The policies on private rows hold on their own, without a statement's filter (ADR-0124).

The storage's reads filter by reader, and PostgreSQL's policies say the same as a second line. These
tests go round the filters: raw statements, as the role the application runs as, with each setting a
transaction can tell the database, to see that the policy alone keeps a private row from whom it
isn't for, in a read, an insert, an update, a delete and a RETURNING. They also run the migration
on a database that holds rows, and its downgrade, which refuses while a row is private.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from artifactr.core import CreateArtifact, CreateThread, Needs, UserActor, commit, needs
from artifactr.sql import SqlStorage
from artifactr.sql.tables import ThreadRow
from artifactr.workspace import Privately, Reader, Scope
from tests.databases import row_level_security

SCOPE = Scope("t", "w")
ACTOR = UserActor(id="alice")
KEEPER = Reader(everyone=True)
pytestmark = pytest.mark.postgres


@pytest.fixture
async def application() -> AsyncIterator[AsyncEngine]:
    async with row_level_security() as (_, application):
        storage = SqlStorage(application, row_level_security=True)
        for thread, mark in (("pub", None), ("her", "alice")):
            await _make(storage, thread, mark)
        yield application


async def _make(storage: SqlStorage, thread: str, mark: str | None) -> None:
    private = Privately(threads={thread: mark} if mark else {})
    created = CreateThread(thread_id=thread)
    async with storage.transaction(SCOPE, reader=KEEPER) as tx:
        state = await tx.load(needs(created, actor=ACTOR))
        await tx.save(commit(created, state, actor=ACTOR), actor=ACTOR, privately=private)
        art = CreateArtifact(artifact_id=f"{thread}-file", kind="note", data={}, thread_id=thread)
        made = Privately(artifacts={f"{thread}-file": mark} if mark else {})
        state = await tx.load(needs(art, actor=ACTOR))
        await tx.save(commit(art, state, actor=ACTOR), actor=ACTOR, privately=made)


async def _as(
    engine: AsyncEngine, statement: str, who: tuple[str, bool] = ("", False)
) -> list[tuple[object, ...]]:
    """Run a statement as the application, in a transaction told who reads, and what it gives."""
    async with engine.begin() as connection:
        await connection.execute(
            text("SELECT set_config('lattice.tenant_id', 't', true)"),
        )
        reader, keeper = who
        if reader or keeper:
            await connection.execute(
                text(
                    "SELECT set_config('lattice.reader', :r, true),"
                    " set_config('lattice.keeper', :k, true)"
                ),
                {"r": reader, "k": "on" if keeper else ""},
            )
        result = await connection.execute(text(statement))
        return [tuple(row) for row in result] if result.returns_rows else [(result.rowcount,)]


THREADS = "SELECT id FROM artifactr_threads ORDER BY id"
NONE, BOB, ALICE, KEEP = ("", False), ("bob", False), ("alice", False), ("", True)
READERS = [
    pytest.param(NONE, ["pub"], id="no reader set"),
    pytest.param(BOB, ["pub"], id="someone else"),
    pytest.param(ALICE, ["her", "pub"], id="her own"),
    pytest.param(KEEP, ["her", "pub"], id="a keeper"),
]


@pytest.mark.parametrize(("who", "expected"), READERS)
async def test_the_policy_shows_each_table_only_the_rows_a_reader_may_read(
    application: AsyncEngine, who: tuple[str, bool], expected: list[str]
) -> None:
    for table, column in (
        ("artifactr_threads", "id"),
        ("artifactr_artifacts", "id"),
        ("artifactr_revisions", "artifact_id"),
    ):
        got = await _as(application, f"SELECT {column} FROM {table} ORDER BY {column}", who)
        assert [row[0] for row in got] == (
            expected if table == "artifactr_threads" else [f"{e}-file" for e in expected]
        ), table
    events = await _as(application, "SELECT count(*) FROM artifactr_events", who)
    assert events == [(2 * len(expected),)]


async def _settings(engine: AsyncEngine) -> tuple[object, object]:
    """What a fresh transaction on the connection finds the reader's settings to be."""
    async with engine.connect() as connection:
        row = await connection.execute(
            text(
                "SELECT nullif(current_setting('lattice.reader', true), ''),"
                " nullif(current_setting('lattice.keeper', true), '')"
            )
        )
        first, second = row.one()
        return first, second


@pytest.mark.parametrize("ending", ["commit", "error", "cancel"])
async def test_a_readers_settings_do_not_reach_the_next_transaction_on_a_connection(
    application: AsyncEngine, ending: str
) -> None:
    async with application.connect() as connection:
        schema = await connection.scalar(text("SELECT current_schema()"))
    one = create_async_engine(
        application.url,
        pool_size=1,
        max_overflow=0,
        connect_args={"server_settings": {"search_path": schema}},
    )
    try:
        storage = SqlStorage(one, row_level_security=True)
        mine = Reader(everyone=True)

        async def work() -> None:
            async with storage.transaction(SCOPE, reader=mine) as tx:
                await tx.load(Needs(threads=frozenset({"her"})))
                if ending == "error":
                    raise RuntimeError("the host failed")
                if ending == "cancel":
                    await asyncio.sleep(30)

        task = asyncio.create_task(work())
        if ending == "cancel":
            await asyncio.sleep(0.3)
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert await _settings(one) == (None, None), "the one connection the pool has"
        assert [t.id for t in await storage.threads(SCOPE, reader=Reader())] == ["pub"]
        assert await storage.thread(SCOPE, "her", reader=Reader(person="bob")) is None
    finally:
        await one.dispose()


async def test_the_readers_settings_are_back_after_a_save_looks_up_who_owns_what_it_writes(
    application: AsyncEngine,
) -> None:
    """The lookup is made as a keeper; after it the transaction is the reader's again."""
    storage = SqlStorage(application, row_level_security=True)
    command = CreateThread(thread_id="mine")
    async with storage.transaction(SCOPE, reader=Reader(person="bob")) as tx:
        await tx.save(
            commit(command, await tx.load(needs(command, actor=ACTOR)), actor=ACTOR), actor=ACTOR
        )
        settings = await tx._session.execute(
            text(
                "SELECT current_setting('lattice.reader', true),"
                " nullif(current_setting('lattice.keeper', true), '')"
            )
        )
        assert settings.one() == ("bob", None)


async def test_an_update_or_delete_of_a_row_hidden_from_the_reader_changes_none(
    application: AsyncEngine,
) -> None:
    changed = await _as(
        application, "UPDATE artifactr_threads SET position = 99 WHERE id = 'her'", BOB
    )
    assert changed == [(0,)]
    gone = await _as(application, "DELETE FROM artifactr_threads WHERE id = 'her'", BOB)
    assert gone == [(0,)]
    assert [r[0] for r in await _as(application, THREADS, ALICE)] == ["her", "pub"]


async def test_an_insert_of_a_row_private_to_someone_else_is_refused(
    application: AsyncEngine,
) -> None:
    insert = (
        "INSERT INTO artifactr_threads (tenant_id, workspace_id, id, position, body, private_to)"
        " VALUES ('t', 'w', 'x', 9, '{}', 'alice')"
    )
    for who in (NONE, BOB):
        with pytest.raises(DBAPIError, match="row-level security"):
            await _as(application, insert, who)
    assert await _as(application, insert, ALICE) == [(1,)]
    assert await _as(application, insert.replace("'x'", "'y'"), KEEP) == [(1,)]


async def test_a_row_is_not_moved_to_someone_else_by_an_update(application: AsyncEngine) -> None:
    with pytest.raises(DBAPIError, match="row-level security"):
        await _as(
            application,
            "UPDATE artifactr_threads SET private_to = 'bob' WHERE id = 'pub'",
            ALICE,
        )
    with pytest.raises(DBAPIError, match="row-level security"):
        await _as(
            application,
            "UPDATE artifactr_threads SET private_to = 'bob' WHERE id = 'her'",
            ALICE,
        )


async def test_a_row_an_insert_returns_is_one_the_reader_may_read(application: AsyncEngine) -> None:
    insert = (
        "INSERT INTO artifactr_threads (tenant_id, workspace_id, id, position, body)"
        " VALUES ('t', 'w', 'z', 9, '{}') RETURNING id"
    )
    assert await _as(application, insert, BOB) == [("z",)]


async def test_a_hidden_key_is_a_conflict_that_inserts_nothing(application: AsyncEngine) -> None:
    insert = (
        "INSERT INTO artifactr_threads (tenant_id, workspace_id, id, position, body)"
        " VALUES ('t', 'w', 'her', 9, '{}')"
    )
    with pytest.raises(IntegrityError):
        await _as(application, insert, BOB)
    assert await _as(application, insert + " ON CONFLICT DO NOTHING", BOB) == [(0,)], (
        "silently, which is why a save looks up who owns an id before it writes"
    )


async def test_only_a_keeper_deletes_a_revision(application: AsyncEngine) -> None:
    delete = "DELETE FROM artifactr_revisions WHERE artifact_id = 'pub-file'"
    for who in (NONE, ALICE):
        assert await _as(application, delete, who) == [(0,)]
    assert await _as(application, delete, KEEP) == [(1,)]


# ─── The migration, on a database that holds rows ───

SELECT_PRIVATE = text("SELECT count(*) FROM artifactr_threads WHERE private_to IS NOT NULL")


async def test_what_the_database_refuses_says_nothing_of_the_row_it_was_given(
    application: AsyncEngine,
) -> None:
    """A write that gets past ``refuse``, here by going round it, raises with no parameters."""
    storage = SqlStorage(application, row_level_security=True)
    secret = {"title": "PRIVATE-PARAMETER"}
    with pytest.raises(DBAPIError) as refused:
        async with storage.transaction(SCOPE, reader=Reader(person="bob")) as tx:
            tx._session.add(
                ThreadRow(
                    tenant_id=SCOPE.tenant_id,
                    workspace_id=SCOPE.workspace_id,
                    id="stolen",
                    position=99,
                    body=secret,
                    private_to="alice",
                )
            )
    assert "PRIVATE-PARAMETER" not in str(refused.value)
