"""The server: WebSocket and REST at /v1, MCP at /mcp.

Run it with ``docplan-serve`` (or ``uv run --package docplan docplan-serve``) and connect with
the ``docplan`` terminal client.

Workspaces are kept in memory, or in the database at ``DOCPLAN_DATABASE_URL`` (for example
``sqlite+aiosqlite:///docplan.db``), which is migrated to artifactr's schema at startup.

With ``OTEL_EXPORTER_OTLP_ENDPOINT`` set, docplan reports its traces, metrics and logs there;
with ``LANGFUSE_PUBLIC_KEY`` too, it files each turn in Langfuse and mirrors the ``main``
workspace's feedback to Langfuse scores. stackr's stack provides both, and its Collector sends
Langfuse every trace, so with ``DOCPLAN_LANGFUSE=scores`` docplan sends Langfuse only the
scores and each turn's session, user and tags.

With ``DOCPLAN_EVAL_SAMPLE_RATE`` set, a judge judges that share of the agent's turns as they
end, and its verdicts are feedback beside people's (see :mod:`docplan.evals`).

With ``DOCPLAN_FILES=fake``, it also serves native files' REST surface at /v1, Word documents
read by artifactr's fake app and kept in memory, which the acceptance tests fuzz (the ``api``
task). A real application reads files with its own app and keeps them in its stores.

Authentication here is a demo: the user is whatever the ``x-user`` header (or ``user`` query
parameter) says, and every user shares one tenant. Real applications resolve actors from their
own sessions or tokens.
"""

import asyncio
import contextlib
import os
from collections.abc import AsyncGenerator
from importlib.metadata import version
from typing import Any

import uvicorn
from fastapi import FastAPI
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.models import Model
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from starlette.requests import HTTPConnection

from artifactr import InMemoryStorage, Runner, Session, SystemActor, UserActor, Workspaces
from artifactr.core import Actor, ExternalAgentActor, TenantId
from artifactr.evals import TaskCompletion
from artifactr.fastapi import artifactr_router
from artifactr.files import FakeApp, InMemoryBlobs, InMemoryCheckouts, NativeFiles, WordDocument
from artifactr.files.fastapi import files_router
from artifactr.langfuse import langfuse_turn
from artifactr.mcp import ArtifactrMcp
from artifactr.otel import LangfuseMode, TelemetryHandle, configure_telemetry
from artifactr.scores import FeedbackMirror, sync_score_configs
from artifactr.sql import SqlStorage, create_sqlite_engine, migrate
from artifactr.workspace import Storage
from docplan.agent import build_agent
from docplan.artifacts import Doc, EditSize, Plan, Rating
from docplan.controls import AGENT, LOG_CONFIG, enforced
from docplan.evals import online_from_environment
from evalr.langfuse import LangfuseScoreConfigStore, LangfuseScoreSink
from lattice_core.limits import BODY, MESSAGE

TENANT: TenantId = "demo"
MIRRORED = "main"
"""The workspace whose feedback is mirrored to Langfuse: the terminal client's default."""


async def resolve_actor(connection: HTTPConnection) -> tuple[TenantId, Actor]:
    """Demo authentication: trust the ``x-user`` header or ``user`` query parameter."""
    user = connection.headers.get("x-user") or connection.query_params.get("user") or "guest"
    return TENANT, UserActor(id=user, name=user)


async def resolve_client(_ctx: object) -> tuple[TenantId, ExternalAgentActor]:
    """Demo authentication for MCP clients: every client is one external agent."""
    return TENANT, ExternalAgentActor(client_id="mcp", name="MCP client")


