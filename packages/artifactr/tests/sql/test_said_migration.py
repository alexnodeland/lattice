"""What was said in the chats from before is found after the upgrade (artifactr ADR-0121).

Migration 0008 makes a row of each message, notice and tool result the log has, in batches. These
tests build a database at 0007, as the release before wrote it, upgrade it, and search; and run
the migration against a connection that records what it is asked, where no PostgreSQL is
configured, so every run checks the PostgreSQL statements.
"""

import importlib.util
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from alembic import command
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncEngine

from artifactr.core import (
    AgentActor,
    AnswerDeferred,
    DeferredRequest,
    RunPaused,
    RunStarted,
    ToolCalled,
    ToolReturned,
    UserActor,
)
from artifactr.sql import SqlStorage, migrate
from artifactr.sql.schema import _alembic_config
from artifactr.workspace import Workspace, Workspaces
from tests.databases import SQL_BACKENDS, Database, empty_database

VERSIONS = Path(__file__).parents[2] / "src/artifactr/sql/migrations/versions"
SAID = VERSIONS / "0008_said.py"
ALICE = UserActor(id="alice", name="Alice")


@contextmanager
def an_older_release() -> Iterator[None]:
    """Write as the release before did, which kept no rows of what was said."""
    with patch("artifactr.sql.storage.said_rows", return_value=[]):
        yield


@pytest.fixture(params=SQL_BACKENDS)
async def database(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Database]:
    async with empty_database(request.param, tmp_path) as database:
        yield database


async def _upgraded_to(engine: AsyncEngine, revision: str) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.upgrade(_alembic_config(c), revision))


async def _written_before(engine: AsyncEngine, *, messages: int = 3) -> tuple[Workspace, str]:
    """A chat as the release before left it: messages, a notice, results, and one search's."""
    await _upgraded_to(engine, "0007")
    with an_older_release():
        ws = await Workspaces(SqlStorage(engine)).open("t", "w", actor=ALICE)
        thread = (await ws.create_thread("Launch")).id
        await ws.post_message(thread, "The launch is on Tuesday")
        await ws.post_message(thread, "Tuesday is a holiday", kind="notice")
        agent = ws.as_actor(AgentActor(thread_id=thread, run_id="run_1", on_behalf_of=ALICE))
        await agent.record(RunStarted(run_id="run_1", thread_id=thread))
        for call, (tool, summary) in enumerate(
            (
                ("web_fetch", "Tuesday: the hall is free"),
                ("search_conversation", "a record of Tuesday"),
                ("web_fetch", "   "),
            )
        ):
            named: dict[str, Any] = {
                "run_id": "run_1",
                "thread_id": thread,
                "tool_call_id": f"c{call}",
            }
            await agent.record(ToolCalled.model_validate({**named, "tool_name": tool}))
            await agent.record(
                ToolReturned.model_validate(
                    {**named, "tool_name": tool, "status": "ok", "summary": summary}
                )
            )
        asked = DeferredRequest(tool_call_id="q1", tool_name="ask_user", kind="question")
        await agent.record(RunPaused(run_id="run_1", thread_id=thread, requests=(asked,)))
        await ws.commit(
            AnswerDeferred(run_id="run_1", tool_call_id="q1", answer={"reply": "Tuesday works"})
        )
        for number in range(messages):
            await ws.post_message(thread, f"filler {number}")
    return ws, thread


async def test_what_was_said_before_the_upgrade_is_found_after_it(database: Database) -> None:
    engine = database.engine()
    ws, thread = await _written_before(engine)
    await migrate(engine)
    found = (await ws.search(thread, "tuesday")).hits
    assert sorted((hit.kind, hit.tool) for hit in found) == [
        ("answer", None),
        ("message", None),
        ("notice", None),
        ("result", "web_fetch"),
    ]
    assert not (await ws.search(thread, "record")).hits, "a search's own result isn't kept"
    assert len((await ws.search(thread, "filler", limit=50)).hits) == 3


async def test_a_chat_of_more_than_a_batch_is_filled_whole(database: Database) -> None:
    engine = database.engine()
    ws, thread = await _written_before(engine, messages=520)
    await migrate(engine)
    assert len((await ws.search(thread, "filler", limit=50)).hits) == 50
    [last] = (await ws.search(thread, "filler 519")).hits
    assert last.extract == "filler 519"
    assert (await ws.search(thread, "filler 0")).hits[0].extract == "filler 0"


async def test_a_downgrade_drops_what_the_upgrade_made_and_a_second_upgrade_makes_it_again(
    database: Database,
) -> None:
    engine = database.engine()
    ws, thread = await _written_before(engine)
    await migrate(engine)
    async with engine.begin() as connection:
        await connection.run_sync(lambda c: command.downgrade(_alembic_config(c), "0007"))
    async with engine.connect() as connection:
        names = await connection.run_sync(lambda c: inspect(c).get_table_names())
    assert not [name for name in names if name.startswith("artifactr_said")]
    await migrate(engine)
    assert len((await ws.search(thread, "tuesday")).hits) == 4


# ─── the statements, where no PostgreSQL is configured ────────────────────────


