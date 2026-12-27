"""One WebSocket connection speaking the workspace protocol."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Collection, Coroutine
from typing import Any, cast

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from opentelemetry.trace import SpanKind
from pydantic import BaseModel, ValidationError
from starlette.requests import HTTPConnection

from lattice_core.outage import log_failure
from lattice_core.recheck import (
    INTERVAL,
    TRY_AGAIN,
    TRY_AGAIN_REASON,
    Ending,
    Lost,
    fit,
    is_unreadable,
    retry_after,
    time_for,
    until_lost,
)
from reflexr.core import (
    PROTOCOL,
    CommandFrame,
    ErrorFrame,
    EventFrame,
    Forbidden,
    Hello,
    ReplayComplete,
    UnsupportedProtocol,
    ValidationFailed,
    Welcome,
    WorkspaceId,
    resume,
)
from reflexr.telemetry import Metric
from reflexr.telemetry.attributes import CLOSE_CODE, TENANT_ID, WORKSPACE_ID
from reflexr.telemetry.metrics import STREAM_CONNECTIONS, STREAM_DISCONNECTS
from reflexr.workspace import Workspace, Workspaces

logger = logging.getLogger("reflexr.fastapi")


def command_id_of(raw: str) -> str | None:
    """Read the id of the command in a frame that could not be understood, if it has one.

    The client then knows which of its commands the server's error is of, and need not treat
    every command it has sent as unsure.
    """
    try:
        frame: object = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(frame, dict):
        return None
    found = cast("dict[str, object]", frame).get("command_id")
    return found if isinstance(found, str) else None


OpenWorkspace = Callable[[HTTPConnection, WorkspaceId], Awaitable[Workspace]]


class Stream:
    """Serves one connection: handshake, replay then live events, and commands.

    One task reads frames; commands run as their own tasks, so a slow command never delays the
    others. Every outgoing frame goes through one bounded outbox and one writer; a client too
    slow to keep up is disconnected (4429) rather than holding events back.

    The connection is traced as a ``reflexr.stream`` span, and counted in
    ``reflexr.stream.connections`` while it is open and ``reflexr.stream.disconnects``, by close
    code, when it ends.

    Args:
        websocket: The connection.
        workspace_id: The workspace it follows.
        workspaces: Carries out its commands, once per ``command_id``, and records its
            telemetry.
        open_workspace: Authenticates the connection and opens its workspace.
        hello_timeout: Seconds the client has to send ``hello``.
        outbox_size: Frames buffered for the client before it is closed (4429).
    """

    def __init__(
        self,
        websocket: WebSocket,
        workspace_id: WorkspaceId,
        *,
        workspaces: Workspaces,
        open_workspace: OpenWorkspace,
        hello_timeout: float,
        outbox_size: int,
        recheck: float | None = INTERVAL,
    ) -> None:
        self._ws = websocket
        self._workspace_id = workspace_id
        self._workspaces = workspaces
        self._open_workspace = open_workspace
        self._hello_timeout = hello_timeout
        self._outbox: asyncio.Queue[str] = asyncio.Queue(maxsize=outbox_size)
        self._overflowed = False
        self._ended = False
        """Set once the right to read is lost: nothing more goes into the outbox."""
        self._writer: asyncio.Task[None] | None = None
        self._recheck = recheck
        self._tasks: set[asyncio.Task[None]] = set()
        self._telemetry = workspaces.telemetry
        self._tenant_id = ""
        self._close_code: int | None = None
        self._connected = False

    async def serve(self) -> None:
        """Run the connection until the client leaves."""
        with self._telemetry.tracer.start_as_current_span(
            "reflexr.stream", kind=SpanKind.SERVER, attributes={WORKSPACE_ID: self._workspace_id}
        ) as span:
            offered = self._ws.scope.get("subprotocols", [])
            await self._ws.accept(subprotocol=PROTOCOL if PROTOCOL in offered else None)
            try:
                await self._session()
            except WebSocketDisconnect as disconnect:
                self._close_code = self._close_code or disconnect.code
            finally:
                # Recorded before anything is awaited, in case the server cancels this task.
                if self._connected:
                    self._record(STREAM_CONNECTIONS, -1)
                # 1011: the server ended the connection with an error it did not handle.
                code = str(self._close_code or 1011)
                span.set_attributes({TENANT_ID: self._tenant_id, CLOSE_CODE: code})
                self._record(STREAM_DISCONNECTS, 1, {CLOSE_CODE: code})
                for task in self._tasks:
                    task.cancel()
                await asyncio.gather(*self._tasks, return_exceptions=True)

    def _record(self, metric: Metric, value: int, attributes: dict[str, str] | None = None) -> None:
        self._telemetry.record(
            metric,
            value,
            tenant_id=self._tenant_id,
            workspace_id=self._workspace_id,
            attributes=attributes,
        )

    async def _close(self, code: int, reason: str) -> None:
        self._close_code = self._close_code or code
        await self._ws.close(code=code, reason=fit(reason))

    def _opening(self) -> float:
        """Seconds the first reads of who may read may take: what a check may take."""
        return time_for(self._recheck or INTERVAL)

    async def _try_again(self, why: BaseException) -> None:
        """Close for what could not be read just now, and log why, once."""
        if isinstance(why, HTTPException):
            logger.warning("who may read this could not be read: HTTP %d", why.status_code)
        else:
            log_failure(logger, "who may read this could not be read", why)
        await self._close(TRY_AGAIN, TRY_AGAIN_REASON)

    async def _session(self) -> None:
        try:
            async with asyncio.timeout(self._opening()):
                workspace = await self._open_workspace(self._ws, self._workspace_id)
        except HTTPException as refused:  # by the resolver: 4401 unauthenticated, 4400, 4403
            if is_unreadable(refused.status_code):
                await self._try_again(refused)
            else:
                await self._close(4000 + refused.status_code, str(refused.detail))
            return
        except Forbidden as refused:
            await self._close(4403, refused.message)
            return
        except Exception as unread:  # the grants, or the store they read, can't answer just now
            await self._try_again(unread)
            return
        self._tenant_id = workspace.tenant_id
        hello = await self._hello()
        if hello is None:
            return
        try:
            async with asyncio.timeout(self._opening()):
                head = await workspace.head_seq()
                plan = resume(hello, head_seq=head)
        except Forbidden as refused:  # it may not read the log
            await self._close(4403, refused.message)
            return
        except (UnsupportedProtocol, ValidationFailed) as refused:
            await self._close(4400, refused.message)
            return
        except Exception as unread:  # the store can't be read just now
            await self._try_again(unread)
            return
        self._put(Welcome(workspace_id=workspace.workspace_id, head_seq=head, reset=plan.reset))
        self._connected = True
        self._record(STREAM_CONNECTIONS, 1)
        self._writer = self._spawn(self._write())
        if self._recheck is not None:
            self._spawn(self._guard())
        self._spawn(self._follow(workspace, plan.replay_after, head, hello.types))
        await self._read(workspace)

    async def _hello(self) -> Hello | None:
        try:
            raw = await asyncio.wait_for(self._ws.receive_text(), self._hello_timeout)
        except TimeoutError:
            await self._close(4408, "hello was not received in time")
            return None
        try:
            return Hello.model_validate_json(raw)
        except ValidationError:
            await self._close(4400, "the first frame must be hello")
            return None

    async def _follow(
        self, workspace: Workspace, after: int, head: int, types: Collection[str] | None
    ) -> None:
        replaying = after < head
        if not replaying:
            self._put(ReplayComplete(up_to_seq=head))
        # Follow the whole log and filter here, so the end of replay is seen even when the
        # last replayed events are of types this client does not receive.
        async for envelope in workspace.subscribe(after_seq=after):
            if types is None or envelope.event_type in types:
                self._put(EventFrame(**dict(envelope)))
            if replaying and envelope.seq >= head:
                self._put(ReplayComplete(up_to_seq=head))
                replaying = False

    async def _read(self, workspace: Workspace) -> None:
        while True:
            raw = await self._ws.receive_text()
            try:
                frame = CommandFrame.model_validate_json(raw)
            except ValidationError as error:
                first = error.errors(include_url=False)[0]
                self._put(
                    ErrorFrame(
                        message=f"not a command frame: {first['msg']}",
                        command_id=command_id_of(raw),
                    )
                )
                continue
            self._spawn(self._handle(workspace, frame))

    async def _handle(self, workspace: Workspace, frame: CommandFrame) -> None:
        try:
            result = await self._workspaces.execute(
                workspace, frame.command, command_id=frame.command_id
            )
            self._put(result)
        except Exception:
            logger.exception("command %s failed", frame.command_id)
            self._put(
                ErrorFrame(
                    message=f"command {frame.command_id} failed on the server",
                    command_id=frame.command_id,
                )
            )

    def _put(self, frame: BaseModel) -> None:
        if self._ended:
            return
        try:
            self._outbox.put_nowait(frame.model_dump_json())
        except asyncio.QueueFull:
            self._overflowed = True

    async def _write(self) -> None:
        while True:
            text = await self._outbox.get()
            if self._ended:
                return
            if self._overflowed:
                await self._close(4429, "the client is not keeping up")
                return
            await self._ws.send_text(text)

    def _spawn(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _guard(self) -> None:
        """Ask again, on a timetable, whether this person may still read what the stream carries.

        It ends the connection within about :data:`~lattice_core.recheck.INTERVAL` seconds of the
        right being lost: at once for one that is gone (4401 or 4403), and for one that cannot be
        read, only after a few tries in a row (1013, which a client answers by connecting again).
        """
        interval = self._recheck or INTERVAL
        ending = await until_lost(
            self._may_still_read,
            interval=interval,
            retry=retry_after(interval),
            may_take=time_for(interval),
        )
        await self._lose(ending)

    async def _may_still_read(self) -> None:
        """Open the workspace again, as the connection did, and read the log's head.

        The same function opens it, from the same connection, so who is asking is asked again. It
        is used to ask, and for nothing else.

        Raises:
            Lost: If who is asking is no longer known (4401), or they may not read (4403).
        """
        try:
            fresh = await self._open_workspace(self._ws, self._workspace_id)
            await fresh.head_seq()
        except HTTPException as refused:
            if is_unreadable(refused.status_code):
                # The answer could not be had now, which is not an answer: tried again.
                raise OSError(
                    f"who is asking could not be read: {refused.status_code}"
                ) from refused
            raise Lost(4000 + refused.status_code, str(refused.detail)) from refused
        except Forbidden as refused:
            raise Lost(4403, refused.message) from refused

    async def _lose(self, ending: Ending) -> None:
        """End the connection for a right lost: nothing more is queued, what waits is dropped."""
        self._ended = True
        while not self._outbox.empty():
            self._outbox.get_nowait()
        for task in self._tasks:
            if task is not self._writer and task is not asyncio.current_task():
                task.cancel()
        await self._close(ending.code, ending.message)
