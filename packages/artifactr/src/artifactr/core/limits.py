"""A chat's own limits, and which are in effect: the one rule for all of it (ADR-0113).

Three settings say how long a chat may get: whether it is compacted by itself
(``compact:auto``), at what percent of its maximum (``compact:at``), and the most tokens it may
use, for each model (``context-max``). A chat may have a value of its own for each. One it has
none of follows whoever started the chat, and else its workspace; and nothing goes past the
workspace's, nor a maximum past what its model can read.

Two more say how it is compacted, and limit nothing (ADR-0116): by which strategy
(``compact:how``) and how much of it stays (``compact:keep``). They are preferences: the chat's
own, else its starter's, else the workspace's, whatever each is.

:func:`limits_in_effect` decides that from plain values, and :func:`ceiling_of` says the most a
chat's own value may be, so what is refused as it is set and what is clamped as it is read are
one rule. Neither reads anything: :class:`artifactr.workspace.Limits` gathers what they need.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal, assert_never, get_args

from pydantic import BaseModel, ConfigDict, Field

from lattice_core.context import ContextWindow

__all__ = [
    "REPLY",
    "STRATEGIES",
    "Ceiling",
    "LimitSource",
    "MaximumInEffect",
    "PercentInEffect",
    "SettingValues",
    "ShareInEffect",
    "Strategy",
    "StrategyInEffect",
    "SwitchInEffect",
    "ThreadLimits",
    "ThreadSettingKey",
    "ThreadSettings",
    "TooFull",
    "ceiling_of",
    "least_maximum",
    "limits_in_effect",
    "reply_room",
]

Strategy = Literal["newest", "fade", "words"]
"""How a thread is compacted (ADR-0116). ``newest``: the newest part stays whole, and all before
it is summarized. ``fade``: the newest part stays whole, everyone's words stay in the part before
it, and what is older is summarized. ``words``: the newest part stays whole, everyone's words stay
in all the rest, and no model is asked."""

STRATEGIES: Final[tuple[Strategy, ...]] = get_args(Strategy)
"""Every strategy."""

ThreadSettingKey = Literal[
    "compact:auto", "compact:at", "compact:how", "compact:keep", "context-max"
]
"""A setting a chat may have a value of its own for, by lattice-core's key for it."""

LimitSource = Literal["model", "workspace", "starter", "chat"]
"""Where a value in effect came from: what the model can read; the workspace's settings, which
are the operator's or the default where no admin narrowed them; whoever started the chat; or the
chat's own."""

DEFAULT_AUTO: Final = True
DEFAULT_AT: Final = 80
DEFAULT_HOW: Final[Strategy] = "newest"
DEFAULT_KEEP: Final = 40
"""What lattice-core declares for each ``compact:`` setting, which a test holds equal: what an
application that declares none of them gets."""


class ThreadSettings(BaseModel):
    """A chat's own values, each unset until someone who may write in the chat sets it."""

    model_config = ConfigDict(frozen=True)

    compact_auto: bool | None = None
    """Whether it is compacted by itself, or ``None`` to follow the settings."""

    compact_at: int | None = None
    """At what percent of its maximum, or ``None`` to follow the settings."""

    compact_how: Strategy | None = None
    """By which strategy, or ``None`` to follow the settings."""

    compact_keep: int | None = None
    """How much of it stays, in percent, or ``None`` to follow the settings."""

    context_max: Mapping[str, int] = Field(default_factory=dict[str, int])
    """The most tokens it may use, for each model that has one of its own here, by name."""

    def having(
        self, key: ThreadSettingKey, model: str | None, value: bool | int | str | None
    ) -> "ThreadSettings":
        """These with one value changed, or unset with ``None``; the others stay as they are.

        ``model`` is whose maximum ``context-max`` changes, and is given for it alone.
        """
        match key:
            case "compact:auto":
                return self.model_copy(update={"compact_auto": value})
            case "compact:at":
                return self.model_copy(update={"compact_at": value})
            case "compact:how":
                return self.model_copy(update={"compact_how": value})
            case "compact:keep":
                return self.model_copy(update={"compact_keep": value})
            case "context-max":
                others = {name: most for name, most in self.context_max.items() if name != model}
                changed = others if value is None else {**others, model: value}
                return self.model_copy(update={"context_max": dict(sorted(changed.items()))})
            case _:
                assert_never(key)


@dataclass(frozen=True)
class SettingValues:
    """What the settings answer for a workspace, or for a person in it, for one model."""

    compact_auto: bool = DEFAULT_AUTO
    compact_at: int = DEFAULT_AT
    context_max: int | None = None
    """The model's maximum, or ``None`` where no layer sets one."""

    compact_how: Strategy = DEFAULT_HOW
    compact_keep: int = DEFAULT_KEEP


