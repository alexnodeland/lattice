"""The trackers' webhooks: a nudge that makes a bound project's follower poll now.

A webhook carries nothing relayr uses: the follower reads the change itself (lattice RFC-0004).
The route is unauthenticated. A request that names no tracker followed
here, no tenant with a follower that has read its credentials, or carries no signature header is
refused before its body is read. A body over `MAX_BODY` is refused once it says so, or once that
much is read; only `reading` are read at once, each within `read_within` seconds. A signature is
checked against the tenant's secret the followers already hold, before anything else is asked, so
a flood of requests reaches neither the secrets nor the tracker. An unknown tenant, a switched-off
workspace and a bad signature are the same 401.
"""

import asyncio
from typing import Annotated, Final

from fastapi import APIRouter, Path, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from lattice_core.commands import calls_none
from lattice_core.refusals import Refused, refusals
from relayr.trackers import TrackerFollowers

MAX_BODY: Final = 1024 * 1024
"""The largest webhook body read, in bytes: 1 MB."""

READING: Final = 8
"""How many deliveries one process reads at once."""

READ_WITHIN: Final = 10.0
"""The most seconds one delivery's whole body may take to arrive."""

RETRY_AFTER: Final = "2"
"""Seconds a sender is told to wait when every place is taken."""

PathId = Annotated[str, Path(min_length=1)]


def tracker_router(
    followers: TrackerFollowers, *, reading: int = READING, read_within: float = READ_WITHIN
) -> APIRouter:
    """Return the router the trackers' webhooks are registered to, for a tenant and a tracker.

    Args:
        followers: The followers a verified webhook wakes, whose credentials verify it.
        reading: How many deliveries this process reads at once; past it, a delivery is told 503
            with ``Retry-After``, and its sender tries again.
        read_within: The most seconds a delivery's whole body may take, past which it is told 408.
    """
    router = APIRouter(tags=["relayr"], responses=refusals(400, 401, 408, 413, 503))
    places = asyncio.Semaphore(reading)

    @router.post(
        "/relayr/v1/trackers/{tenant}/{tracker}",
        status_code=204,
        summary="Nudge a tracker project's follower",
        openapi_extra=calls_none(
            "a tracker's webhook, verified by its signature: no person's action"
        ),
    )
    async def nudge(tenant: PathId, tracker: PathId, request: Request) -> Response:
        """Verify a tracker's webhook, and make the followers of the project it names poll now."""
        if _declared_too_large(request):
            return _refused(413, "the body is larger than relayr reads")
        if not followers.expects(tenant, tracker, request.headers):
            return _refused(401, "the webhook did not verify")
        if places.locked():
            return _busy()
        async with places:
            try:
                async with asyncio.timeout(read_within):
                    body = await _read(request)
            except TimeoutError:
                return _refused(408, "the body did not arrive in time")
            except ClientDisconnect:
                return _refused(400, "the sender went away before the body was whole")
        if body is None:
            return _refused(413, "the body is larger than relayr reads")
        if not await followers.nudge(tenant, tracker, request.headers, body):
            return _refused(401, "the webhook did not verify")
        return Response(status_code=204)

    return router


async def _read(request: Request) -> bytes | None:
    """The request's body, or None if it proves larger than `MAX_BODY`, unread past it."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return None
    return bytes(body)


def _declared_too_large(request: Request) -> bool:
    declared = request.headers.get("content-length", "")
    return declared.isdigit() and int(declared) > MAX_BODY


def _busy() -> JSONResponse:
    """Every place for reading a delivery is taken: the sender is to try again."""
    response = _refused(503, "relayr is reading as many deliveries as it can; try again")
    response.headers["Retry-After"] = RETRY_AFTER
    return response


def _refused(status: int, message: str) -> JSONResponse:
    return JSONResponse(Refused(detail=message).model_dump(), status_code=status)
