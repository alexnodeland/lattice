"""Rejections: the ways a command can fail.

Every rejection has a stable ``code``, which is what the thread protocol sends to clients in a
``command_result`` frame, and a :meth:`Rejection.payload` with its typed details.
"""

from collections.abc import Collection, Mapping
from types import MappingProxyType
from typing import ClassVar, Final, Literal, override

from pydantic import JsonValue

from artifactr.core.ids import ThreadId
from artifactr.core.limits import ThreadLimits, TooFull

WayOut = Literal["compact", "raise_maximum", "turn_on_automatic"]
"""What someone may do in a full thread so that it takes a message (ADR-0115)."""

WAYS_OUT: Final[Mapping[WayOut, str]] = MappingProxyType(
    {
        "compact": "compact it",
        "raise_maximum": "raise its maximum",
        "turn_on_automatic": "turn on automatic compaction for it",
    }
)
"""Each of them in words, in the order they are offered."""


class Rejection(Exception):
    """Base class for every reason core refuses a command."""

    code: ClassVar[str] = "rejected"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message

    def details(self) -> dict[str, JsonValue]:
        """Return the rejection's typed fields; subclasses extend this."""
        return {}

    def payload(self) -> dict[str, JsonValue]:
        """Return the rejection as JSON-compatible data for the wire."""
        return {"type": self.code, "message": self.message, **self.details()}


class VersionConflict(Rejection):
    """The command was based on a version that is no longer current."""

    code: ClassVar[str] = "version_conflict"

    def __init__(self, artifact_id: str, *, base: int, head: int) -> None:
        super().__init__(
            f"artifact {artifact_id} is at version {head}, but the change was based on {base}"
        )
        self.artifact_id = artifact_id
        self.base = base
        self.head = head

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return the artifact and both versions."""
        return {"artifact_id": self.artifact_id, "base": self.base, "head": self.head}


class ValidationFailed(Rejection):
    """The resulting data does not validate against the artifact type."""

    code: ClassVar[str] = "validation_failed"

    def __init__(self, message: str, errors: list[JsonValue]) -> None:
        super().__init__(message)
        self.errors = errors

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return Pydantic's validation errors."""
        return {"errors": self.errors}


class PatchFailed(Rejection):
    """The patch does not apply to the data."""

    code: ClassVar[str] = "patch_failed"


class NotFound(Rejection):
    """Something the command refers to does not exist."""

    code: ClassVar[str] = "not_found"

    def __init__(self, entity: str, id: str) -> None:
        super().__init__(f"{entity} {id} does not exist")
        self.entity = entity
        self.id = id

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return what was missing."""
        return {"entity": self.entity, "id": self.id}


class Forbidden(Rejection):
    """The actor may not perform this command."""

    code: ClassVar[str] = "forbidden"


class NotEnabled(Rejection):
    """An integration the command needs is off in this workspace (ADR-0081).

    It speaks of the workspace, never of the actor's grants, so it is not :class:`Forbidden`.
    """

    code: ClassVar[str] = "not_enabled"

    def __init__(self, integration: str) -> None:
        super().__init__(f"{integration} is not available in this workspace")
        self.integration = integration

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return the integration that is off."""
        return {"integration": self.integration}


class InvalidState(Rejection):
    """The command does not apply to the current state, such as answering a finished run."""

    code: ClassVar[str] = "invalid_state"


class AlreadyExists(InvalidState):
    """What a create names is there already: an id is used once.

    Its type is ``invalid_state``, as before, and it says why in ``reason``, with what was there,
    so a client tells a create sent again after a lost answer from any other refusal by its fields,
    not its words.
    """

    def __init__(self, entity: str, id: str) -> None:
        super().__init__(f"{entity} {id} already exists")
        self.entity = entity
        self.id = id

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return why, and what is there."""
        return {"reason": "already_exists", "entity": self.entity, "id": self.id}


class AboveCeiling(InvalidState):
    """A thread's own limit was set past what its workspace allows, or its model can read.

    Its type is ``invalid_state``, and it says why in ``reason``, with the most that may be set and
    whose that is, so a page can say both without reading its words (ADR-0113).
    """

    def __init__(
        self,
        key: str,
        *,
        model: str | None,
        ceiling: bool | int,
        source: Literal["model", "workspace"],
    ) -> None:
        said = (
            "is off in this workspace, so no one can turn it on here"
            if isinstance(ceiling, bool)
            else f"may be at most {ceiling} here, which is "
            + ("all the model can read" if source == "model" else "what the workspace allows")
        )
        super().__init__(f"{key} {said}")
        self.key = key
        self.model = model
        self.ceiling = ceiling
        self.source = source

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return why, the setting, and the most it may be."""
        return {
            "reason": "above_ceiling",
            "key": self.key,
            "model": self.model,
            "ceiling": self.ceiling,
            "source": self.source,
        }