@dataclass(frozen=True)
class Ceiling:
    """The most a chat's own value of one setting may be, and who says so."""

    value: bool | int | None
    """On or off, or a number; ``None`` where nothing limits it: a maximum for a model whose
    window isn't known, in a workspace that sets none, and a preference."""

    source: Literal["model", "workspace"] = "workspace"

    def allows(self, value: bool | int | str) -> bool:
        """Whether a value goes no further than this: on only where this is, no higher else.

        A name goes past nothing: only a preference has one.
        """
        return self.value is None or isinstance(value, str) or value <= self.value


def ceiling_of(key: ThreadSettingKey, workspace: SettingValues, window: ContextWindow) -> Ceiling:
    """The most a chat's own value of ``key`` may be.

    It is the workspace's, never the starter's: someone who may write in the chat may raise it
    above what its starter chose for themselves. A maximum is also never above what the model
    can read, where that is known; the model is named where both say the same, since raising the
    workspace's would then change nothing.
    """
    match key:
        case "compact:auto":
            return Ceiling(workspace.compact_auto)
        case "compact:at":
            return Ceiling(workspace.compact_at)
        case "compact:how" | "compact:keep":
            return Ceiling(None)
        case "context-max":
            most, holds = workspace.context_max, window.tokens
            if holds is not None and (most is None or holds <= most):
                return Ceiling(holds, "model")
            return Ceiling(most)
        case _:
            assert_never(key)


class SwitchInEffect(BaseModel):
    """Whether a chat is compacted by itself, who says so, and whether the workspace allows it."""

    model_config = ConfigDict(frozen=True)

    value: bool
    source: LimitSource
    workspace: bool
    """The workspace's: where it is off, no one in the chat can turn it on."""


class PercentInEffect(BaseModel):
    """How much of its maximum a chat may use before it is compacted, and who says so."""

    model_config = ConfigDict(frozen=True)

    value: int
    """In percent."""

    source: LimitSource
    workspace: int
    """The workspace's: the latest start anyone in the chat can set."""

    tokens: int | None
    """The same in tokens: the fewest that reach it. ``None`` where no maximum is known."""


class StrategyInEffect(BaseModel):
    """How a chat is compacted, and who says so."""

    model_config = ConfigDict(frozen=True)

    value: Strategy
    source: LimitSource
    workspace: Strategy
    """The workspace's, which the chat has where neither it nor its starter chose."""


class ShareInEffect(BaseModel):
    """How much of a chat stays when it is compacted, and who says so."""

    model_config = ConfigDict(frozen=True)

    value: int
    """In percent of its messages as they are then."""

    source: LimitSource
    workspace: int
    """The workspace's, as :attr:`StrategyInEffect.workspace` is."""


class MaximumInEffect(BaseModel):
    """The most tokens a chat may use with one model, and who says so."""

    model_config = ConfigDict(frozen=True)

    value: int | None
    """``None`` where nobody set one and the model's window isn't known: there is no maximum,
    which is neither 0 nor a guess."""

    source: LimitSource | None
    """``None`` exactly where there is no maximum."""

    workspace: int | None
    """The workspace's, or ``None`` where it sets none."""

    ceiling: int | None
    """The most anyone in the chat can set: the lower of the workspace's and what the model can
    read, or ``None`` where neither is known."""


class ThreadLimits(BaseModel):
    """A chat's limits in effect with one model: what everyone in it sees alike (ADR-0113)."""

    model_config = ConfigDict(frozen=True)

    model: str | None
    """The name the maximum is kept under, which ``set_thread_setting`` takes: the model asked
    about, or the host's name for the agent's own. ``None`` where the host gave its own no
    name: no maximum can be set for it."""

    compact_auto: SwitchInEffect
    compact_at: PercentInEffect
    context_max: MaximumInEffect
    compact_how: StrategyInEffect = StrategyInEffect(
        value=DEFAULT_HOW, source="workspace", workspace=DEFAULT_HOW
    )
    compact_keep: ShareInEffect = ShareInEffect(
        value=DEFAULT_KEEP, source="workspace", workspace=DEFAULT_KEEP
    )
    unread: bool = False
    """Whether the settings couldn't be read. ``compact_auto`` is then off though nobody turned it
    off (lattice ADR-0051), and no message is refused by these (ADR-0115)."""


