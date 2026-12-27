"""Migration 0009 on a database that holds rows, and its downgrade (ADR-0123).

It runs on SQLite and PostgreSQL. The rows are made by the release before, which wrote no
``private_to``; the upgrade leaves them shared, and the downgrade refuses while any row is private
or says a private chat made it, and loses nothing when none is.
"""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from artifactr.core import UserActor
from artifactr.sql import SqlStorage, migrate
from artifactr.sql.schema import _alembic_config
from artifactr.workspace import Reader, Scope, Workspaces
from tests.databases import SQL_BACKENDS, Database, empty_database

ALICE = UserActor(id="alice")
SCOPE = Scope("t", "w")


@pytest.fixture(params=SQL_BACKENDS)
async def engine(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    database: Database
    async with empty_database(request.param, tmp_path) as database:
        yield database.engine()


async def _to(engine: AsyncEngine, revision: str, *, down: bool = False) -> None:
    run = command.downgrade if down else command.upgrade
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: run(_alembic_config(c), revision))


async def _rows(engine: AsyncEngine) -> int:
    async with engine.connect() as connection:
        return int(await connection.scalar(text("SELECT count(*) FROM artifactr_events")) or 0)


async def test_the_upgrade_leaves_what_it_finds_shared_and_the_downgrade_loses_none(
    engine: AsyncEngine,
) -> None:
    await migrate(engine)
    ws = await Workspaces(SqlStorage(engine)).open("t", "w", actor=ALICE)
    thread = await ws.create_thread("Launch")
    await ws.post_message(thread.id, "hello")
    await _to(engine, "0008", down=True)
    await _to(engine, "0009")
    storage = SqlStorage(engine)
    assert [t.id for t in await storage.threads(SCOPE, reader=Reader())] == [thread.id]
    assert await _rows(engine) == 2
    await _to(engine, "0008", down=True)
    assert await _rows(engine) == 2, "downgrading forgets no row"


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("artifactr_events", "private_to"),
        ("artifactr_events", "origin_private_to"),
        ("artifactr_threads", "private_to"),
    ],
)
async def test_the_downgrade_refuses_while_any_row_is_private_or_has_an_origin(
    engine: AsyncEngine, table: str, column: str
) -> None:
    await migrate(engine)
    ws = await Workspaces(SqlStorage(engine)).open("t", "w", actor=ALICE)
    await ws.create_thread("Launch")
    async with engine.begin() as connection:
        await connection.execute(text(f"UPDATE {table} SET {column} = 'alice'"))
    with pytest.raises(RuntimeError, match="private"):
        await _to(engine, "0008", down=True)
    async with engine.connect() as connection:
        assert await connection.scalar(text(f"SELECT count(*) FROM {table}")) == 1
        version = await connection.scalar(text("SELECT version_num FROM artifactr_alembic_version"))
    assert version == "0009", "it stayed where it was"
    async with engine.begin() as connection:
        await connection.execute(text(f"UPDATE {table} SET {column} = NULL"))
    await _to(engine, "0008", down=True)
