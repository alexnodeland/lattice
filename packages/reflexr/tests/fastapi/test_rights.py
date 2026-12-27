"""A stream asks again who may read it, and ends within a few seconds of the answer changing.

The checks run every ``stream_recheck`` seconds here, as they run every thirty in a deployment.
"""

import asyncio
import queue
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

import pytest
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.testclient import TestClient
from starlette.requests import HTTPConnection
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from lattice_core.recheck import Ending
from lattice_core.refusals import Unavailable
from reflexr import Actor, UserActor
from reflexr.core import ErrorFrame, TenantId, WorkspaceId
from reflexr.fastapi import Unauthorized, reflexr_router
from reflexr.fastapi.stream import Stream
from reflexr.workspace import Access, InMemoryStorage, Workspace, Workspaces
from tests.event_types import Deploy, ServiceError

STREAM = "/v1/workspaces/prod/stream"
EVERY = 0.3
SOCKETS: list[WebSocketTestSession] = []
"""The streams a test opened, which are closed as it ends, whether or not it got that far."""
DEPLOY = {"type": "app:deploy.finished", "service": "auth"}

SECRET = "hun" + "ter2"
"""What an error says, which is never logged; split so that no source line holds it."""


class Rights:
    """Who may read, as a test changes it."""

    def __init__(self) -> None:
        self.removed: set[str] = set()
        self.token_ended: set[str] = set()
        self.unavailable: set[str] = set()
        self.no_log: set[str] = set()
        self.unreadable = 0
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
        self.delay = 0.0
        """Seconds each of the application's checks takes."""
        self.refuse = ""
        """What a resolver that refuses with 400 says; none if empty."""

    async def resolve_actor(self, connection: HTTPConnection) -> tuple[TenantId, Actor]:
        user = connection.headers.get("x-user", "ada")
        if user in self.unavailable:
            raise HTTPException(status_code=self.fault, detail="the identity provider is down")
        if self.refuse and user == "ada":
            raise HTTPException(status_code=400, detail=self.refuse)
        if user in self.token_ended:
            raise Unauthorized("the access token has expired")
        return "acme", UserActor(id=user)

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
        if self.log_unreadable and access.action == "reflexr:read_events":
            raise ConnectionError("the grants store is restarting")
        if self.unreadable and user == "ada":
            self.unreadable -= 1
            raise ConnectionError("the grants store is restarting")
        if access.action == "reflexr:read_events" and user in self.no_log:
            return False
        return user not in self.removed


@pytest.fixture
def rights() -> Rights:
    return Rights()


@contextmanager
def served(rights: Rights, recheck: float | None = EVERY) -> Iterator[TestClient]:
    workspaces = Workspaces(
        InMemoryStorage(), events=[ServiceError, Deploy], authorize=rights.authorize
    )
    app = FastAPI()
    router = reflexr_router(workspaces, resolve_actor=rights.resolve_actor, stream_recheck=recheck)
    app.include_router(router, prefix="/v1")
    with TestClient(app) as client:
        try:
            yield client
        finally:
            closed()


@pytest.fixture
def client(rights: Rights) -> Iterator[TestClient]:
    with served(rights) as client:
        yield client


def closed() -> None:
    """Close the streams a test left open."""
    while SOCKETS:
        SOCKETS.pop().__exit__(None, None, None)


def live(client: TestClient, user: str = "ada") -> WebSocketTestSession:
    ws = client.websocket_connect(STREAM, headers={"x-user": user})
    ws.__enter__()
    SOCKETS.append(ws)
    ws.send_json({"type": "hello", "protocol": "reflexr.v1", "from_head": True})
    while ws.receive_json()["type"] != "replay_complete":
        pass
    return ws


def publish(client: TestClient) -> None:
    client.post("/v1/workspaces/prod/events", json={"event": DEPLOY}, headers={"x-user": "bob"})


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


def test_a_member_removed_is_sent_nothing_more_and_the_stream_ends(
    client: TestClient, rights: Rights
) -> None:
    ada = live(client)
    publish(client)
    assert ada.receive_json()["type"] == "event"
    rights.removed.add("ada")
    removed_at = time.monotonic()
    code, after = ends(ada)
    assert code == 4403
    assert time.monotonic() - removed_at < 3 * EVERY
    assert after == []


