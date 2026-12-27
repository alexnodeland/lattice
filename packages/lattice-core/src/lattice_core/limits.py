"""How large a request's body, and a WebSocket's message, may be: the defaults and their setting.

An application's HTTP bodies are limited where the framework reads them: FastAPI's
``max_body_size`` (0.164 and later, on Starlette 1.6 and later) answers 413 from the request's
``Content-Length`` before the body is read, and counts a body that has none, or states a
shorter one, as it arrives. A route that takes files has a larger limit of its own, given to
``include_router``. A WebSocket's messages are limited by the ASGI server, which reads one whole
before an application sees it: uvicorn's ``ws_max_size``. :class:`Limits` holds the two numbers
an application hands them, so every application of lattice's has the same defaults and the same
bounds.
"""

from dataclasses import dataclass
from typing import Final

__all__ = ["BODY", "LARGEST", "MESSAGE", "Limits"]

BODY: Final = 4 * 1024 * 1024
"""The default limit of a request's body, in bytes: 4 MiB, which is a million tokens of pasted
text, as many as the largest model reads. A route that takes files has its own."""

MESSAGE: Final = BODY
"""The default limit of a WebSocket message, in bytes: as large as a body, since a person's message
and an edit travel as a command over it, as a REST command does in a body."""

LARGEST: Final = 64 * 1024 * 1024
"""The largest limit an operator may set for either, in bytes: 64 MiB."""


@dataclass(frozen=True)
class Limits:
    """The limits on one request's body and on one WebSocket message.

    Raises:
        ValueError: If a limit is not a whole number of bytes from 1 to :data:`LARGEST`.
    """

    body: int = BODY
    """The most bytes of body an HTTP request may have, unless its route has a limit of its own."""
    message: int = MESSAGE
    """The most bytes a WebSocket message may have."""

    def __post_init__(self) -> None:
        for name, value in (("body", self.body), ("message", self.message)):
            if not 1 <= value <= LARGEST:
                raise ValueError(f"the {name} limit is from 1 to {LARGEST} bytes, not {value}")