def limits_in_effect(
    chat: ThreadSettings,
    *,
    model: str | None,
    starter: SettingValues,
    workspace: SettingValues,
    window: ContextWindow,
    unread: bool = False,
) -> ThreadLimits:
    """A chat's limits in effect with ``model``.

    Each is the chat's own value if it has one, else its starter's, else the workspace's, and
    never past :func:`ceiling_of`, which a preference has none of. A value says it is the
    starter's only where theirs differs from the workspace's. What the starter set is not told
    where the chat has a value of its own.

    Args:
        chat: The chat's own values.
        model: The model's name, which the chat's maximum is looked up by.
        starter: What the settings answer for whoever started the chat; the workspace's again
            where no person did.
        workspace: What they answer for the workspace, with no person.
        window: What the model can read, or unknown.
        unread: Whether the settings answered that they couldn't be read.
    """
    auto, auto_source = _in_effect(
        chat.compact_auto,
        starter.compact_auto,
        workspace.compact_auto,
        ceiling_of("compact:auto", workspace, window),
    )
    at, at_source = _in_effect(
        chat.compact_at,
        starter.compact_at,
        workspace.compact_at,
        ceiling_of("compact:at", workspace, window),
    )
    ceiling = ceiling_of("context-max", workspace, window)
    most, most_source = _in_effect(
        None if model is None else chat.context_max.get(model),
        starter.context_max,
        workspace.context_max,
        ceiling,
    )
    own_keep = chat.compact_keep
    assert auto is not None, "a switch is always on or off"
    assert at is not None, "a start is always a number"
    return ThreadLimits(
        model=model,
        compact_auto=SwitchInEffect(
            value=bool(auto), source=auto_source, workspace=workspace.compact_auto
        ),
        compact_at=PercentInEffect(
            value=at,
            source=at_source,
            workspace=workspace.compact_at,
            tokens=None if most is None else -(-most * at // 100),
        ),
        context_max=MaximumInEffect(
            value=most,
            source=None if most is None else most_source,
            workspace=workspace.context_max,
            ceiling=ceiling.value,
        ),
        compact_how=StrategyInEffect(
            value=chat.compact_how or starter.compact_how,
            source=_whose(chat.compact_how, starter.compact_how, workspace.compact_how),
            workspace=workspace.compact_how,
        ),
        compact_keep=ShareInEffect(
            value=starter.compact_keep if own_keep is None else own_keep,
            source=_whose(own_keep, starter.compact_keep, workspace.compact_keep),
            workspace=workspace.compact_keep,
        ),
        unread=unread,
    )


def _whose(chat: object, starter: object, workspace: object) -> LimitSource:
    """Whose a preference in effect is: the nearest's of a chat, its starter and the workspace."""
    if chat is not None:
        return "chat"
    return "workspace" if starter == workspace else "starter"


def _in_effect(
    chat: int | None, starter: int | None, workspace: int | None, ceiling: Ceiling
) -> tuple[int | None, LimitSource]:
    """The first of a chat's, its starter's and the workspace's that is set, and whose it is.

    Where none is, or it goes past the ceiling, it is the ceiling, and whose that is.
    """
    source: LimitSource = "workspace"
    value = workspace
    if chat is not None:
        value, source = chat, "chat"
    elif starter is not None and starter != workspace:
        value, source = starter, "starter"
    if value is None or not ceiling.allows(value):
        return ceiling.value, ceiling.source
    return value, source


REPLY: Final = 4_096
"""The most tokens kept free for a reply (ADR-0115): what pydantic-ai asks for by default of a
model that refuses a request whose prompt and longest reply pass its window."""


def reply_room(maximum: int) -> int:
    """What a thread's maximum keeps free for a reply, in tokens: a twentieth, or :data:`REPLY`.

    A twentieth is what is above the latest start there can be, 95%, so a thread that compacts by
    itself is always due before it is full.
    """
    return min(REPLY, maximum // 20)


def least_maximum(tokens: int, *, replies: int = 1) -> int:
    """The least maximum that holds this many tokens and as many replies' room."""
    least = tokens + 1
    while (needs := tokens + replies * reply_room(least)) >= least:
        least = needs + 1
    return least


@dataclass(frozen=True)
class TooFull:
    """A thread that its next message, and room for a reply, wouldn't fit, in tokens."""

    used: int
    """What its last request used, as the provider counted it, with what people have changed of
    its summary since."""

    message: int
    """The next message, estimated."""

    maximum: int

    @property
    def reply(self) -> int:
        """What is kept free for a reply."""
        return reply_room(self.maximum)

    @property
    def needed(self) -> int:
        """The least maximum that would hold the message."""
        return least_maximum(self.used + self.message)

    def fits(self, freed: int) -> bool:
        """Whether the message and a reply would fit once this many tokens were freed."""
        return self.used + self.message + self.reply - freed < self.maximum

    def takes_one(self, freed: int) -> bool:
        """Whether some message would fit then: one that takes as much as is kept for a reply."""
        return self.used + 2 * self.reply - freed < self.maximum
