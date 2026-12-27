"""The refusals a REST router documents.

Every router of lattice's packages answers a refused request with the same body, ``Refused``,
and documents the same responses, so a client reads a refusal one way (lattice ADR-0021). The
types are the OpenAPI document's own: moving them here changes none of their names. It needs
pydantic alone: a router passes ``refusals(...)`` to FastAPI's ``APIRouter(responses=...)``.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict

__all__ = ["FieldError", "Refused", "RejectionDetail", "Unavailable", "refusals"]


class RejectionDetail(BaseModel):
    """A rejection, as REST sends it: its ``type``, its ``message`` and its typed details."""

    model_config = ConfigDict(extra="allow")

    type: str
    message: str


class FieldError(BaseModel):
    """One problem FastAPI found with a request's parameters or body."""

    model_config = ConfigDict(extra="allow")

    loc: list[str | int]
    msg: str
    type: str


class Refused(BaseModel):
    """The body of a refused request.

    ``detail`` is the rejection, the message of a resolver's refusal, or the problems FastAPI
    found with the request.
    """

    detail: RejectionDetail | str | list[FieldError]


def refusals(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Return the refused responses to document, for ``APIRouter(responses=...)``.

    Each status is described in words of its own, since FastAPI's default is Python's phrase
    for the status, which changes between versions. A router documents only the statuses it
    answers: artifactr's and reflexr's refuse with 400, 401, 403, 404, 409 and 422.

    Args:
        *statuses: The HTTP statuses a router's routes refuse with.
    """
    return {status: {"model": Refused, "description": "Refused"} for status in statuses}


class Unavailable(OSError):
    """Something a request needs can't be had now, though it is not refused: try again.

    A store that can't be read, say. It is not a refusal: an application answers it ``503`` with
    ``Retry-After``, and a stream that asks again who may read it tries again before it closes.
    """
