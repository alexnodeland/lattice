"""The trackers' webhooks' route: a verified nudge is 204, anything else gives nothing away."""

import asyncio
import inspect
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from starlette.types import Message, Scope

from relayr.fastapi import MAX_BODY, tracker_router
from relayr.ledger import Ledger
from relayr.telemetry import NUDGES_REFUSED
from tests.clock import FakeClock
from tests.trackers.conftest import TENANT
from tests.trackers.following import Following, following
from tests.trackers.test_following import counted, nudge

ROUTE = f"/relayr/v1/trackers/{TENANT}/fake"


@pytest.fixture
async def app(ledger: Ledger, clock: FakeClock) -> Following:
    made = following(ledger, clock)
    assert await made.poll(), "its credentials are read, as a follower's poll reads them"
    return made


@pytest.fixture
async def client(app: Following) -> AsyncIterator[httpx.AsyncClient]:
    async with served(app, tracker_router(app.followers)) as made:
        yield made


@asynccontextmanager
async def served(app: Following, router: APIRouter) -> AsyncIterator[httpx.AsyncClient]:
    server = FastAPI()
    server.include_router(router)
    transport = httpx.ASGITransport(app=server)
    async with httpx.AsyncClient(transport=transport, base_url="http://relayr.test") as made:
        yield made


async def test_a_verified_nudge_is_accepted(client: httpx.AsyncClient) -> None:
    headers, body = nudge()
    response = await client.post(ROUTE, headers=headers, content=body)
    assert (response.status_code, response.content) == (204, b"")


async def test_an_unknown_tenant_and_a_bad_signature_are_the_same_refusal(
    client: httpx.AsyncClient,
) -> None:
    headers, body = nudge()
    unknown = await client.post("/relayr/v1/trackers/globex/fake", headers=headers, content=body)
    forged = await client.post(ROUTE, headers=nudge(secret="forged")[0], content=body)
    assert unknown.status_code == forged.status_code == 401
    assert unknown.json() == forged.json() == {"detail": "the webhook did not verify"}


async def test_a_body_too_large_is_refused_before_it_is_read(client: httpx.AsyncClient) -> None:
    headers, _ = nudge()
    declared = await client.post(ROUTE, headers=headers, content=b"x" * (MAX_BODY + 1))
    assert declared.status_code == 413

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(3):
            yield b"x" * (MAX_BODY // 2)

    streamed = await client.post(ROUTE, headers=headers, content=chunks())
    assert streamed.status_code == 413


class Untouched:
    """A body that fails the test if anything reads it."""

    def __aiter__(self) -> AsyncIterator[bytes]:
        raise AssertionError("the body was read")


async def test_what_cannot_verify_is_refused_before_its_body_is_read(
    client: httpx.AsyncClient,
) -> None:
    headers, _ = nudge()
    unsigned = await client.post(ROUTE, content=Untouched())
    unknown = await client.post(
        "/relayr/v1/trackers/globex/fake", headers=headers, content=Untouched()
    )
    another = await client.post(
        f"/relayr/v1/trackers/{TENANT}/other", headers=headers, content=Untouched()
    )
    assert [r.status_code for r in (unsigned, unknown, another)] == [401, 401, 401]
    assert unsigned.json() == {"detail": "the webhook did not verify"}


async def held(release: asyncio.Event, body: bytes) -> AsyncIterator[bytes]:
    """A body that has begun to arrive and waits for ``release``."""
    yield body[:1]
    await release.wait()
    yield body[1:]


async def test_only_so_many_deliveries_are_read_at_once_and_the_rest_are_told_to_come_back(
    app: Following,
) -> None:
    headers, body = nudge()
    release = asyncio.Event()
    async with served(app, tracker_router(app.followers, reading=2)) as client:
        first = asyncio.create_task(
            client.post(ROUTE, headers=headers, content=held(release, body))
        )
        second = asyncio.create_task(
            client.post(ROUTE, headers=headers, content=held(release, body))
        )
        await asyncio.sleep(0.1)
        refused = await client.post(ROUTE, headers=headers, content=body)
        assert refused.status_code == 503
        assert refused.headers["retry-after"] == "2"
        release.set()
        assert [r.status_code for r in await asyncio.gather(first, second)] == [204, 204]
        again = await client.post(ROUTE, headers=headers, content=body)
        assert again.status_code == 204, "the places are free again"


async def test_a_body_that_takes_too_long_is_refused_and_gives_up_its_place(
    app: Following,
) -> None:
    headers, body = nudge()
    never = asyncio.Event()
    async with served(app, tracker_router(app.followers, reading=1, read_within=0.1)) as client:
        async with asyncio.timeout(5):  # a body never cut off fails here, and does not hang
            slow = await client.post(ROUTE, headers=headers, content=held(never, body))
        assert slow.status_code == 408
        fine = await client.post(ROUTE, headers=headers, content=body)
        assert fine.status_code == 204


def test_the_places_and_the_time_are_what_they_are_unless_said(app: Following) -> None:
    given = inspect.signature(tracker_router).parameters
    assert given["reading"].default == 8
    assert given["read_within"].default == 10.0


async def test_a_declared_length_past_the_limit_is_refused_before_a_byte_is_read(
    app: Following,
) -> None:
    headers, _ = nudge()
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": ROUTE,
        "raw_path": ROUTE.encode(),
        "query_string": b"",
        "headers": [
            *((k.lower().encode(), v.encode()) for k, v in headers.items()),
            (b"content-length", str(MAX_BODY + 1).encode()),
        ],
    }
    reads = 0
    sent: list[Message] = []

    async def receive() -> Message:
        nonlocal reads
        reads += 1
        return {"type": "http.request", "body": b"x", "more_body": True}

    async def send(message: Message) -> None:
        sent.append(message)

    server = FastAPI()
    server.include_router(tracker_router(app.followers))
    await server(scope, receive, send)
    assert sent[0]["status"] == 413
    assert reads == 0