class Connection:
    """Stands in for a connection: records what it is asked, and answers the log's batches."""

    def __init__(self, dialect: str, batches: list[list[tuple[Any, ...]]] | None = None) -> None:
        self.dialect = (
            postgresql.dialect() if dialect == "postgresql" else SimpleNamespace(name=dialect)
        )
        self.statements: list[str] = []
        self.inserted: list[Any] = []
        self.batches = list(batches or [])

    def exec_driver_sql(self, sql: str) -> None:
        self.statements.append(sql)

    def execute(self, statement: Any, parameters: Any = None) -> SimpleNamespace:
        if getattr(statement, "is_select", False):
            return SimpleNamespace(all=lambda: self.batches.pop(0) if self.batches else [])
        if getattr(statement, "is_insert", False):
            self.inserted.append(parameters)
        else:
            self.statements.append(str(statement))
        return SimpleNamespace(all=list)


def _migration(connection: Connection, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("said", SAID)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    op = SimpleNamespace(
        get_bind=lambda: connection,
        create_table=lambda *_, **__: connection.statements.append("CREATE TABLE"),
        drop_table=lambda name: connection.statements.append(f"DROP TABLE {name}"),
        execute=lambda sql: connection.statements.append(sql),
        f=lambda name: name,
    )
    monkeypatch.setattr(module, "op", op)
    return module


def test_on_postgresql_the_table_has_its_words_its_policy_and_the_upgrade_reads_past_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = Connection("postgresql")
    migration = _migration(connection, monkeypatch)
    migration.upgrade()
    statements = connection.statements
    assert statements[0] == "CREATE TABLE"
    assert "GENERATED ALWAYS AS" in statements[1]
    assert "to_tsvector('simple', translate(lower(regexp_replace(text," in statements[1]
    assert statements[2].endswith("ENABLE ROW LEVEL SECURITY")
    assert statements[3].startswith("CREATE POLICY artifactr_said_tenant ON artifactr_said")
    assert "WITH CHECK" in statements[3]
    assert statements[4] == "SET LOCAL row_security = off", "before the log is read"
    connection.statements.clear()
    migration.downgrade()
    assert connection.statements == ["DROP TABLE artifactr_said"]


def test_the_accents_the_migration_folds_are_those_of_latin_1_and_only_those() -> None:
    spec = importlib.util.spec_from_file_location("said", SAID)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    letters, plain = module._accents()
    assert len(letters) == len(plain)
    assert dict(zip(letters, plain, strict=True))["é"] == "e"
    assert "ø" not in letters, "it has no accent to take off, and a translate costs by the map"
    assert all(ord(c) < 0x100 for c in letters)


def test_a_batch_of_nothing_said_is_skipped_and_the_next_one_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    quiet = ("t", "w", 1, "thr_1", "tool_returned", {"event": {"tool_name": "read_summaries"}})
    said = ("t", "w", 2, "thr_1", "message_posted", {"event": {"content": "hi\x00 there"}})
    connection = Connection("sqlite", [[quiet], [said], []])
    migration = _migration(connection, monkeypatch)
    migration._fill(connection)
    assert [row["text"] for rows in connection.inserted for row in rows] == ["hi there"]


@pytest.mark.parametrize(
    ("event_type", "event", "expected"),
    [
        ("message_posted", {"content": "hello"}, ("message", "hello")),
        ("message_posted", {"kind": "notice", "content": "careful"}, ("notice", "careful")),
        ("message_posted", {"content": None}, None),
        ("message_posted", {"content": " \n "}, None),
        ("tool_returned", {"tool_name": "web_fetch", "summary": "a page"}, ("result", "a page")),
        ("tool_returned", {"tool_name": "search_conversation", "summary": "x"}, None),
        ("tool_returned", {"tool_name": "read_conversation", "summary": "x"}, None),
        ("tool_returned", {"summary": 7}, None),
        ("message_posted", {"content": "x" * 100_001}, ("message", "x" * 100_000)),
        (
            "deferred_answered",
            {"tool_name": "ask_user", "answer": {"answers": [{"other": "Monday"}]}},
            ("answer", "Monday"),
        ),
        (
            "deferred_answered",
            {"tool_name": "ask_user", "answer": {"answers": [{"selected": ["Tue", "Wed"]}]}},
            ("answer", "Tue\nWed"),
        ),
        (
            "deferred_answered",
            {"tool_name": "ask_user", "answer": {"reply": "Later"}},
            ("answer", "Later"),
        ),
        ("deferred_answered", {"tool_name": "ask_user", "answer": "Friday"}, ("answer", "Friday")),
        ("deferred_answered", {"tool_name": "ask_user", "approved": True}, None),
        ("deferred_answered", {"tool_name": "run", "answer": None, "approved": True}, None),
    ],
)
def test_a_row_is_made_of_what_an_event_said_and_of_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
    event_type: str,
    event: dict[str, Any],
    expected: tuple[str, str] | None,
) -> None:
    migration = _migration(Connection("sqlite"), monkeypatch)
    row = migration._row("t", "w", 5, "thr_1", event_type, {"event": event})
    assert row is None if expected is None else (row["kind"], row["text"]) == expected
