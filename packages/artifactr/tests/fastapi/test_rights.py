"""A stream asks again who may read it, and ends within a few seconds of the answer changing.

The checks run every ``watch_recheck`` seconds here, as they run every thirty in a deployment.
"""

import asyncio
import queue
import threading
import time
from collections.abc import AsyncIterator, Iterator
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from starlette.requests import HTTPConnection
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from artifactr.agent import Runner, Session
from artifactr.core import (
    Actor,
    ErrorFrame,
    PeerLeft,
    TenantId,
    UserActor,
    Visibility,
    WorkspaceId,
)
from artifactr.fastapi import Unauthorized, artifactr_router
from artifactr.fastapi.stream import Stream
from artifactr.telemetry import Telemetry
from artifactr.workspace import Access, InMemoryStorage, Workspace, Workspaces
from lattice_core.recheck import Ending
from lattice_core.refusals import Unavailable
from tests.agent.conftest import Script
from tests.artifact_types import Note
from tests.fastapi.conftest import Latch, closing, command, hello

STREAM = "/v1/workspaces/w1/stream"
EVERY = 0.3
SOCKETS: list[WebSocketTestSession] = []
"""The streams a test opened, which are closed as it ends, whether or not it got that far."""
"""Seconds between checks; a failed read is tried again a sixth of that later."""

SECRET = "hun" + "ter2"
"""What an error says, which is never logged; split so that no source line holds it."""


class Rights:
    """Who may read, and what the application's own checks do, as a test changes them."""

    def __init__(self) -> None:
        self.removed: set[str] = set()
        self.token_ended: set[str] = set()
        self.unavailable: set[str] = set()
        self.unnamed: set[str] = set()
        self.unreadable = 0
        """How many reads of the grants store fail, as a store that is restarting does."""
        self.log_unreadable = False
        """Whether the store fails for the right to read the log, and for no other."""
        self.hang: str | None = None
        """What never answers: "open" for every check, or an action's name for that one."""
        self.crash = False
        """Whether the application's check fails with a fault in code, and not an outage."""
        self.said = False
        """Whether the check fails as grantr's does, having said why itself."""
        self.fault = 503
        """The status an identity provider that can't answer says."""
        self.detail = "name the tenant"
        """What a resolver that refuses with 400 says."""
        self.delay = 0.0
        """Seconds each of the application's checks takes."""
        self.no_threads: set[str] = set()
        self.no_log: set[str] = set()
        self.hidden_threads: set[str] = set()
        """The chats Alice may not see, as the hidden hook has them."""

    async def resolve_actor(self, connection: HTTPConnection) -> tuple[TenantId, Actor]:
        user = connection.headers.get("x-user", "alice")
        if user in self.unavailable:
            raise HTTPException(status_code=self.fault, detail="the identity provider is down")
        if user in self.token_ended:
            raise Unauthorized("the access token has expired")
        if user in self.unnamed:
            raise HTTPException(status_code=400, detail=self.detail)
        return "tenant", UserActor(id=user)

    async def hidden(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, actor: Actor
    ) -> Visibility:
        if actor.participant == "user:alice":
            return Visibility(threads=frozenset(self.hidden_threads))
        return Visibility()

    async def authorize(
        self, tenant_id: TenantId, workspace_id: WorkspaceId | None, actor: Actor, access: Access
    ) -> bool:
        user = actor.participant.removeprefix("user:")
        await asyncio.sleep(self.delay)
        if self.hang is not None and (self.hang == "open" or self.hang == access.action):
            await asyncio.sleep(3600)
        if self.crash:
            raise TypeError(SECRET)
        if self.said:
            raise Unavailable("said already")
        if self.log_unreadable and access.action == "artifactr:read_events":
            raise ConnectionError("the grants store is restarting")
        if self.unreadable and user == "alice":
            self.unreadable -= 1
            raise ConnectionError("the grants store is restarting")
        if access.action == "artifactr:read_threads" and user in self.no_threads:
            return False
        if access.action == "artifactr:read_events" and user in self.no_log:
            return False
        return user not in self.removed


class Recording(Workspaces):
    """Workspaces that keep each handle they open, the connection's own first."""

    def __init__(self, *args: Any, **options: Any) -> None:
        super().__init__(*args, **options)
        self.opened: list[Workspace] = []

    async def open(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, *, actor: Actor
    ) -> Workspace:
        handle = await super().open(tenant_id, workspace_id, actor=actor)
        self.opened.append(handle)
        return handle


