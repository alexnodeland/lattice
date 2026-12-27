"""The router: REST endpoints and the WebSocket stream, over one command handler."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, WebSocket
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict
from starlette.requests import HTTPConnection

from lattice_core.commands import calls, carries_frames
from lattice_core.recheck import INTERVAL, checked
from lattice_core.refusals import Refused, refusals
from reflexr.core import (
    Actor,
    AnyEvent,
    CommandFrame,
    CommandResult,
    Envelope,
    EvaluationError,
    EventId,
    PublishedOutcome,
    Rejection,
    Rule,
    RuleName,
    Run,
    RunStatus,
    TenantId,
    WorkspaceId,
)
from reflexr.fastapi.stream import Stream
from reflexr.telemetry import actor_attributes, workspace_attributes
from reflexr.workspace import (
    MAX_COUNT,
    ActionInfo,
    EventTypeInfo,
    RuleStatus,
    Schedule,
    ScheduleStatus,
    Workspace,
    WorkspaceRule,
    Workspaces,
)

ResolveActor = Callable[[HTTPConnection], Awaitable[tuple[TenantId, Actor]]]
"""Authenticates a request or connection: returns its tenant and actor, or raises Unauthorized."""

STATUS_CODES: dict[str, int] = {
    "not_found": 404,
    "invalid_state": 409,
    "validation_failed": 422,
    "depth_exceeded": 422,
    "forbidden": 403,
    "unsupported_protocol": 400,
}
"""The HTTP status for each rejection ``type``."""

REFUSALS: Final = refusals(400, 401, 403, 404, 409, 422)
"""The refused responses every route documents: a malformed request, no or a wrong identity, a
missing thing, a conflict, and a request that does not validate."""


Count = Annotated[int, Query(ge=0, le=MAX_COUNT)]
"""A ``seq`` or a count in a query: as many as storage holds, which the document states."""

PathId = Annotated[str, Path(min_length=1)]
"""An id in a path, which is never empty: ``.../runs/`` would be the list of runs."""


class Unauthorized(Exception):
    """Raise from ``resolve_actor`` to refuse a request (401) or connection (close 4401)."""


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PublishItem(_Body):
    """One event to publish, with an optional id for idempotency."""

    event: AnyEvent
    id: EventId | None = None


class PublishBatch(_Body):
    """Events to publish atomically and in order, optionally joining a causal chain."""

    events: list[PublishItem]
    correlation_id: str | None = None


def reflexr_router(
    workspaces: Workspaces,
    *,
    resolve_actor: ResolveActor,
    hello_timeout: float = 10.0,
    outbox_size: int = 1000,
    stream_recheck: float | None = INTERVAL,
) -> APIRouter:
    """Build the router for publishing, reads, administration and the WebSocket stream.

    Args:
        workspaces: Opens tenant-scoped workspaces, holds the rules and schedules, and carries
            out commands, once per ``command_id``. Its ``authorize`` hook is asked about each
            request, command and read.
        resolve_actor: Authenticates each request and connection.
        hello_timeout: Seconds a new connection has to send ``hello``.
        outbox_size: Frames buffered for a slow connection before it is closed (4429).
        stream_recheck: Seconds between a stream's asking again whether its person may still
            read the workspace: it ends within about that time of their losing the right. More
            than 0; ``None`` turns it off, and the stream then asks only when it opens.

    Raises:
        ValueError: If ``stream_recheck`` is 0 or less.

    Each REST request's span (FastAPI's own, when it is instrumented) and each connection's
    ``reflexr.stream`` span are attributed to the tenant, workspace and actor.
    """
    stream_recheck = checked(stream_recheck)
    router = APIRouter(responses=REFUSALS)

    async def open_workspace(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        """Authenticate a request or connection, and open its workspace if it may use it.

        Raises:
            HTTPException: 401, if ``resolve_actor`` refuses it.
            Forbidden: If the workspaces' ``authorize`` refuses the actor this workspace.
        """
        tenant_id, actor = await _authenticate(connection)
        trace.get_current_span().set_attributes(
            {**workspace_attributes(tenant_id, workspace_id), **actor_attributes(actor)}
        )
        return await workspaces.open(tenant_id, workspace_id, actor=actor)

    async def _authenticate(connection: HTTPConnection) -> tuple[TenantId, Actor]:
        try:
            return await resolve_actor(connection)
        except Unauthorized as error:
            raise HTTPException(status_code=401, detail=str(error) or "unauthorized") from error

    async def workspace_dependency(request: Request, workspace_id: PathId) -> Workspace:
        return await _or_http(open_workspace(request, workspace_id))

    current_workspace = Depends(workspace_dependency)

    @router.post(
        "/workspaces/{workspace_id}/commands",
        responses={
            status: {"model": CommandResult | Refused, "description": "Refused, or rejected"}
            for status in STATUS_CODES.values()
        },
        openapi_extra=carries_frames("command"),
    )
    async def post_command(
        frame: CommandFrame, response: Response, workspace: Workspace = current_workspace
    ) -> CommandResult:
        """Submit one command. The body is the same frame as over the WebSocket."""
        result = await workspaces.execute(workspace, frame.command, command_id=frame.command_id)
        if result.rejection is not None:
            response.status_code = STATUS_CODES.get(str(result.rejection["type"]), 400)
        return result

    @router.post("/workspaces/{workspace_id}/events", openapi_extra=calls("reflexr.publish_event"))
    async def post_events(
        body: PublishItem | PublishBatch, workspace: Workspace = current_workspace
    ) -> list[PublishedOutcome]:
        """Publish one event, or a batch in order: all of them, or none."""
        batch = body if isinstance(body, PublishBatch) else PublishBatch(events=[body])
        published = await _or_http(
            workspace.publish_many(
                [item.event for item in batch.events],
                ids=[item.id for item in batch.events],
                correlation_id=batch.correlation_id,
            )
        )
        return [
            PublishedOutcome(seq=p.envelope.seq, id=p.envelope.id, duplicate=p.duplicate)
            for p in published
        ]

    @router.get("/workspaces/{workspace_id}/events", openapi_extra=calls("reflexr.read_events"))
    async def list_events(
        after_seq: Count = 0,
        before_seq: Count | None = None,
        limit: Count | None = None,
        last: Count | None = None,
        type: Annotated[list[str] | None, Query()] = None,
        workspace: Workspace = current_workspace,
    ) -> list[Envelope]:
        """Return a page of the log, optionally of some event types. ``type`` may repeat.

        The window is ``after_seq < seq < before_seq``. ``limit`` returns its first envelopes,
        ``last`` its last ones, oldest first either way.
        """
        return await _or_http(
            workspace.read(
                after_seq=after_seq, before_seq=before_seq, types=type, limit=limit, last=last
            )
        )

    @router.get("/rules", openapi_extra=calls("reflexr.list_rules"))
    async def list_rules(request: Request) -> list[Rule]:
        """Return the rules registered in code, which every workspace evaluates."""
        tenant_id, actor = await _or_http(_authenticate(request))
        return await _or_http(workspaces.rules_for(tenant_id, actor=actor))

    @router.get("/workspaces/{workspace_id}/rules", openapi_extra=calls("reflexr.rule_status"))
    async def list_rule_status(workspace: Workspace = current_workspace) -> list[RuleStatus]:
        """Return the status of each of the workspace's rules, code rules first.

        A status is the rule's origin, a stored rule's version, whether the rule is enabled,
        and its cursor, lag, generation and dead letters.
        """
        return await _or_http(workspace.rule_statuses())

    @router.get(
        "/workspaces/{workspace_id}/event-types", openapi_extra=calls("reflexr.list_event_types")
    )
    async def list_event_types(workspace: Workspace = current_workspace) -> list[EventTypeInfo]:
        """Return the event types the workspace's rules may watch, ordered by name.

        Each has its namespace, JSON Schema, the publishers reserved to it, and whether only
        runs may publish it.
        """
        return await _or_http(workspace.list_event_types())

    @router.get("/workspaces/{workspace_id}/actions", openapi_extra=calls("reflexr.list_actions"))
    async def list_actions(workspace: Workspace = current_workspace) -> list[ActionInfo]:
        """Return the actions rules may run, ordered by name.

        Each has its kind (function, agent or graph), description, params schema, the events an
        agent may emit, the workspace's rules that run it, and a graph's diagram as Mermaid.
        """
        return await _or_http(workspace.list_actions())

    @router.get("/workspaces/{workspace_id}/rules/{rule}", openapi_extra=calls("reflexr.get_rule"))
    async def get_rule(rule: PathId, workspace: Workspace = current_workspace) -> WorkspaceRule:
        """Return one of the workspace's rules, with a stored rule's version and provenance."""
        return await _or_http(workspace.get_rule(rule))

    @router.get(
        "/workspaces/{workspace_id}/rules/{rule}/history",
        openapi_extra=calls("reflexr.rule_history"),
    )
    async def get_rule_history(
        rule: PathId, workspace: Workspace = current_workspace
    ) -> list[Envelope]:
        """Return a stored rule's versions, oldest first: its install and archive facts.

        An archived rule keeps its history, and a rule never stored has none.
        """
        return await _or_http(workspace.rule_history(rule))

    @router.get("/workspaces/{workspace_id}/runs", openapi_extra=calls("reflexr.list_runs"))
    async def list_runs(
        rule: RuleName | None = None,
        scope_key: str | None = None,
        status: RunStatus | None = None,
        limit: Count | None = None,
        workspace: Workspace = current_workspace,
    ) -> list[Run]:
        """Return runs, newest first."""
        return await _or_http(
            workspace.runs(rule=rule, scope_key=scope_key, status=status, limit=limit)
        )

    @router.get("/workspaces/{workspace_id}/runs/{run_id}", openapi_extra=calls("reflexr.get_run"))
    async def get_run(run_id: PathId, workspace: Workspace = current_workspace) -> Run:
        """Return a run, with its attempts, last error and checkpoint."""
        return await _or_http(workspace.run(run_id))

    @router.get(
        "/workspaces/{workspace_id}/dead-letters", openapi_extra=calls("reflexr.list_dead_letters")
    )
    async def list_dead_letters(
        rule: RuleName | None = None, workspace: Workspace = current_workspace
    ) -> list[EvaluationError]:
        """Return the envelopes rules could not evaluate, oldest first."""
        return await _or_http(workspace.dead_letters(rule=rule))

    @router.get("/schedules", openapi_extra=calls("reflexr.schedule_status"))
    async def list_schedules(request: Request) -> list[Schedule]:
        """Return the registered schedules that tick in the caller's tenant.

        A schedule that targets particular workspaces lists only the tenant's own, so no
        tenant sees another's ids; one that targets none of them is left out.
        """
        tenant_id, actor = await _or_http(_authenticate(request))
        return await _or_http(workspaces.schedules_for(tenant_id, actor=actor))

    @router.get(
        "/workspaces/{workspace_id}/schedules", openapi_extra=calls("reflexr.schedule_status")
    )
    async def list_schedule_status(
        workspace: Workspace = current_workspace,
    ) -> list[ScheduleStatus]:
        """Return when each schedule targeting this workspace last ticked and ticks next."""
        return await _or_http(workspace.schedule_statuses())

    @router.websocket("/workspaces/{workspace_id}/stream")
    async def stream(websocket: WebSocket, workspace_id: WorkspaceId) -> None:
        """The workspace protocol: a resumable subscription to the log, and commands."""
        await Stream(
            websocket,
            workspace_id,
            workspaces=workspaces,
            open_workspace=open_workspace,
            hello_timeout=hello_timeout,
            outbox_size=outbox_size,
            recheck=stream_recheck,
        ).serve()

    return router


async def _or_http[T](awaitable: Awaitable[T]) -> T:
    try:
        return await awaitable
    except Rejection as rejection:
        status = STATUS_CODES.get(rejection.code, 400)
        raise HTTPException(status_code=status, detail=rejection.payload()) from rejection
