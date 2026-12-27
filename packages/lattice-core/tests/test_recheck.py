"""A connection's right to read, asked again on a timetable."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from lattice_core.recheck import (
    INTERVAL,
    MIN_CHECK,
    REASON_BYTES,
    RETRY,
    STRIKES,
    TRY_AGAIN,
    Ending,
    Lost,
    checked,
    first_after,
    fit,
    is_unreadable,
    next_after,
    retry_after,
    time_for,
    until_lost,
)

SECRET = "hun" + "ter2"
"""What an error says, which is never logged; split so that no source line holds it."""


class Clock:
    """A sleep that records what it was asked for, and does not wait."""

    def __init__(self) -> None:
        self.slept: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)


def scripted(*steps: Exception | None) -> tuple[Callable[[], Awaitable[None]], list[int]]:
    """A check that does each step in turn: raises it, or passes; and the count of its calls."""
    calls: list[int] = []
    remaining = list(steps)

    async def check() -> None:
        calls.append(1)
        step = remaining.pop(0)
        if step is not None:
            raise step

    return check, calls


def half() -> float:
    return 0.5


async def test_a_right_that_is_lost_ends_the_connection_with_the_code_it_names() -> None:
    check, calls = scripted(None, Lost(4403, "no longer a member"))
    clock = Clock()
    ending = await until_lost(check, sleep=clock, draw=half)
    assert ending == Ending(4403, "no longer a member")
    assert len(calls) == 2
    assert clock.slept == [INTERVAL, INTERVAL]


async def test_a_check_that_cannot_be_read_is_tried_again_and_a_pass_clears_the_count() -> None:
    blink = ConnectionError("the grants store restarted")
    check, calls = scripted(blink, blink, None, blink, blink, Lost(4401, "expired"))
    clock = Clock()
    ending = await until_lost(check, sleep=clock, draw=half, strikes=3)
    assert ending == Ending(4401, "expired")
    assert len(calls) == 6, "two failed reads, a pass, two more: never three in a row"
    assert clock.slept == [INTERVAL, RETRY, RETRY, INTERVAL, RETRY, RETRY]


async def test_reads_that_fail_in_a_row_end_it_with_a_code_the_client_comes_back_from() -> None:
    check, calls = scripted(*[ConnectionError("down")] * STRIKES)
    clock = Clock()
    ending = await until_lost(check, sleep=clock, draw=half)
    assert ending.code == TRY_AGAIN == 1013
    assert len(calls) == STRIKES
    assert clock.slept == [INTERVAL, *[RETRY] * (STRIKES - 1)]


async def test_a_check_that_hangs_is_a_read_that_failed() -> None:
    async def hangs() -> None:
        await asyncio.sleep(3600)

    ending = await until_lost(hangs, retry=0.01, strikes=2, interval=0.0, sleep=Clock())
    assert ending.code == TRY_AGAIN


def test_the_checks_are_spread_so_that_pages_do_not_come_together() -> None:
    draws = [n / 10 for n in range(10)]
    firsts = {first_after(draw=lambda n=n: n) for n in draws}
    laters = {next_after(draw=lambda n=n: n) for n in draws}
    assert len(firsts) == len(laters) == 10
    assert min(firsts) == INTERVAL * 0.5
    assert max(firsts) < INTERVAL * 1.5
    assert min(laters) == INTERVAL * 0.75
    assert max(laters) < INTERVAL * 1.25


def test_the_defaults_are_what_the_documents_say() -> None:
    assert (INTERVAL, RETRY, STRIKES, TRY_AGAIN) == (30.0, 5.0, 3, 1013)


async def test_lost_says_its_code_and_its_words() -> None:
    lost = Lost(4403, "words")
    assert (lost.code, lost.message, str(lost)) == (4403, "words", "words")
    with pytest.raises(Lost):
        raise lost


async def test_a_check_may_take_longer_than_it_is_retried_after() -> None:
    calls: list[int] = []

    async def slow() -> None:
        calls.append(1)
        await asyncio.sleep(0.02)
        if len(calls) == 2:
            raise Lost(4403, "gone")

    ending = await until_lost(
        slow, retry=0.001, may_take=5.0, strikes=1, interval=0.0, sleep=Clock()
    )
    assert ending == Ending(4403, "gone")
    assert len(calls) == 2, "the first, which took twenty times its retry, was not a strike"


def test_the_wait_and_the_time_a_check_may_take_scale_with_the_interval_and_have_a_floor() -> None:
    assert retry_after(INTERVAL) == RETRY
    assert retry_after(3.0) == RETRY / 10
    assert time_for(INTERVAL) == RETRY
    assert time_for(3.0) == MIN_CHECK, "a short interval doesn't make every check time out"
    assert time_for(0.001) == MIN_CHECK


@pytest.mark.parametrize(
    ("status", "unreadable"),
    [
        (400, False),
        (401, False),
        (403, False),
        (404, False),
        (408, True),
        (429, True),
        (500, True),
        (503, True),
    ],
)
def test_a_status_that_says_the_answer_could_not_be_had_is_not_an_answer(
    status: int, unreadable: bool
) -> None:
    assert is_unreadable(status) is unreadable


@pytest.mark.parametrize("interval", [0.0, -1.0, float("nan")])
def test_an_interval_that_is_not_more_than_nothing_is_refused(interval: float) -> None:
    with pytest.raises(ValueError, match="more than 0 seconds"):
        checked(interval)


@pytest.mark.parametrize("interval", [0.001, 30.0, None])
def test_an_interval_that_is_more_than_nothing_or_none_is_kept(interval: float | None) -> None:
    assert checked(interval) == interval


@pytest.mark.parametrize(
    "reason", ["", "short", "x" * REASON_BYTES, "u" * 500, "ü" * 100, "日本語" * 40, "🙂" * 40]
)
def test_a_reason_is_cut_to_fit_a_close_frame_at_a_characters_edge(reason: str) -> None:
    fitted = fit(reason)
    assert len(fitted.encode()) <= REASON_BYTES
    assert reason.startswith(fitted), "nothing is changed but its end"
    assert len(reason.encode()) <= REASON_BYTES or len(fitted.encode()) > REASON_BYTES - 4


async def test_each_failed_check_is_one_line_and_the_end_of_the_connection_another(
    caplog: pytest.LogCaptureFixture,
) -> None:
    check, _ = scripted(ConnectionError(SECRET), ConnectionError(SECRET), TypeError(SECRET))
    with caplog.at_level("DEBUG", logger="lattice_core.recheck"):
        ending = await until_lost(check, sleep=Clock(), draw=half)
    assert ending.code == TRY_AGAIN
    assert [r.levelname for r in caplog.records] == ["WARNING", "WARNING", "ERROR", "WARNING"]
    assert "ending the connection" in caplog.records[-1].getMessage()
    assert SECRET not in caplog.text