async def test_what_cannot_verify_is_refused_even_when_every_place_is_taken(
    app: Following,
) -> None:
    headers, body = nudge()
    release = asyncio.Event()
    async with served(app, tracker_router(app.followers, reading=1)) as client:
        holder = asyncio.create_task(
            client.post(ROUTE, headers=headers, content=held(release, body))
        )
        await asyncio.sleep(0.1)
        unsigned = await client.post(ROUTE, content=body)
        full = await client.post(ROUTE, headers=headers, content=body)
        release.set()
        await holder
    assert unsigned.status_code == 401, "not 503: it would never have been read"
    assert full.status_code == 503


async def test_a_tenant_whose_credentials_are_not_read_yet_is_refused_unread(
    ledger: Ledger, clock: FakeClock
) -> None:
    unread = following(ledger, clock)
    headers, _ = nudge()
    async with served(unread, tracker_router(unread.followers)) as client:
        refused = await client.post(ROUTE, headers=headers, content=Untouched())
    assert refused.status_code == 401


async def test_a_signature_is_in_any_header_whose_name_says_so(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, body = nudge()
    [value] = headers.values()
    monkeypatch.setattr("relayr.trackers.fake.SIGNATURE", "x-hub-signature-256")
    named = await client.post(ROUTE, headers={"X-Hub-Signature-256": value}, content=body)
    unnamed = await client.post(ROUTE, headers={"X-Token": value}, content=Untouched())
    assert (named.status_code, unnamed.status_code) == (204, 401)


async def test_what_is_refused_before_its_body_is_read_is_counted_with_the_rest(
    ledger: Ledger, clock: FakeClock
) -> None:
    reader = InMemoryMetricReader()
    made = following(ledger, clock, meter_provider=MeterProvider(metric_readers=[reader]))
    assert await made.poll()
    headers, _ = nudge()
    async with served(made, tracker_router(made.followers)) as client:
        await client.post(ROUTE, content=Untouched())
        await client.post("/relayr/v1/trackers/globex/fake", headers=headers, content=Untouched())
    assert counted(reader, NUDGES_REFUSED.name) == [({}, 2)]


async def test_a_sender_that_goes_away_mid_body_is_ended_quietly(app: Following) -> None:
    headers, _ = nudge()
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": ROUTE,
        "raw_path": ROUTE.encode(),
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    sent: list[Message] = []
    messages = iter([{"type": "http.request", "body": b"x", "more_body": True}])

    async def receive() -> Message:
        return next(messages, {"type": "http.disconnect"})

    async def send(message: Message) -> None:
        sent.append(message)

    server = FastAPI()
    server.include_router(tracker_router(app.followers))
    await server(scope, receive, send)
    assert sent[0]["status"] == 400