@pytest.fixture
def rights() -> Rights:
    return Rights()


def build(rights: Rights, *, recheck: float | None = EVERY) -> tuple[FastAPI, Recording]:
    agent: Agent[Session[Latch], Any] = Agent(Script().model, deps_type=Session[Latch])
    workspaces = Recording(
        InMemoryStorage(), types=[Note], authorize=rights.authorize, hidden=rights.hidden
    )
    runner = Runner(agent, app=Latch())
    app = closing(runner)
    router = artifactr_router(
        workspaces, runner, resolve_actor=rights.resolve_actor, stream_recheck=recheck
    )
    app.include_router(router, prefix="/v1")
    return app, workspaces


def make(client: TestClient, command_id: str, artifact_id: str) -> None:
    body = command(
        command_id, type="create_artifact", artifact_id=artifact_id, kind="note", data={}
    )
    assert client.post(
        "/v1/workspaces/w1/commands", json=body, headers={"x-user": "bob"}
    ).is_success


def closed() -> None:
    """Close the streams a test left open."""
    while SOCKETS:
        SOCKETS.pop().__exit__(None, None, None)


def live(client: TestClient, user: str = "alice", **options: Any) -> WebSocketTestSession:
    ws = client.websocket_connect(STREAM, headers={"x-user": user})
    ws.__enter__()
    SOCKETS.append(ws)
    ws.send_json(hello(from_head=True, **options))
    while ws.receive_json()["type"] != "replay_complete":
        pass
    return ws


def ends(ws: WebSocketTestSession, within: float = 5.0) -> tuple[int, list[dict[str, Any]]]:
    """The close code the stream ends with, and the frames that came before it.

    A stream that never ends fails here, in ``within`` seconds, and does not hang the run: the
    frames are read by a thread that is left behind.
    """
    heard: queue.Queue[dict[str, Any] | int] = queue.Queue()

    def listen() -> None:
        while True:
            try:
                heard.put(ws.receive_json())
            except WebSocketDisconnect as closed:
                heard.put(closed.code)
                return

    threading.Thread(target=listen, daemon=True).start()
    frames: list[dict[str, Any]] = []
    deadline = time.monotonic() + within
    while (left := deadline - time.monotonic()) > 0:
        try:
            item = heard.get(timeout=left)
        except queue.Empty:
            break
        if isinstance(item, int):
            return item, frames
        frames.append(item)
    raise AssertionError("the stream did not end")


@pytest.fixture
def served(rights: Rights) -> Iterator[tuple[TestClient, Recording]]:
    app, workspaces = build(rights)
    with TestClient(app) as client:
        try:
            yield client, workspaces
        finally:
            closed()


