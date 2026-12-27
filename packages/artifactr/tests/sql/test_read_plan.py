"""A read of the log is planned from its indexes, not from the whole of the log (ADR-0124).

A person's page of the log is the shared rows and their own, two ranges of two indexes. Asked as
``seq IN (SELECT ...)``, the planner could run both ranges again for each row of the workspace's
log, which the generic plan of a prepared statement does from its fifth use: a page of 100 took
25 ms for 1,200 events, and more with every event the log held. These tests ask PostgreSQL for
the plan of every statement a read runs, as the generic plan a prepared statement gets, and fail
on its shape: a time would pass on a small log and fail on a slow machine.
"""

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from artifactr.core import SystemActor, UserActor
from artifactr.sql import SqlStorage, create_schema
from artifactr.workspace import Workspaces
from tests.artifact_types import Note
from tests.databases import Database

pytestmark = pytest.mark.postgres

ALICE = UserActor(id="alice")


async def _statements(engine: AsyncEngine, read: str) -> list[tuple[str, tuple[object, ...]]]:
    """The statements on the log that a read of the log runs, and their parameters."""
    storage = SqlStorage(engine)
    workspace = await Workspaces(storage).open("t", "w", actor=ALICE)
    for number in range(30):
        await workspace.create(Note(text="draft"), artifact_id=f"a{number}")
    seen: list[tuple[str, tuple[object, ...]]] = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def capture(_conn: object, _cur: object, statement: str, params: object, *_: object) -> None:
        if "FROM artifactr_events" in statement and isinstance(params, tuple):
            seen.append((statement, params))

    if read == "keeper":
        keeper = await Workspaces(storage).keeper("t", "w", actor=SystemActor(name="job"))
        await keeper.read(after_seq=5, limit=10)
    else:
        await workspace.read(after_seq=5, limit=10)
        await workspace.read(before_seq=25, last=10)
    event.remove(engine.sync_engine, "before_cursor_execute", capture)
    assert seen, "the read ran no statement on the log"
    return seen


@pytest.mark.parametrize("read", ["person", "keeper"])
async def test_a_page_of_the_log_is_planned_from_its_indexes_in_the_generic_plan_too(
    database: Database, read: str
) -> None:
    engine = database.engine()
    if engine.dialect.name != "postgresql":
        pytest.skip("the plan is PostgreSQL's")
    await create_schema(engine)
    statements = await _statements(engine, read)
    async with engine.connect() as connection:
        raw = await connection.get_raw_connection()
        driver = raw.driver_connection
        assert driver is not None
        await driver.execute("SET plan_cache_mode = force_generic_plan")
        await driver.execute("SET enable_seqscan = off")
        for statement, params in statements:
            prepared = await driver.prepare("EXPLAIN (COSTS OFF) " + statement)
            plan = "\n".join(row[0] for row in await prepared.fetch(*params))
            assert "Semi Join" not in plan, plan
            assert "Seq Scan on artifactr_events" not in plan, plan
        await driver.execute("RESET plan_cache_mode")
        await driver.execute("RESET enable_seqscan")
        await connection.rollback()
