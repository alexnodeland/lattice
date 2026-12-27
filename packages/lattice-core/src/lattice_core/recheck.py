"""A stream asks again, on a timetable, whether the person may still read what it carries.

:func:`until_lost` runs the library's own check at an interval, spread so that connections opened
together do not ask together, and says when the connection must end and with which close code.
The check raises :class:`Lost` when the right is gone: the connection ends at once, with the
code and words it names. Any other error, or a check that takes too long, is a right that could
not be read just now, which is not a right that is gone: it is tried again after a few seconds,
and only a few in a row end the connection, with a code (:data:`TRY_AGAIN`) that a client answers
by connecting again. A close reason is cut to fit a close frame by :func:`fit`, so that the code
always reaches the client.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final

from lattice_core.outage import log_failure

logger = logging.getLogger(__name__)

INTERVAL: Final = 30.0
"""Seconds between two checks of a connection's right to read."""

RETRY: Final = 5.0
"""Seconds before a check that could not be read is tried again."""

STRIKES: Final = 3
"""How many checks in a row may fail to be read before the connection is closed: a store that
restarts in about ten seconds does not end every open page."""

TRY_AGAIN: Final = 1013
"""The close code of a right that could not be read: a client comes back by itself."""

TRY_AGAIN_REASON: Final = "who may read this could not be read; try again"
"""Why a connection is closed with :data:`TRY_AGAIN`."""

MIN_CHECK: Final = 1.0
"""The least time, in seconds, one check may take before it counts as one that could not be read:
a short interval, as a test has, does not make every check time out."""

REASON_BYTES: Final = 123
"""The most bytes of a close reason: a WebSocket's control frame carries 125, and 2 are the code."""


def fit(reason: str) -> str:
    """The reason, cut at a character's edge so that it fits a close frame.

    A reason over :data:`REASON_BYTES` makes the server close without its code, and a client
    then can't tell why it was closed.
    """
    return reason.encode()[:REASON_BYTES].decode(errors="ignore")


def is_unreadable(status: int) -> bool:
    """Whether an HTTP status says the answer could not be had now, which is not an answer."""
    return status >= 500 or status in {408, 429}


def checked(interval: float | None) -> float | None:
    """The seconds between checks as given to a router: more than 0, or ``None`` for never.

    Raises:
        ValueError: For 0, less, or not a number.
    """
    if interval is not None and not interval > 0:
        raise ValueError("the recheck interval must be more than 0 seconds, or None for never")
    return interval


def retry_after(interval: float) -> float:
    """Seconds before a check that could not be read is tried again, at this interval.

    :data:`RETRY` at the usual :data:`INTERVAL`, and in the same proportion at any other.
    """
    return interval * RETRY / INTERVAL


def time_for(interval: float) -> float:
    """Seconds one check may take: its retry, but not less than :data:`MIN_CHECK`."""
    return max(retry_after(interval), MIN_CHECK)


class Lost(Exception):
    """The right to read is gone.

    Args:
        code: The close code to end the connection with: 4401 when who is asking is no longer
            known, 4403 when they may not read it any more.
        message: The reason, in the words the client may show or log.
    """

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Ending:
    """How a connection ends: its close code, and why."""

    code: int
    message: str


def first_after(interval: float = INTERVAL, *, draw: Callable[[], float] = random.random) -> float:
    """Seconds to the first check: between half the interval and one and a half of it.

    A server that restarts reconnects every page at once; spread, their checks do not come
    together.
    """
    return interval * (0.5 + draw())


def next_after(interval: float = INTERVAL, *, draw: Callable[[], float] = random.random) -> float:
    """Seconds to each later check: a quarter more or less than the interval."""
    return interval * (0.75 + draw() / 2)


async def until_lost(
    check: Callable[[], Awaitable[None]],
    *,
    interval: float = INTERVAL,
    retry: float = RETRY,
    may_take: float | None = None,
    strikes: int = STRIKES,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    draw: Callable[[], float] = random.random,
) -> Ending:
    """Run ``check`` on a timetable until it says the right is lost, and say how to end.

    A check that raises :class:`Lost` ends it at once, with the code and message it names. One
    that raises anything else, or that takes longer than ``may_take``, could not read the right:
    it is tried again after ``retry`` seconds, and ``strikes`` in a row end the connection with
    :data:`TRY_AGAIN`, which the client answers by connecting again. One that passes clears the
    count.

    Args:
        check: The library's own question; it returns when the person may still read.
        interval: Seconds between checks, spread so connections do not check together.
        retry: Seconds to wait after a check that could not be read.
        may_take: Seconds a check may take; ``retry`` if not given.
        strikes: Failed reads in a row that end the connection.
        sleep: How to wait; tests give their own.
        draw: A number in ``[0, 1)`` for the spread; tests give their own.
    """
    failed = 0
    await sleep(first_after(interval, draw=draw))
    while True:
        try:
            async with asyncio.timeout(retry if may_take is None else may_take):
                await check()
        except Lost as lost:
            return Ending(lost.code, lost.message)
        except Exception as error:  # not read just now: a store that is down, or too slow
            log_failure(logger, "who may read this could not be read", error)
            failed += 1
            if failed >= strikes:
                logger.warning(
                    "who may read this could not be read %d times in a row: ending the connection",
                    failed,
                )
                return Ending(TRY_AGAIN, TRY_AGAIN_REASON)
            await sleep(retry)
        else:
            failed = 0
            await sleep(next_after(interval, draw=draw))
