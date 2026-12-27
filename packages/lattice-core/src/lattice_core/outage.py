"""Say what failed, once, without saying what the failure said.

A read that fails because a store or a network is down is an outage: it is tried again, and one
line with the error's type is enough. Anything else, a ``TypeError`` for one, is a fault in the
code: it is also tried again, or answered as one to try again, but its traceback is logged at
error level, so it is not taken for an outage. Neither line carries the error's text, which may
hold what the store was asked, or what it holds.
"""

import logging
import traceback

from lattice_core.refusals import Unavailable

__all__ = ["OUTAGE_MODULES", "is_outage", "log_failure"]

OUTAGE_MODULES = frozenset(
    {
        "sqlite3",
        "aiosqlite",
        "asyncpg",
        "psycopg",
        "psycopg2",
        "httpx",
        "httpcore",
        "websockets",
        "socket",
        "ssl",
    }
)
"""The top-level modules whose errors, or a base of whose errors, are a store or a network that
could not be reached: the drivers' own, httpx's. Anything that is an ``OSError`` is one too, as a
timeout is."""

SQLALCHEMY_OUTAGES = frozenset({"DBAPIError", "DisconnectionError", "TimeoutError"})
"""SQLAlchemy's errors that are one: what the driver said, and a pool with no connection to give.
Its others, a closed session or a lazy load, are faults in code."""

FAULTS = frozenset({"DataError", "IntegrityError", "NotSupportedError", "ProgrammingError"})
"""The database's word, by any driver's name for it, that what it was asked is wrong: a query, a
table that isn't there, a value. The store was reached, so it is no outage."""


def is_outage(error: BaseException) -> bool:
    """Whether a failure is a store or a network that could not be had, and not a fault in code."""
    if isinstance(error, OSError | TimeoutError):
        return True
    bases = [(base.__module__.partition(".")[0], base.__name__) for base in type(error).__mro__]
    if any(name in FAULTS for _, name in bases):
        return False
    return any(
        module in OUTAGE_MODULES or (module == "sqlalchemy" and name in SQLALCHEMY_OUTAGES)
        for module, name in bases
    )


def log_failure(logger: logging.Logger, what: str, error: BaseException) -> None:
    """Log a failure once: an outage as a warning with the error's type, a fault as an error.

    A fault's traceback is its frames and the error's type, and not the error's text. An
    :class:`~lattice_core.refusals.Unavailable` is not logged: whoever raised it has said why.

    Args:
        logger: Where to log.
        what: What could not be done, in words that hold nothing the error said.
        error: The failure.
    """
    if isinstance(error, Unavailable):
        return
    name = type(error).__name__
    if is_outage(error):
        logger.warning("%s: %s", what, name)
        return
    frames = "".join(traceback.format_tb(error.__traceback__))
    logger.error("%s: %s, at\n%s", what, name, frames.rstrip())