def test_a_member_removed_is_sent_nothing_more_and_the_stream_ends(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    make(client, "c1", "n1")
    assert alice.receive_json()["event"]["type"] == "artifact_created"
    rights.removed.add("alice")
    removed_at = time.monotonic()
    code, after = ends(alice)
    assert code == 4403
    assert time.monotonic() - removed_at < 3 * EVERY, "within the interval, with its spread"
    assert after == [], "nothing was sent between the loss and the close"


def test_what_is_made_after_the_loss_and_before_the_close_is_never_sent(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    rights.removed.add("alice")
    for number in range(20):
        make(client, f"c{number}", f"n{number}")
        time.sleep(0.02)
    code, frames = ends(alice)
    seen = [frame for frame in frames if frame["type"] == "event"]
    assert code == 4403
    assert len(seen) < 20, "the stream ended before it was sent everything"


def test_a_stream_whose_token_has_ended_is_closed_as_one_nobody_knows(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    rights.token_ended.add("alice")
    assert ends(alice)[0] == 4401


def test_an_answer_that_is_neither_yes_nor_no_ends_it_as_the_resolver_said(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    rights.unnamed.add("alice")
    assert ends(alice)[0] == 4400


@pytest.mark.parametrize("status", [408, 429, 500, 503])
def test_an_answer_that_could_not_be_had_is_not_a_right_that_is_gone(
    served: tuple[TestClient, Recording], rights: Rights, status: int
) -> None:
    client, _ = served
    alice = live(client)
    rights.fault = status
    rights.unavailable.add("alice")
    assert ends(alice)[0] == 1013, "tried again three times, and not 4503 at once"


def test_a_store_that_blinks_does_not_end_a_stream(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    rights.unreadable = 2
    time.sleep(4 * EVERY)
    assert rights.unreadable == 0, "both reads failed, and were tried again"
    make(client, "c1", "n1")
    assert alice.receive_json()["event"]["type"] == "artifact_created", "it is still served"


def test_a_store_that_stays_down_ends_it_with_a_code_a_client_comes_back_from(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    rights.unreadable = 1000
    assert ends(alice)[0] == 1013


def test_the_right_to_read_the_log_is_asked_too_and_not_only_the_right_to_open(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    rights.no_log.add("alice")
    assert ends(alice)[0] == 4403


def test_the_right_to_each_chat_followed_is_asked_too(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client, threads=["t1"])
    rights.no_threads.add("alice")
    assert ends(alice)[0] == 4403


def chat(client: TestClient, command_id: str, thread_id: str) -> None:
    body = command(command_id, type="create_thread", thread_id=thread_id)
    assert client.post(
        "/v1/workspaces/w1/commands", json=body, headers={"x-user": "bob"}
    ).is_success


def say(client: TestClient, command_id: str, thread_id: str) -> None:
    body = command(command_id, type="post_message", thread_id=thread_id, content="hi")
    assert client.post(
        "/v1/workspaces/w1/commands", json=body, headers={"x-user": "bob"}
    ).is_success


def types(frames: list[dict[str, Any]]) -> list[str]:
    return [frame["event"]["type"] for frame in frames if frame["type"] == "event"]


@pytest.mark.timeout(15)
def test_a_chat_that_was_there_to_read_and_is_hidden_is_no_longer_followed(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    chat(client, "c1", "t1")
    alice = live(client, threads=["t1"])
    time.sleep(3 * EVERY)
    rights.hidden_threads.add("t1")
    time.sleep(3 * EVERY)
    say(client, "c2", "t1")
    make(client, "c3", "n1")
    seen = []
    while "artifact_created" not in seen:
        seen += types([alice.receive_json()])
    assert "message_posted" not in seen, "the chat is hidden, and what is said in it is not sent"


@pytest.mark.timeout(15)
def test_a_chat_that_is_not_made_yet_is_still_followed_once_it_is(
    served: tuple[TestClient, Recording],
) -> None:
    client, _ = served
    alice = live(client, threads=["later"])
    time.sleep(3 * EVERY)
    chat(client, "c1", "later")
    say(client, "c2", "later")
    seen = []
    while "message_posted" not in seen:
        seen += types([alice.receive_json()])


def test_the_handle_a_recheck_opens_reads_as_the_first_did(
    served: tuple[TestClient, Recording],
) -> None:
    client, workspaces = served
    live(client)
    time.sleep(3 * EVERY)
    mine = [handle for handle in workspaces.opened if handle.actor == UserActor(id="alice")]
    assert len(mine) >= 2, "it was asked again"
    assert {handle.reader for handle in mine} == {mine[0].reader}


def speak(ws: WebSocketTestSession) -> None:
    ws.send_json(hello(from_head=True))
    ws.receive_json()


def refused(client: TestClient, **headers: str) -> WebSocketDisconnect:
    """The close a connection gets that is refused at once, with its code and reason."""
    ws = client.websocket_connect(STREAM, headers={"x-user": "alice", **headers})
    ws.__enter__()
    SOCKETS.append(ws)
    with pytest.raises(WebSocketDisconnect) as closed_at_once:
        speak(ws)
    return closed_at_once.value


def test_a_store_that_cannot_be_read_as_it_opens_is_closed_to_try_again_with_one_line_in_the_log(
    served: tuple[TestClient, Recording], rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = served
    rights.unreadable = 1000
    with caplog.at_level("DEBUG", logger="artifactr.fastapi"):
        gone = refused(client)
    assert (gone.code, gone.reason) == (1013, "who may read this could not be read; try again")
    lines = [r for r in caplog.records if r.name == "artifactr.fastapi"]
    assert [(r.levelname, r.exc_info) for r in lines] == [("WARNING", None)]
    assert "ConnectionError" in lines[0].getMessage()


def test_a_fault_in_code_as_it_opens_is_closed_to_try_again_and_logged_with_its_traceback(
    served: tuple[TestClient, Recording], rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = served
    rights.crash = True
    with caplog.at_level("DEBUG", logger="artifactr.fastapi"):
        gone = refused(client)
    assert gone.code == 1013
    [line] = [r for r in caplog.records if r.name == "artifactr.fastapi"]
    assert line.levelname == "ERROR"
    assert "TypeError" in line.getMessage()
    assert SECRET not in caplog.text, "what the error said is not logged"


def test_what_was_said_by_whoever_raised_it_is_not_logged_twice_as_it_opens(
    served: tuple[TestClient, Recording], rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = served
    rights.said = True
    with caplog.at_level("DEBUG", logger="artifactr.fastapi"):
        assert refused(client).code == 1013
    assert [r for r in caplog.records if r.name == "artifactr.fastapi"] == []


def test_a_fault_in_a_check_is_logged_with_its_traceback_each_time_and_ends_it_to_try_again(
    served: tuple[TestClient, Recording], rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = served
    alice = live(client)
    with caplog.at_level("DEBUG", logger="lattice_core.recheck"):
        rights.crash = True
        assert ends(alice)[0] == 1013
    assert [r.levelname for r in caplog.records] == ["ERROR", "ERROR", "ERROR", "WARNING"]
    assert SECRET not in caplog.text


def test_a_stream_without_a_recheck_starts_no_guard(
    rights: Rights, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[int] = []

    async def guard(self: Stream) -> None:
        started.append(1)

    monkeypatch.setattr(Stream, "_guard", guard)
    for every, count in ((None, 0), (EVERY, 1)):
        started.clear()
        app, _ = build(rights, recheck=every)
        with TestClient(app) as client:
            try:
                live(client)
                assert len(started) == count
            finally:
                closed()


def test_an_identity_provider_that_cannot_answer_as_it_opens_is_closed_to_try_again(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    rights.unavailable.add("alice")
    assert refused(client).code == 1013


def test_a_store_that_cannot_be_read_for_the_first_frames_is_closed_to_try_again(
    served: tuple[TestClient, Recording], rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = served
    rights.log_unreadable = True
    with caplog.at_level("DEBUG", logger="artifactr.fastapi"):
        gone = refused(client)
    assert gone.code == 1013
    assert [r.exc_info for r in caplog.records if r.name == "artifactr.fastapi"] == [None]


@pytest.mark.parametrize("name", ["u" * 300, "ü" * 100, "x"])
def test_a_reason_that_would_not_fit_a_close_frame_is_cut_and_keeps_its_code(
    served: tuple[TestClient, Recording], rights: Rights, name: str
) -> None:
    client, _ = served
    rights.detail = f"{name} isn't a member of acme"
    rights.unnamed.add("alice")
    gone = refused(client)
    assert gone.code == 4400
    assert len(gone.reason.encode()) <= 123
    assert rights.detail.startswith(gone.reason)


def test_a_reason_that_would_not_fit_ends_a_live_stream_with_its_code_too(
    served: tuple[TestClient, Recording], rights: Rights
) -> None:
    client, _ = served
    alice = live(client)
    rights.detail = "ü" * 100
    rights.unnamed.add("alice")
    code, _ = ends(alice)
    assert code == 4400


def test_a_recheck_that_is_not_more_than_nothing_is_refused_where_the_router_is_made(
    rights: Rights,
) -> None:
    for every in (0.0, -1.0, float("nan")):
        with pytest.raises(ValueError, match="more than 0 seconds"):
            build(rights, recheck=every)


def test_a_stream_without_a_recheck_asks_only_as_it_opens(rights: Rights) -> None:
    app, _ = build(rights, recheck=None)
    with TestClient(app) as client:
        try:
            alice = live(client)
            rights.removed.add("alice")
            time.sleep(1.0)
            make(client, "c1", "n1")
            assert alice.receive_json()["event"]["type"] == "artifact_created"
        finally:
            closed()


def test_a_short_interval_does_not_make_every_check_time_out(rights: Rights) -> None:
    rights.delay = 0.05
    app, _ = build(rights, recheck=0.05)
    with TestClient(app) as client:
        try:
            alice = live(client)
            time.sleep(1.0)
            make(client, "c1", "n1")
            assert alice.receive_json()["event"]["type"] == "artifact_created"
        finally:
            closed()


class Mute:
    """A connection that records what is sent to it, and how it is closed."""

    def __init__(self) -> None:
        self.scope: dict[str, Any] = {}
        self.sent: list[str] = []
        self.closed: list[tuple[int, str]] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(text)

    async def close(self, code: int, reason: str) -> None:
        self.closed.append((code, reason))


async def test_what_waits_in_the_outbox_is_dropped_and_nothing_is_queued_after_the_loss() -> None:
    socket = Mute()

    async def never(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        raise AssertionError("nothing is opened")

    stream = Stream(
        cast(WebSocket, socket),
        "w1",
        open_workspace=never,
        runner=cast(Runner[Any], None),
        hello_timeout=1.0,
        outbox_size=10,
        telemetry=Telemetry(),
    )
    stream._put(ErrorFrame(message="one"))
    stream._put(ErrorFrame(message="two"))
    await stream._lose(Ending(4403, "no longer a member"))
    stream._put(ErrorFrame(message="three"))
    await stream._put_waiting(ErrorFrame(message="four"))
    assert socket.closed == [(4403, "no longer a member")]
    assert socket.sent == []
    assert stream._outbox.empty()


async def test_a_frame_that_reaches_the_writer_after_the_loss_is_not_sent() -> None:
    socket = Mute()

    async def never(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        raise AssertionError("nothing is opened")

    stream = Stream(
        cast(WebSocket, socket),
        "w1",
        open_workspace=never,
        runner=cast(Runner[Any], None),
        hello_timeout=1.0,
        outbox_size=10,
        telemetry=Telemetry(),
    )
    stream._outbox.put_nowait("a frame already queued")
    stream._ended = True
    await stream._write()
    assert socket.sent == []


class Quiet:
    """A runner whose one run says one thing."""

    async def watch(self, run_id: str) -> AsyncIterator[Any]:
        yield SimpleNamespace(event=None)


async def test_the_live_frames_of_a_chat_no_longer_followed_are_not_sent() -> None:
    socket = Mute()

    async def never(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        raise AssertionError("nothing is opened")

    stream = Stream(
        cast(WebSocket, socket),
        "w1",
        open_workspace=never,
        runner=cast(Runner[Any], Quiet()),
        hello_timeout=1.0,
        outbox_size=10,
        telemetry=Telemetry(),
    )
    stream._followed = set()
    stream._watch(cast(Workspace, None), "r1", "t1")
    await asyncio.gather(*stream._tasks)
    assert stream._outbox.empty()


async def test_what_a_peer_does_after_the_loss_is_told_to_no_one() -> None:
    socket = Mute()

    async def never(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        raise AssertionError("nothing is opened")

    stream = Stream(
        cast(WebSocket, socket),
        "w1",
        open_workspace=never,
        runner=cast(Runner[Any], None),
        hello_timeout=1.0,
        outbox_size=10,
        telemetry=Telemetry(),
    )
    await stream._lose(Ending(4403, "no longer a member"))
    stream._told(PeerLeft(artifact_id="a1", peer="p1"))
    assert stream._outbox.empty()


async def test_the_loss_drops_the_peers_frames_and_stops_the_tasks_but_the_writer() -> None:
    socket = Mute()

    async def never(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        raise AssertionError("nothing is opened")

    stream = Stream(
        cast(WebSocket, socket),
        "w1",
        open_workspace=never,
        runner=cast(Runner[Any], None),
        hello_timeout=1.0,
        outbox_size=10,
        telemetry=Telemetry(),
    )
    other = asyncio.create_task(asyncio.sleep(60))
    writer = asyncio.create_task(asyncio.sleep(60))
    stream._tasks.update({other, writer})
    stream._writer = writer
    stream._peers[("p1", "a1")] = "a frame to send"
    await stream._lose(Ending(4403, "no longer a member"))
    await asyncio.sleep(0)
    assert stream._peers == {}
    assert other.cancelled(), "what ran for the connection stops"
    assert not writer.done(), "the writer is the one that goes on, sending what it already has"
    writer.cancel()


@pytest.mark.parametrize("hang", ["open", "artifactr:read_events"])
def test_a_store_that_never_answers_as_it_opens_ends_with_a_code_to_try_again_and_one_line(
    served: tuple[TestClient, Recording],
    rights: Rights,
    hang: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, _ = served
    rights.hang = hang
    started = time.monotonic()
    with caplog.at_level("DEBUG", logger="artifactr.fastapi"):
        gone = refused(client)
    assert gone.code == 1013
    assert time.monotonic() - started < 5, "within what a check may take, and not left hanging"
    [line] = [r for r in caplog.records if r.name == "artifactr.fastapi"]
    assert (line.levelname, "TimeoutError" in line.getMessage()) == ("WARNING", True)
