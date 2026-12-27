"""A failure is said once, by its type, and an outage is told from a fault in code."""

import logging
import sqlite3

import httpx
import pytest
from sqlalchemy.exc import (
    DBAPIError,
    IntegrityError,
    InterfaceError,
    InvalidRequestError,
    OperationalError,
    ProgrammingError,
)
from sqlalchemy.exc import TimeoutError as PoolTimeout

from lattice_core.outage import is_outage, log_failure
from lattice_core.refusals import Unavailable

LOGGER = logging.getLogger("tests.outage")

SECRET = "hun" + "ter2"
"""What an error says, which is never logged; split so that no source line holds it."""


@pytest.mark.parametrize(
    "error",
    [
        ConnectionError("down"),
        TimeoutError(),
        OSError("no route"),
        OperationalError("select 1", {}, Exception("the driver")),
        InterfaceError("select 1", {}, Exception("the driver")),
        DBAPIError("select 1", {}, Exception("the driver")),
        PoolTimeout("the pool has none to give"),
        sqlite3.OperationalError("the database is locked"),
        httpx.ConnectError("refused"),
        Unavailable("later"),
    ],
)
def test_a_store_or_network_that_could_not_be_had_is_an_outage(error: BaseException) -> None:
    assert is_outage(error)


@pytest.mark.parametrize(
    "error",
    [
        TypeError("bad"),
        ValueError("bad"),
        KeyError("k"),
        RuntimeError(),
        ProgrammingError("select nothing", {}, Exception("no such column")),
        IntegrityError("insert", {}, Exception("twice")),
        InvalidRequestError("the session is closed"),
        sqlite3.ProgrammingError("a closed cursor"),
    ],
)
def test_a_fault_in_code_is_not_an_outage(error: BaseException) -> None:
    assert not is_outage(error)


def test_an_outage_is_one_warning_with_its_type_and_not_its_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("DEBUG", logger=LOGGER.name):
        log_failure(LOGGER, "the store can't be read", ConnectionError(SECRET))
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "the store can't be read: ConnectionError")
    ]
    assert caplog.records[0].exc_info is None


def raises_type_error() -> None:
    raise TypeError(SECRET)


def test_a_fault_is_an_error_with_its_frames_and_not_its_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    try:
        raises_type_error()
    except TypeError as error:
        with caplog.at_level("DEBUG", logger=LOGGER.name):
            log_failure(LOGGER, "the store can't be read", error)
    [record] = caplog.records
    assert record.levelname == "ERROR"
    assert "TypeError" in record.getMessage()
    assert "raises_type_error" in record.getMessage(), "its traceback is there"
    assert SECRET not in record.getMessage()
    assert SECRET not in caplog.text


def test_what_was_said_by_whoever_raised_it_is_not_said_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("DEBUG", logger=LOGGER.name):
        log_failure(LOGGER, "the store can't be read", Unavailable("said already"))
    assert caplog.records == []
