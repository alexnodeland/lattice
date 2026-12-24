"""What a workspace's catalog answers: its event types and the actions rules may run (ADR-0069).

The answers are plain data, read by every surface through :meth:`Workspace.list_event_types` and
:meth:`Workspace.list_actions`. An action describes itself with :class:`ActionInfo`, through the
optional :class:`Described` protocol, so the workspace layer never imports the agent layer.
"""

from collections.abc import Sequence
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, JsonValue

from reflexr.core import RuleName

type ActionKind = Literal["function", "agent", "graph"]
"""How an action runs: an async function, a pydantic-ai agent or a pydantic-graph graph."""


class EventTypeInfo(BaseModel):
    """One event type of a workspace's registry, as the catalog describes it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    """The qualified name, such as ``oncall:alert.fired``."""

    namespace: str
    """The namespace the type belongs to, such as ``oncall``."""

    json_schema: dict[str, JsonValue]
    """The JSON Schema of the type's event, as it is published."""

    publishers: list[str]
    """The participants that alone may publish it, or its namespace's, sorted; empty if anyone
    the host lets publish it may (ADR-0057)."""

    emitted: bool
    """Whether only runs may publish it, so clients are refused."""


class ActionInfo(BaseModel):
    """One action rules may run, as the catalog describes it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    """The name rules refer to it by."""

    kind: ActionKind

    description: str
    """What it does: the action's description, or the first paragraph of its docstring."""

    params: dict[str, JsonValue] | None = None
    """The JSON Schema of the params a rule passes it, or None if it declares none."""

    emits: list[str] = []
    """The event types an agent may emit, sorted; empty for any other action."""

    rules: list[RuleName] = []
    """The workspace's rules that run it, in the order the workspace holds them."""

    mermaid: str | None = None
    """A graph's diagram as Mermaid; None for any other action."""


@runtime_checkable
class Described(Protocol):
    """An action that tells the catalog what it is, beyond what its type says.

    ``AgentAction`` and ``GraphAction`` do. A plain function does not: it is a ``function``
    described by its docstring.
    """

    @property
    def kind(self) -> ActionKind:
        """How the action runs."""
        ...

    @property
    def description(self) -> str:
        """What the action does, or an empty string if it was not given one."""
        ...

    @property
    def emits(self) -> Sequence[str]:
        """The event types the action may emit."""
        ...

    def mermaid(self) -> str | None:
        """The action's diagram as Mermaid, or None if it has none."""
        ...
