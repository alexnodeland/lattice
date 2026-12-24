"""What a test's teardown cancels leaves no connection checked out (issue #836)."""

import asyncio
import inspect
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest

from artifactr.core import UserActor
from artifactr.sql import SqlStorage, create_schema
from artifactr.workspace import Workspaces
from tests.conftest import cancel_what_is_left, is_close
from tests.databases import empty_database


@pytest.mark.parametrize("closes", range(1, 21))
async def test_a_close_cut_short_by_the_teardown_returns_its_connection(
    tmp_path: Path, closes: int
) -> None:
    """The teardown cancels what is left as SQLAlchemy starts to close a read's session, the
    `closes`-th one; the database's disposal asserts that every connection came back."""
    async with empty_database("sqlite", tmp_path) as database:
        engine = database.engine()
        await create_schema(engine)
        ws = await Workspaces(SqlStorage(engine)).open("acme", "prod", actor=UserActor(id="a"))
        # Told of each close just before its task is made, so this test's turn comes before the
        # close's first step: cancelled there, a close returns no connection. Looking for one on
        # every turn of the loop found the same moment, but kept a slow runner busy for minutes.
        closes_made: asyncio.Queue[Coroutine[Any, Any, Any]] = asyncio.Queue()

        def made(
            loop: asyncio.AbstractEventLoop, coro: Coroutine[Any, Any, Any], **options: Any
        ) -> asyncio.Task[Any]:
            if is_close(coro):
                closes_made.put_nowait(coro)
            return asyncio.Task(coro, loop=loop, **options)

        async def read() -> None:
            while True:
                await ws.threads()

        asyncio.get_running_loop().set_task_factory(made)
        reading = asyncio.create_task(read())
        for _ in range(closes - 1):
            await closes_made.get()
        close = await closes_made.get()
        assert inspect.getcoroutinestate(close) == inspect.CORO_CREATED
        await cancel_what_is_left()
        assert reading.cancelled()
