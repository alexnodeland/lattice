"""An application built from the router, with a scripted agent and header-based auth."""

import asyncio
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic_ai import Agent, DeferredToolRequests, FunctionToolset, RunContext
from starlette.requests import HTTPConnection

from artifactr.agent import ArtifactWorkspace, Runner, Session
from artifactr.core import Actor, Forbidden, TenantId, UserActor, WorkspaceId
from artifactr.fastapi import Unauthorized, artifactr_router
from artifactr.workspace import Access, Gate, Hidden, InMemoryStorage, Limits, Workspaces
from tests.agent.conftest import Script
from tests.artifact_types import Checklist, Note


class Latch:
    """Holds a tool call open across threads until the test releases it."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.released = threading.Event()

    async def wait(self) -> None:
        self.entered.set()
        await asyncio.to_thread(self.released.wait, 5)


def latch_tools() -> FunctionToolset[Session[Latch]]:
    tools = FunctionToolset[Session[Latch]]()

    @tools.tool
    async def hold(ctx: RunContext[Session[Latch]]) -> str:
        """Wait for the test."""
        await ctx.deps.app.wait()
        return "released"

    return tools


async def resolve_actor(connection: HTTPConnection) -> tuple[TenantId, Actor]:
    if connection.headers.get("x-token") == "bad":
        raise Unauthorized("bad token")
    if connection.headers.get("x-token") == "stranger":
        raise Forbidden("not in this tenant")
    if connection.headers.get("x-token") == "unnamed":
        raise HTTPException(status_code=400, detail="name the tenant")
    return connection.headers.get("x-tenant", "tenant"), UserActor(
        id=connection.headers.get("x-user", "alice")
    )


async def authorize(
    tenant_id: TenantId, workspace_id: WorkspaceId | None, actor: Actor, access: Access
) -> bool:
    """Refuse ``secret``, all but opening ``sealed``, and ``w2`` to Bob."""
    if workspace_id == "w2" and actor.participant == "user:bob":
        return False
    if workspace_id == "sealed":
        return access.action == "artifactr:open"
    return workspace_id != "secret"


def build(
    script: Script,
    *,
    latch: Latch | None = None,
    hidden: Hidden | None = None,
    hidden_refresh: timedelta = timedelta(seconds=30),
    gate: Gate | None = None,
    limits: Limits | None = None,
    ask: bool = False,
    **options: Any,
) -> tuple[FastAPI, Runner[Latch]]:
    agent: Agent[Session[Latch], Any] = Agent(
        script.model,
        deps_type=Session[Latch],
        output_type=[str, DeferredToolRequests] if ask else str,
        toolsets=[latch_tools()],
        capabilities=[ArtifactWorkspace(types=[Note, Checklist], ask=ask)],
    )
    runner = Runner(agent, app=latch or Latch())
    workspaces = Workspaces(
        InMemoryStorage(),
        types=[Note, Checklist],
        authorize=authorize,
        hidden=hidden,
        hidden_refresh=hidden_refresh,
        gate=gate,
        limits=limits,
    )
    app = closing(runner)
    router = artifactr_router(workspaces, runner, resolve_actor=resolve_actor, **options)
    app.include_router(router, prefix="/v1")
    return app, runner


def closing(runner: Runner[Any]) -> FastAPI:
    """An application that closes ``runner`` as it stops, as a deployment's would.

    Without it a run still going as a test's client exits is destroyed with the client's
    event loop, its coroutines never awaited, and reported under a later test.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await runner.aclose()

    return FastAPI(lifespan=lifespan)


@pytest.fixture
def client() -> Iterator[TestClient]:
    app, _ = build(Script())
    with TestClient(app) as client:
        yield client


def command(command_id: str, **command: Any) -> dict[str, Any]:
    return {"type": "command", "command_id": command_id, "command": command}


def hello(**options: Any) -> dict[str, Any]:
    return {"type": "hello", "protocol": "artifactr.v1", **options}


def wait_for(check: Callable[[], bool], timeout: float = 5) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out waiting"
        time.sleep(0.01)