def test_a_stream_whose_token_has_ended_is_closed_as_one_nobody_knows(
    client: TestClient, rights: Rights
) -> None:
    ada = live(client)
    rights.token_ended.add("ada")
    assert ends(ada)[0] == 4401


@pytest.mark.parametrize("status", [408, 429, 500, 503])
def test_an_answer_that_could_not_be_had_is_not_a_right_that_is_gone(
    client: TestClient, rights: Rights, status: int
) -> None:
    ada = live(client)
    rights.fault = status
    rights.unavailable.add("ada")
    assert ends(ada)[0] == 1013, "tried again three times, and not 4503 at once"


def test_the_right_to_read_the_log_is_asked_too_and_not_only_the_right_to_open(
    client: TestClient, rights: Rights
) -> None:
    ada = live(client)
    rights.no_log.add("ada")
    assert ends(ada)[0] == 4403


def test_a_store_that_blinks_does_not_end_a_stream_and_one_that_stays_down_does(
    client: TestClient, rights: Rights
) -> None:
    ada = live(client)
    rights.unreadable = 2
    time.sleep(4 * EVERY)
    assert rights.unreadable == 0
    publish(client)
    assert ada.receive_json()["type"] == "event"
    rights.unreadable = 1000
    assert ends(ada)[0] == 1013


def speak(ws: WebSocketTestSession) -> None:
    ws.send_json({"type": "hello", "protocol": "reflexr.v1", "from_head": True})
    ws.receive_json()


def refused(client: TestClient) -> WebSocketDisconnect:
    """The close a connection gets that is refused at once, with its code and reason."""
    ws = client.websocket_connect(STREAM, headers={"x-user": "ada"})
    ws.__enter__()
    SOCKETS.append(ws)
    with pytest.raises(WebSocketDisconnect) as closed_at_once:
        speak(ws)
    return closed_at_once.value