def create_app(
    *,
    model: Model | str | None = None,
    storage: Storage | None = None,
    database_url: str | None = None,
    telemetry: TelemetryHandle | None = None,
) -> FastAPI:
    """Build the docplan application.

    Args:
        model: The agent's model; see :func:`docplan.agent.build_agent`.
        storage: Where workspaces live, if not in a database of docplan's own.
        database_url: A SQLAlchemy URL with an async driver, such as
            ``sqlite+aiosqlite:///docplan.db`` or ``postgresql+asyncpg://host/db``. Defaults to
            ``DOCPLAN_DATABASE_URL``. Without a storage or a URL, workspaces live in memory.
        telemetry: OpenTelemetry, set up by :func:`telemetry_from_environment`; also Langfuse
            when it has a client.

    The agent's turns are judged online when ``DOCPLAN_EVAL_SAMPLE_RATE`` is set; see
    :func:`docplan.evals.online_from_environment`.
    """
    database_url = database_url or os.environ.get("DOCPLAN_DATABASE_URL")
    engine = open_database(database_url) if storage is None and database_url else None
    if engine is not None:
        storage = SqlStorage(engine)
    providers: dict[str, Any] = {}
    if telemetry is not None:
        providers = {
            "tracer_provider": telemetry.tracer_provider,
            "meter_provider": telemetry.meter_provider,
        }
    files = (
        NativeFiles(InMemoryBlobs(), InMemoryCheckouts(), FakeApp())
        if os.environ.get("DOCPLAN_FILES") == "fake"
        else None
    )
    types = [Doc, Plan, WordDocument] if files else [Doc, Plan]
    workspaces = Workspaces(storage or InMemoryStorage(), types=types, **providers)
    langfuse = telemetry.langfuse if telemetry else None
    judging = online_from_environment()
    # Every tool the agent runs goes through the enforcer (see docplan.controls).
    capabilities: list[AbstractCapability[Session[None]]] = [enforced(workspaces, types)]
    if telemetry is not None:
        capabilities.append(telemetry.capability())
    runner = Runner(
        build_agent(model, capabilities=capabilities),
        app=None,
        agent_name=AGENT,
        turn_context=langfuse_turn if langfuse else None,
        evaluators=[judging] if judging else [],
        **providers,
    )
    mcp = ArtifactrMcp(workspaces, runner, resolve=resolve_client)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        async with contextlib.AsyncExitStack() as stack:
            if engine is not None:
                if telemetry is not None:
                    telemetry.instrument_engine(engine)
                await migrate(engine)
                stack.push_async_callback(engine.dispose)
            if langfuse is not None:
                configs = LangfuseScoreConfigStore(langfuse)
                await sync_score_configs(configs, [Rating, EditSize, TaskCompletion])
                workspace = await workspaces.open(TENANT, MIRRORED, actor=SystemActor())
                mirror = FeedbackMirror(workspace, LangfuseScoreSink(langfuse), cursor="langfuse")
                stack.push_async_callback(_cancel, asyncio.create_task(mirror.follow()))
            if judging is not None:  # finish judging before the database closes
                stack.push_async_callback(judging.drain)
            stack.push_async_callback(runner.aclose)  # stop the runs still going, then judge
            await _recover(workspaces, runner)  # what a process that died was asked
            await stack.enter_async_context(mcp.lifespan())  # MCP stops first
            yield

    app = FastAPI(title="docplan", lifespan=lifespan, max_body_size=BODY)
    app.include_router(
        artifactr_router(workspaces, runner, resolve_actor=resolve_actor, **providers),
        prefix="/v1",
    )
    if files is not None:
        app.include_router(
            files_router(workspaces, files, resolve_actor=resolve_actor),
            prefix="/v1",
            max_body_size=max(BODY, files.limit),  # a file's bytes, which the store limits
        )
    app.mount("/mcp", mcp.http_app(streamable_http_path="/"))
    if telemetry is not None:
        telemetry.instrument_app(app)

    @app.get("/")
    async def about() -> dict[str, str]:
        return {
            "name": "docplan",
            "stream": "/v1/workspaces/{workspace_id}/stream",
            "commands": "/v1/workspaces/{workspace_id}/commands",
            "mcp": "/mcp",
        }

    return app


def open_database(url: str) -> AsyncEngine:
    """Create an engine for ``url``; SQLite needs artifactr's own engine settings."""
    if make_url(url).get_backend_name() == "sqlite":
        return create_sqlite_engine(url)
    return create_async_engine(url)


def telemetry_from_environment() -> TelemetryHandle | None:
    """Set up OpenTelemetry, and Langfuse, as the environment asks.

    OpenTelemetry when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set, and Langfuse with it when
    ``LANGFUSE_PUBLIC_KEY`` is set; otherwise, nothing. docplan sends Langfuse its traces, or,
    with ``DOCPLAN_LANGFUSE=scores``, only its scores and each turn's session, user and tags,
    for a Collector that sends Langfuse the traces already.
    """
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return None
    langfuse: LangfuseMode | None = None
    if os.environ.get("LANGFUSE_PUBLIC_KEY"):
        langfuse = "scores" if os.environ.get("DOCPLAN_LANGFUSE") == "scores" else "traces"
    return configure_telemetry(
        service_name="docplan",
        service_version=version("docplan"),
        environment=os.environ.get("DOCPLAN_ENVIRONMENT", "development"),
        langfuse=langfuse,
    )


async def _recover(workspaces: Workspaces, runner: Runner[None]) -> None:
    """Take each turn the tenant's threads were asked for and no run has taken (ADR-0070)."""
    after = None
    while page := await workspaces.list(TENANT, actor=SystemActor(), after=after):
        for workspace_id in page:
            await runner.recover(await workspaces.keeper(TENANT, workspace_id, actor=SystemActor()))
        after = page[-1]


async def _cancel(task: "asyncio.Task[None]") -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def main() -> None:
    """Serve docplan on ``DOCPLAN_HOST``:``DOCPLAN_PORT`` (default 127.0.0.1:8000)."""
    host = os.environ.get("DOCPLAN_HOST", "127.0.0.1")
    port = int(os.environ.get("DOCPLAN_PORT", "8000"))
    telemetry = telemetry_from_environment()
    try:
        uvicorn.run(
            create_app(telemetry=telemetry),
            host=host,
            port=port,
            log_config=LOG_CONFIG,
            ws_max_size=MESSAGE,
        )
    finally:
        if telemetry is not None:
            telemetry.shutdown()
