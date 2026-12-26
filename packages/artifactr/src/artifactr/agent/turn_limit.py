"""A turn's limit of requests to the model, which ends it with its work kept (ADR-0118).

pydantic-ai ends a run that reaches its ``request_limit`` with ``UsageLimitExceeded``, which it
also raises for tokens, cost and tool calls, and which an application's own agent, or a sub-agent,
may raise by a limit of its own. Only the turn's limit ends a turn as :class:`TurnRequestsReached`:
:class:`TurnLimits` raises it, and nothing else does, so it is told apart by what was counted and
not by the words of a message. Every other ``UsageLimitExceeded`` fails the run as before.

What the limit counts is the run's ``usage.requests``: the requests of its own model, those a
sub-agent makes with ``usage=ctx.usage``, and those an MCP server asks for by sampling, which
pydantic-ai counts into the run it is served in. A sub-agent run with a usage of its own is not
counted, and has the limit it was given.
"""

from dataclasses import dataclass
from typing import Final

from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.usage import RunUsage, UsageLimits

__all__ = ["DEFAULT_REQUESTS", "TURN_REQUESTS", "TurnLimits", "TurnRequestsReached"]

DEFAULT_REQUESTS: Final = 50
"""What lattice-core declares for ``turn-requests``, which a test holds equal: what a turn has
where its settings can't be read."""

TURN_REQUESTS: Final = "turn_requests"
"""The reason of a ``run_ended`` whose turn reached its limit of requests: stopped, work kept."""


class TurnRequestsReached(UsageLimitExceeded):
    """A turn reached its limit of requests to the model.

    Raised before the request that would pass it, so every response the turn got has had its
    tools run: the run's messages end in their results.

    Args:
        limit: The limit the turn had: the setting's value as the turn began.
    """

    def __init__(self, message: str, *, limit: int) -> None:
        super().__init__(message)
        self.limit = limit


@dataclass(repr=False, kw_only=True)
class TurnLimits(UsageLimits):
    """The usage limits of a turn: only a limit of requests, which ends it as the turn's.

    ``request_limit`` is what is left of ``limit`` for this run segment, since a turn that paused
    and resumed has used some already. Where nothing is left, the segment ends as it resumes, once
    the answered tools have run, without a request.
    """

    limit: int
    """The turn's limit of requests, whole."""

    def check_before_request(self, usage: RunUsage) -> None:
        """Raise :class:`TurnRequestsReached` where the next request would pass the limit.

        Only ``request_limit`` is ever set, so what the library raises is that.
        """
        try:
            super().check_before_request(usage)
        except UsageLimitExceeded as reached:
            raise TurnRequestsReached(str(reached), limit=self.limit) from None