def test_a_store_that_cannot_be_read_as_it_opens_is_closed_to_try_again_with_one_line_in_the_log(
    client: TestClient, rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    rights.unreadable = 1000
    with caplog.at_level("DEBUG", logger="reflexr.fastapi"):
        gone = refused(client)
    assert (gone.code, gone.reason) == (1013, "who may read this could not be read; try again")
    lines = [r for r in caplog.records if r.name == "reflexr.fastapi"]
    assert [(r.levelname, r.exc_info) for r in lines] == [("WARNING", None)]
    assert "ConnectionError" in lines[0].getMessage()


def test_a_fault_in_code_as_it_opens_is_closed_to_try_again_and_logged_with_its_traceback(
    client: TestClient, rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    rights.crash = True
    with caplog.at_level("DEBUG", logger="reflexr.fastapi"):
        gone = refused(client)
    assert gone.code == 1013
    [line] = [r for r in caplog.records if r.name == "reflexr.fastapi"]
    assert line.levelname == "ERROR"
    assert "TypeError" in line.getMessage()
    assert SECRET not in caplog.text, "what the error said is not logged"


def test_what_was_said_by_whoever_raised_it_is_not_logged_twice_as_it_opens(
    client: TestClient, rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    rights.said = True
    with caplog.at_level("DEBUG", logger="reflexr.fastapi"):
        assert refused(client).code == 1013
    assert [r for r in caplog.records if r.name == "reflexr.fastapi"] == []


def test_a_fault_in_a_check_is_logged_with_its_traceback_each_time_and_ends_it_to_try_again(
    client: TestClient, rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    ada = live(client)
    with caplog.at_level("DEBUG", logger="lattice_core.recheck"):
        rights.crash = True
        assert ends(ada)[0] == 1013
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
        with served(rights, every) as client:
            live(client)
            assert len(started) == count


def test_an_identity_provider_that_cannot_answer_as_it_opens_is_closed_to_try_again(
    client: TestClient, rights: Rights
) -> None:
    rights.unavailable.add("ada")
    assert refused(client).code == 1013


def test_a_store_that_cannot_be_read_for_the_first_frames_is_closed_to_try_again(
    client: TestClient, rights: Rights, caplog: pytest.LogCaptureFixture
) -> None:
    rights.log_unreadable = True
    with caplog.at_level("DEBUG", logger="reflexr.fastapi"):
        gone = refused(client)
    assert gone.code == 1013
    assert [r.exc_info for r in caplog.records if r.name == "reflexr.fastapi"] == [None]


@pytest.mark.parametrize("name", ["u" * 300, "ü" * 100, "x"])
def test_a_reason_that_would_not_fit_a_close_frame_is_cut_and_keeps_its_code(
    client: TestClient, rights: Rights, name: str
) -> None:
    rights.refuse = f"{name} isn't a member of acme"
    gone = refused(client)
    assert gone.code == 4400
    assert len(gone.reason.encode()) <= 123
    assert rights.refuse.startswith(gone.reason)


def test_a_reason_that_would_not_fit_ends_a_live_stream_with_its_code_too(
    client: TestClient, rights: Rights
) -> None:
    ada = live(client)
    rights.refuse = "ü" * 100
    assert ends(ada)[0] == 4400


def test_a_recheck_that_is_not_more_than_nothing_is_refused_where_the_router_is_made(
    rights: Rights,
) -> None:
    for every in (0.0, -1.0, float("nan")):
        with pytest.raises(ValueError, match="more than 0 seconds"), served(rights, every):
            pass


def test_a_stream_without_a_recheck_asks_only_as_it_opens(rights: Rights) -> None:
    with served(rights, None) as client:
        ada = live(client)
        rights.removed.add("ada")
        time.sleep(1.0)
        publish(client)
        assert ada.receive_json()["type"] == "event"


def test_a_short_interval_does_not_make_every_check_time_out(rights: Rights) -> None:
    rights.delay = 0.05
    with served(rights, 0.05) as client:
        ada = live(client)
        time.sleep(1.0)
        publish(client)
        assert ada.receive_json()["type"] == "event"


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
        "prod",
        workspaces=Workspaces(InMemoryStorage(), events=[ServiceError]),
        open_workspace=never,
        hello_timeout=1.0,
        outbox_size=10,
    )
    stream._put(ErrorFrame(message="one"))
    await stream._lose(Ending(4403, "no longer a member"))
    stream._put(ErrorFrame(message="two"))
    assert socket.closed == [(4403, "no longer a member")]
    assert socket.sent == []
    assert stream._outbox.empty()


async def test_a_frame_that_reaches_the_writer_after_the_loss_is_not_sent() -> None:
    socket = Mute()

    async def never(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        raise AssertionError("nothing is opened")

    stream = Stream(
        cast(WebSocket, socket),
        "prod",
        workspaces=Workspaces(InMemoryStorage(), events=[ServiceError]),
        open_workspace=never,
        hello_timeout=1.0,
        outbox_size=10,
    )
    stream._outbox.put_nowait("a frame already queued")
    stream._ended = True
    await stream._write()
    assert socket.sent == []


async def test_the_loss_stops_the_tasks_but_the_writer() -> None:
    socket = Mute()

    async def never(connection: HTTPConnection, workspace_id: WorkspaceId) -> Workspace:
        raise AssertionError("nothing is opened")

    stream = Stream(
        cast(WebSocket, socket),
        "prod",
        workspaces=Workspaces(InMemoryStorage(), events=[ServiceError]),
        open_workspace=never,
        hello_timeout=1.0,
        outbox_size=10,
    )
    other = asyncio.create_task(asyncio.sleep(60))
    writer = asyncio.create_task(asyncio.sleep(60))
    stream._tasks.update({other, writer})
    stream._writer = writer
    await stream._lose(Ending(4403, "no longer a member"))
    await asyncio.sleep(0)
    assert other.cancelled(), "what ran for the connection stops"
    assert not writer.done(), "the writer is the one that goes on, sending what it already has"
    writer.cancel()


@pytest.mark.parametrize("hang", ["open", "reflexr:read_events"])
def test_a_store_that_never_answers_as_it_opens_ends_with_a_code_to_try_again_and_one_line(
    client: TestClient, rights: Rights, hang: str, caplog: pytest.LogCaptureFixture
) -> None:

    rights.hang = hang
    started = time.monotonic()
    with caplog.at_level("DEBUG", logger="reflexr.fastapi"):
        gone = refused(client)
    assert gone.code == 1013
    assert time.monotonic() - started < 5, "within what a check may take, and not left hanging"
    [line] = [r for r in caplog.records if r.name == "reflexr.fastapi"]
    assert (line.levelname, "TimeoutError" in line.getMessage()) == ("WARNING", True)
