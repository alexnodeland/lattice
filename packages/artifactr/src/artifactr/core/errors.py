"""Rejections: the ways a command can fail.

Every rejection has a stable ``code``, which is what the thread protocol sends to clients in a
``command_result`` frame, and a :meth:`Rejection.payload` with its typed details.
"""

from typing import ClassVar, Literal, override

from pydantic import JsonValue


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


class UnsupportedProtocol(Rejection):
    """The client asked for a protocol version the server does not speak."""

    code: ClassVar[str] = "unsupported_protocol"