class ThreadFull(InvalidState):
    """A thread is too full for a message: with it and a reply, it would pass its maximum.

    Its type is ``invalid_state`` with ``reason: thread_full``, and its fields say what a page
    needs to offer only what works (ADR-0115). They are the figures the refusal went by, which
    may be below what the thread's context read says. The message says as much in words, for a
    surface that shows only those.

    Args:
        thread_id: The thread.
        full: The figures it went by.
        limits: The thread's limits in effect, with the model that would answer.
        compacting: Whether compacting the thread now would make the message fit.
        ways: What its sender may do in the thread that would.
    """

    def __init__(
        self,
        thread_id: ThreadId,
        full: TooFull,
        limits: ThreadLimits,
        *,
        compacting: bool,
        ways: Collection[WayOut],
    ) -> None:
        self.thread_id = thread_id
        self.full = full
        self.limits = limits
        self.compacting = compacting
        self.ways: tuple[WayOut, ...] = tuple(way for way in WAYS_OUT if way in ways)
        ceiling = limits.context_max.ceiling
        out = [WAYS_OUT[way] for way in self.ways]
        if not out and (compacting or ceiling is None or ceiling >= full.needed):
            out.append("ask someone who may change this thread to make room")
        if full.takes_one(0):
            out.append("send a shorter message")
        named = "" if limits.model is None else f" with {limits.model}"
        super().__init__(
            f"thread {thread_id} is full: it used {full.used} of the {full.maximum} tokens it may"
            f"{named}, this message takes about {full.message}, and {full.reply} are kept for a "
            f"reply. The message was not posted. You can {', '.join(out)}{', ' if out else ''}"
            "choose a model that holds more, or start a new thread"
        )

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return the figures it went by, and what would make the message fit."""
        automatic, most = self.limits.compact_auto, self.limits.context_max
        return {
            "reason": "thread_full",
            "thread_id": self.thread_id,
            "model": self.limits.model,
            "used_tokens": self.full.used,
            "message_tokens": self.full.message,
            "reply_tokens": self.full.reply,
            "maximum_tokens": self.full.maximum,
            "maximum_source": most.source,
            "needed_tokens": self.full.needed,
            "ceiling_tokens": most.ceiling,
            "compacting": self.compacting,
            "automatic": automatic.value,
            "automatic_source": automatic.source,
            "ways": list(self.ways),
        }


class BelowLeast(InvalidState):
    """A thread's own maximum was set lower than it could be brought to by compacting it.

    Its type is ``invalid_state`` with ``reason: below_least`` and the least that would do
    (ADR-0115).
    """

    def __init__(self, key: str, *, model: str | None, least: int) -> None:
        super().__init__(
            f"{key} must be at least {least} in this thread: below that, it would be full even "
            "once it was compacted"
        )
        self.key = key
        self.model = model
        self.least = least

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return why, the setting, and the least it may be."""
        return {
            "reason": "below_least",
            "key": self.key,
            "model": self.model,
            "least": self.least,
        }


SummaryRefusal = Literal[
    "not_in_effect",
    "not_summarized",
    "withheld",
    "too_many_lines",
    "already",
    "busy",
    "no_room",
    "would_compact",
]
"""Why a summary isn't changed, or a compaction undone (ADR-0117)."""

_SUMMARY_REFUSALS: Final[dict[SummaryRefusal, str]] = {
    "not_in_effect": "that version is no longer the one in effect: read the summary again",
    "not_summarized": "nothing of this thread is summarized",
    "withheld": "you can read only part of that line, so taking it out is for someone who can read "
    "all of it",
    "too_many_lines": "the summary has as many lines of people's own as it may",
    "already": "that is what the agent reads already",
    "busy": "the agent is answering, and may read no more than it does until it is done",
    "no_room": "the thread would be too full to answer another message",
    "would_compact": "the thread is compacted by itself, and would be again before its next turn",
}


class SummaryUnchanged(InvalidState):
    """A thread's summary can't be changed like that.

    Its type is ``invalid_state``, and it says why in ``reason``, so a page can say it without
    reading its words (ADR-0117).
    """

    def __init__(self, reason: SummaryRefusal) -> None:
        super().__init__(_SUMMARY_REFUSALS[reason])
        self.reason: SummaryRefusal = reason

    @override
    def details(self) -> dict[str, JsonValue]:
        """Return why."""
        return {"reason": self.reason}


class UnsupportedProtocol(Rejection):
    """The client asked for a protocol version the server does not speak."""

    code: ClassVar[str] = "unsupported_protocol"
