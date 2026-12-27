"""Settings: typed values a deployment, a tenant and a workspace each may only narrow.

A setting is named by a key of the integrations' form, such as ``connect-per-hour:freecad``, and
declared once, in a registry, with its kind (a whole number within bounds, or some of a set of
known names), its default, the lowest tier that may set it and a sentence that says what it is:
:data:`KNOWN_SETTINGS` is lattice's, and an application that adds its own passes
:func:`registry` one more :class:`Setting` (lattice ADR-0030).

A value is resolved through five layers: the registry's default, the operator's value in the
deployment's configuration, which replaces it, then the tenant's, the workspace's and, for a
setting that is meant for it, a person's own (lattice ADR-0051), each of which may only narrow the
one above it: a number may only be lowered, a subset only shrunk, a switch only turned off. A
:class:`Superset` is the one kind narrowed the other way: its names are what each layer asks for,
such as the tiers that need a person's approval, so a lower layer may only add to them, and the
layers resolve as their union (lattice ADR-0038). A value that would widen its layer is refused
where it is written, and clamped where it is read, so an operator who lowers a ceiling later wins
over every stored value at once.

A few settings are preferences: none of their values permits more than another, such as how a long
chat is compacted. For those the nearest layer that sets one decides, and no layer bounds the one
below it (lattice ADR-0052). Each setting says which it is, by its ``rule``.

Before a package acts on a setting, it asks a :class:`Settings`, or, for a person's own, a
:class:`PersonSettings`. grantr's adapter answers from its store; without one,
:class:`SettingsDefaults` answers the default, or the operator's value. A setting is never a
secret and never free text: no kind holds either.
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, Literal, Protocol, cast

from lattice_core.capabilities import EFFECTS as CAPABILITY_EFFECTS
from lattice_core.capabilities import TIERS as CAPABILITY_TIERS
from lattice_core.integrations import KEY

__all__ = [
    "APPROVE_TIERS",
    "APPROVE_WITHIN",
    "CHAT_NAME",
    "COMPACT_AT",
    "COMPACT_AUTO",
    "COMPACT_HOW",
    "COMPACT_KEEP",
    "CONNECTED_TOOLS",
    "CONNECTED_TOOL_RISKS",
    "CONTEXT_MAX",
    "KNOWN_SETTINGS",
    "RISKS",
    "TAINT_ASK",
    "TAINT_DENY",
    "TAINT_NARROW",
    "TIERS",
    "TURN_REQUESTS",
    "AmountMap",
    "Amounts",
    "Choice",
    "FailedRead",
    "IntRange",
    "Kind",
    "LayerRule",
    "PersonSettings",
    "Setting",
    "Settings",
    "SettingsDefaults",
    "Subset",
    "Superset",
    "Switch",
    "Tier",
    "Value",
    "context_max",
    "failed_read",
    "floor",
    "operator_layer",
    "registry",
]

Tier = Literal["operator", "tenant", "workspace", "person"]
"""Who sets a layer: the deployment's operator, in its configuration, a tenant's or a
workspace's admins, or a person, for themselves (lattice ADR-0051)."""

TIERS: Final[tuple[Tier, ...]] = ("operator", "tenant", "workspace", "person")
"""The tiers, from the one that may set the most to the one that may set the least."""


class AmountMap(Mapping[str, int]):
    """A whole number for each of some names: an :class:`Amounts` setting's value.

    It is immutable, hashable and canonical: its names are in order, so two with the same pairs
    are equal and hash alike. JSON carries it as an object.
    """

    def __init__(self, amounts: Mapping[str, int] | None = None) -> None:
        self._pairs = tuple(sorted((amounts or {}).items()))
        self._by_name = dict(self._pairs)

    def __getitem__(self, name: str) -> int:
        return self._by_name[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._by_name)

    def __len__(self) -> int:
        return len(self._pairs)

    def __hash__(self) -> int:
        return hash(self._pairs)

    def __repr__(self) -> str:
        return f"AmountMap({self._by_name!r})"


Value = bool | int | str | tuple[str, ...] | AmountMap
"""A setting's value: a switch's on or off, a whole number, a choice's name, a subset's names
(sorted), or a whole number for each of some names. A bool is a switch's alone: a number is never
one."""


@dataclass(frozen=True)
class IntRange:
    """A whole number from ``low`` to ``high``, both included, which a lower tier may only lower.

    Raises:
        ValueError: If ``low`` is above ``high``.
    """

    low: int
    high: int

    def __post_init__(self) -> None:
        if self.low > self.high:
            raise ValueError(f"a range runs up, not from {self.low} to {self.high}")

    def value(self, given: object) -> int:
        """The value given, if it is a whole number within the bounds.

        Raises:
            ValueError: Saying why it isn't.
        """
        if isinstance(given, bool) or not isinstance(given, int):
            raise ValueError("a whole number")
        if not self.low <= given <= self.high:
            raise ValueError(f"from {self.low} to {self.high}")
        return given

    def narrow(self, above: int, below: int) -> int:
        """The narrower of two values: the lower."""
        return min(above, below)

    def within(self, value: int, ceiling: int) -> bool:
        """Whether a value is no wider than its ceiling: no higher."""
        return value <= ceiling


@dataclass(frozen=True)
class Switch:
    """On or off, which a lower tier may only turn off."""

    def value(self, given: object) -> bool:
        """The value given, if it is on or off: a bool, never a number.

        Raises:
            ValueError: Saying why it isn't.
        """
        if not isinstance(given, bool):
            raise ValueError("on or off")
        return given

    def narrow(self, above: bool, below: bool) -> bool:
        """The narrower of two values: on only if both are."""
        return above and below

    def within(self, value: bool, ceiling: bool) -> bool:
        """Whether a value is no wider than its ceiling: on only where the ceiling is."""
        return ceiling or not value


@dataclass(frozen=True)
class Amounts:
    """A whole number for each of some names, which a lower tier may only lower.

    Such as the most tokens for each model, each from ``low`` to ``high``. A name may be absent:
    the layer says nothing of it. The names are free text of a known universe, such as
    ``openai/gpt-5.2``, and never part of a key.

    Raises:
        ValueError: If ``low`` is above ``high``.
    """

    universe: frozenset[str]
    low: int
    high: int

    def __post_init__(self) -> None:
        if self.low > self.high:
            raise ValueError(f"a range runs up, not from {self.low} to {self.high}")

    def value(self, given: object) -> AmountMap:
        """The amounts given, canonical, if each name is known and each is a number in bounds.

        Raises:
            ValueError: Saying why they aren't.
        """
        if not isinstance(given, Mapping):
            raise ValueError("a number for each of some names")
        pairs = cast("Mapping[object, object]", given)
        if not all(isinstance(name, str) for name in pairs):
            raise ValueError("a number for each of some names")
        if unknown := sorted(str(name) for name in pairs if name not in self.universe):
            raise ValueError(f"names it knows, not {', '.join(n[:64] for n in unknown[:5])}")
        amounts: dict[str, int] = {}
        for name, amount in pairs.items():
            if isinstance(amount, bool) or not isinstance(amount, int):
                raise ValueError("a whole number for each name")
            if not self.low <= amount <= self.high:
                raise ValueError(f"from {self.low} to {self.high} for each name")
            amounts[str(name)] = amount
        return AmountMap(amounts)

    def narrow(self, above: AmountMap, below: AmountMap) -> AmountMap:
        """The narrower of two values: for each name in either, the lower of those given."""
        return AmountMap(
            {
                name: min(amounts[name] for amounts in (above, below) if name in amounts)
                for name in {*above, *below}
            }
        )

    def within(self, value: AmountMap, ceiling: AmountMap) -> bool:
        """Whether a value is no wider than its ceiling, for each name the ceiling has."""
        return all(amount <= ceiling[name] for name, amount in value.items() if name in ceiling)


@dataclass(frozen=True)
class Subset:
    """Some of a set of known names, which a lower tier may only shrink."""

    universe: frozenset[str]

    def value(self, given: object) -> tuple[str, ...]:
        """The names given, sorted, if each is known and none is given twice.

        Raises:
            ValueError: Saying why it isn't.
        """
        return _names_given(self.universe, given)

    def narrow(self, above: tuple[str, ...], below: tuple[str, ...]) -> tuple[str, ...]:
        """The narrower of two values: the names in both."""
        return tuple(sorted(set(above) & set(below)))

    def within(self, value: tuple[str, ...], ceiling: tuple[str, ...]) -> bool:
        """Whether a value is no wider than its ceiling: none of its names are outside it."""
        return set(value) <= set(ceiling)


@dataclass(frozen=True)
class Superset:
    """Some of a set of known names that each tier asks for, which a lower tier may only add to.

    Its names are requirements, such as the capability tiers that need a person's approval: a
    layer narrows what may happen by asking more, so the layers resolve as their union, and the
    layer above's value is the least a lower one may set (lattice ADR-0038).
    """

    universe: frozenset[str]

    def value(self, given: object) -> tuple[str, ...]:
        """The names given, sorted, if each is known and none is given twice.

        Raises:
            ValueError: Saying why it isn't.
        """
        return _names_given(self.universe, given)

    def narrow(self, above: tuple[str, ...], below: tuple[str, ...]) -> tuple[str, ...]:
        """The narrower of two values: the names in either, since each asks for more."""
        return tuple(sorted(set(above) | set(below)))

    def within(self, value: tuple[str, ...], ceiling: tuple[str, ...]) -> bool:
        """Whether a value is no wider than the layer above's: it keeps every name of it."""
        return set(value) >= set(ceiling)


@dataclass(frozen=True)
class Choice:
    """One of some known names, none of which permits more than another (lattice ADR-0052).

    So there is no narrower one, and a setting of this kind is always a preference: its ``rule`` is
    ``"nearest"``.

    Raises:
        ValueError: If there are fewer than two, or one is given twice.
    """

    options: tuple[str, ...]
    """The names, in the order a page lists them."""

    def __post_init__(self) -> None:
        if len(self.options) < 2 or len(set(self.options)) != len(self.options):
            raise ValueError("a choice is between two names or more, each once")

    @property
    def universe(self) -> frozenset[str]:
        """The names, as the other kinds that have some call them."""
        return frozenset(self.options)

    def value(self, given: object) -> str:
        """The name given, if it is one of them.

        Raises:
            ValueError: Saying why it isn't.
        """
        if not isinstance(given, str) or given not in self.options:
            raise ValueError(f"one of {', '.join(self.options)}")
        return given


def _names_given(universe: frozenset[str], given: object) -> tuple[str, ...]:
    """The names given, sorted, if each is in the universe and none is given twice.

    Raises:
        ValueError: Saying why they aren't.
    """
    if not isinstance(given, list | tuple):
        raise ValueError("a list of names")
    names: list[object] = list(cast("list[object] | tuple[object, ...]", given))
    if not all(isinstance(name, str) for name in names) or len(set(names)) != len(names):
        raise ValueError("a list of names, each once")
    if unknown := sorted(str(name) for name in names if name not in universe):
        raise ValueError(f"names it knows, not {', '.join(n[:64] for n in unknown[:5])}")
    return tuple(sorted(str(name) for name in names))


Kind = IntRange | Switch | Amounts | Subset | Superset | Choice
"""What a setting's value is, and how a lower tier narrows it."""

type LayerRule = Literal["narrows", "nearest"]
"""How a setting's layers decide: each may only narrow the one above it, or the nearest that sets
one does, for a preference (lattice ADR-0052)."""

type Failure = Literal["floor", "base"]
"""What a failed read of a setting answers: its :func:`floor`, or its base, which is the
operator's value, or else the default."""


@dataclass(frozen=True)
class Setting:
    """One setting: its key, its kind, its default, the lowest tier that sets it, and what it is.

    Raises:
        ValueError: If the key isn't of the integrations' form, the description is empty, or the
            default isn't of the kind.
    """

    key: str
    kind: Kind
    default: Value
    lowest: Tier
    """The lowest tier that may set it: ``"operator"`` for configuration alone."""

    description: str
    """One sentence, for the admin who sets it."""

    labels: Mapping[str, str] = field(default_factory=dict[str, str])
    """What each of a subset's, superset's, choice's or amounts' names is, in words, for the admin
    who chooses them: such as a tool's risk. Each label names one of its universe's names."""

    fails_to: Failure = "floor"
    """What a read that can't reach its store answers (lattice ADR-0051): the setting's
    :func:`floor`, which is right for a permission and for a switch, since off is the harmless
    answer; or ``"base"`` for a number whose floor would refuse or compact everything, and for
    every preference, which has none."""

    rule: LayerRule = "narrows"
    """How its layers decide. ``"nearest"`` is for a preference alone: a setting none of whose
    values lets anyone do more, or costs more than another setting bounds."""

    def __post_init__(self) -> None:
        if not KEY.fullmatch(self.key):
            raise ValueError(f"a setting's key is a name or family:name, not {self.key!r}")
        if not self.description.strip():
            raise ValueError(f"{self.key} needs a description")
        if isinstance(self.kind, Choice) and self.rule != "nearest":
            raise ValueError(f"{self.key} is a choice, which no layer can narrow")
        if self.rule == "nearest" and self.fails_to != "base":
            raise ValueError(f"{self.key} is a preference, which has no floor to fail to")
        if isinstance(self.kind, Subset | Superset | Amounts | Choice) and (
            stray := sorted(set(self.labels) - self.kind.universe)
        ):
            raise ValueError(f"{self.key} labels names it doesn't have: {', '.join(stray)}")
        try:
            self.value(self.default)
        except ValueError as error:
            raise ValueError(f"{self.key}'s default isn't {error}") from None
        # Canonical, so a default given as a plain mapping is held as the layers hold theirs.
        object.__setattr__(self, "default", self.value(self.default))

    def value(self, given: object) -> Value:
        """The value given, canonical, if it is of the setting's kind.

        Raises:
            ValueError: Saying what a value of the kind is.
        """
        return self.kind.value(given)

    def narrow(self, above: Value, below: Value | None) -> Value:
        """A layer's value, narrowed by the one below it; unset below leaves it as it is.

        A number is the lower, a switch is on if both are, a subset's names are those in both, an
        amounts' each the lower, and a superset's names those in either. A preference is the one
        below, whatever is above it.
        """
        if below is None:
            return above
        if self.rule == "nearest" or isinstance(self.kind, Choice):
            return below
        if isinstance(self.kind, IntRange):
            return self.kind.narrow(_int(above), _int(below))
        if isinstance(self.kind, Switch):
            return self.kind.narrow(_flag(above), _flag(below))
        if isinstance(self.kind, Amounts):
            return self.kind.narrow(_amounts(above), _amounts(below))
        return self.kind.narrow(_names(above), _names(below))

    def within(self, value: Value, ceiling: Value) -> bool:
        """Whether a value narrows the layer above's, or equals it: never wider.

        The layer above's value is a ceiling for a number, a switch, amounts and a subset, and
        the least a superset may hold. Amounts are held to it for the names it has. Nothing bounds a
        preference.
        """
        if self.rule == "nearest" or isinstance(self.kind, Choice):
            return True
        if isinstance(self.kind, IntRange):
            return self.kind.within(_int(value), _int(ceiling))
        if isinstance(self.kind, Switch):
            return self.kind.within(_flag(value), _flag(ceiling))
        if isinstance(self.kind, Amounts):
            return self.kind.within(_amounts(value), _amounts(ceiling))
        return self.kind.within(_names(value), _names(ceiling))

    def kept(self, stored: object) -> Value:
        """A value stored under an earlier registry, as this one keeps it: never wider.

        A number is clamped into today's bounds: above them it is lowered to the highest, and
        below them raised to the lowest, which is a registry's deliberate widening; names this
        registry doesn't know are dropped, from a superset too, since none can be asked for, and
        from amounts, whose amounts are clamped as a number is; a value of another type isn't
        read at all, and is the setting's floor, or a preference's default, as is a choice this
        registry doesn't know. An admin's read flags each such value as clamped.
        """
        if isinstance(self.kind, IntRange):
            if isinstance(stored, bool) or not isinstance(stored, int):
                return floor(self)
            # Clamped into today's bounds. A registry that raises its lowest widens what it
            # permits on purpose: a value below it can't be honoured, and its lowest applies.
            return max(self.kind.low, min(self.kind.high, stored))
        if isinstance(self.kind, Switch):
            return stored if isinstance(stored, bool) else floor(self)
        if isinstance(self.kind, Amounts):
            return self._amounts_kept(self.kind, stored)
        if isinstance(self.kind, Choice):
            if isinstance(stored, str) and stored in self.kind.options:
                return stored
            return floor(self)
        if not isinstance(stored, list | tuple):
            return floor(self)
        names: list[object] = list(cast("list[object] | tuple[object, ...]", stored))
        if not all(isinstance(name, str) for name in names):
            return floor(self)
        return tuple(sorted({str(name) for name in names} & self.kind.universe))

    def _amounts_kept(self, kind: Amounts, stored: object) -> AmountMap:
        if not isinstance(stored, Mapping):
            return _amounts(floor(self))
        pairs = cast("Mapping[object, object]", stored)
        return AmountMap(
            {
                name: max(kind.low, min(kind.high, amount))
                for name, amount in pairs.items()
                if isinstance(name, str)
                and name in kind.universe
                and isinstance(amount, int)
                and not isinstance(amount, bool)
            }
        )

    def bound(self, value: Value, ceiling: Value) -> str:
        """What a ceiling allows, in words, of a value that is not :meth:`within` it.

        It completes "<key> ... here": ``may be at most 20``, ``may be off``, ``must keep
        outbound``, or, for amounts, ``may be at most 100 for a model``: the first name over.
        Call it only for a value that widens its ceiling.
        """
        if isinstance(self.kind, Superset):
            return f"must keep {_said(ceiling)}"
        if isinstance(self.kind, Switch):
            return f"may be {_said(ceiling)}"
        if isinstance(self.kind, Amounts):
            limits = _amounts(ceiling)
            name = next(
                name
                for name, amount in sorted(_amounts(value).items())
                if amount > limits.get(name, amount)
            )
            return f"may be at most {limits[name]} for {name}"
        return f"may be at most {_said(ceiling)}"

    def settable_by(self, tier: Tier) -> bool:
        """Whether a tier may set it: it, or one above it, is the lowest that may."""
        return TIERS.index(tier) <= TIERS.index(self.lowest)


def _int(value: Value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("a number's setting holds a number")
    return value


def _flag(value: Value) -> bool:
    if not isinstance(value, bool):
        raise TypeError("a switch's setting holds on or off")
    return value


def _said(value: Value) -> str:
    """A value as a refusal says it: a number, on or off, or names joined, or none."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, tuple):
        return ", ".join(value) or "none"
    return str(value)


def _amounts(value: Value) -> AmountMap:
    if not isinstance(value, AmountMap):
        raise TypeError("a setting of amounts holds amounts")
    return value


def _names(value: Value) -> tuple[str, ...]:
    if not isinstance(value, tuple):
        raise TypeError("a setting of names holds names")
    return value


def registry(*settings: Setting) -> Mapping[str, Setting]:
    """Return the settings by key, in the order given, read-only.

    Raises:
        ValueError: If two declare one key.
    """
    known: dict[str, Setting] = {}
    for setting in settings:
        if setting.key in known:
            raise ValueError(f"{setting.key} is declared twice")
        known[setting.key] = setting
    return MappingProxyType(known)


def _per_hour(app: str, title: str) -> Setting:
    return Setting(
        f"connect-per-hour:{app}",
        IntRange(0, 1000),
        default=30,
        lowest="workspace",
        description=(
            f"How many tries at code and network calls to a connected {title} a workspace may"
            " make an hour."
        ),
    )


RISKS: Final = MappingProxyType(
    {
        "read": "reads",
        "edit": "edits",
        "code": "runs code",
        "network": "downloads",
    }
)
"""Each tool's risk, as a connected app's vetted entry names it, in the words admin shows."""

CONNECTED_TOOL_RISKS: Final = MappingProxyType(
    {
        "freecad": MappingProxyType(
            {
                "create_document": "edit",
                "create_object": "edit",
                "delete_object": "edit",
                "edit_object": "edit",
                "execute_code": "code",
                "execute_code_async": "code",
                "get_async_status": "read",
                "get_object": "read",
                "get_objects": "read",
                "get_parts_list": "read",
                "get_rpc_status": "read",
                "get_view": "read",
                "list_documents": "read",
            }
        ),
        "blender": MappingProxyType(
            {
                "execute_blender_code": "code",
                "generate_3d": "network",
                "get_addon_status": "read",
                "get_scene_info": "read",
                "import_asset": "network",
                "look": "read",
                "search_assets": "network",
            }
        ),
    }
)
"""Each connected app's tools' risks, as its vetted entry names them; an artifactr test holds
them equal."""

CONNECTED_TOOLS: Final = MappingProxyType(
    {app: frozenset(risks) for app, risks in CONNECTED_TOOL_RISKS.items()}
)
"""Each connected app's tools a workspace may offer, by app: every tool its vetted entry in
artifactr.connect names but those that act on the runner's host. An artifactr test holds the
two lists equal, so a tool vetted later is added here too."""


def _tools(app: str, title: str) -> Setting:
    universe = CONNECTED_TOOLS[app]
    return Setting(
        f"connect-tools:{app}",
        Subset(universe),
        default=tuple(sorted(universe)),
        lowest="workspace",
        description=(
            f"Which of a connected {title}'s tools a workspace offers, of those its operator"
            " offers."
        ),
        labels={name: RISKS[risk] for name, risk in CONNECTED_TOOL_RISKS[app].items()},
    )


APPROVE_TIERS: Final = "approve:tiers"
"""The setting that names the capability tiers whose calls need a person's approval (lattice
RFC-0011's O5, ADR-0038)."""

_APPROVE_TIERS = Setting(
    APPROVE_TIERS,
    Superset(frozenset(CAPABILITY_TIERS)),
    default=("outbound", "run_code"),
    lowest="workspace",
    description=(
        "Which tiers of capability need a person's approval before an agent's call goes ahead;"
        " a tenant or workspace may add tiers, never take one away."
    ),
    labels={
        "read": "reads",
        "write": "writes",
        "run_code": "runs code",
        "outbound": "reaches outside",
    },
)

APPROVE_WITHIN: Final = "approve-within"
"""The setting that says how many minutes a new approval waits for an answer before it expires
(lattice RFC-0011, ADR-0038's amendment)."""

_APPROVE_WITHIN = Setting(
    APPROVE_WITHIN,
    IntRange(5, 10080),
    default=1440,
    lowest="workspace",
    description=(
        "How many minutes an approval waits for an answer before it expires and the call it"
        " holds is refused; a tenant or workspace may only shorten it."
    ),
)

TAINT_ASK: Final = "taint:ask"
"""The setting that names the tiers and effects a tainted caller's call needs a person's approval
for (lattice ADR-0049)."""

TAINT_NARROW: Final = "taint:narrow"
"""The setting that names the tiers and effects a tainted caller's call is narrowed for: it goes
ahead, but only where egress allows a tainted caller (lattice ADR-0049)."""

TAINT_DENY: Final = "taint:deny"
"""The setting that names the tiers and effects a tainted caller's call is refused for (lattice
ADR-0049)."""

_TAINT_NAMES: Final = frozenset((*CAPABILITY_TIERS, *CAPABILITY_EFFECTS))
_TAINT_LABELS: Final = {
    "read": "reads",
    "write": "writes",
    "run_code": "runs code",
    "outbound": "reaches outside",
    "reads_private": "reads private data",
    "reads_untrusted": "reads untrusted content",
    "sends_out": "sends data out",
}


def _taint(key: str, verdict: str, default: tuple[str, ...]) -> Setting:
    return Setting(
        key,
        Superset(_TAINT_NAMES),
        default=default,
        lowest="workspace",
        description=(
            f"Which tiers and effects of capability a tainted caller's call is {verdict} for,"
            " once it has read untrusted content; a tenant or workspace may add names, never"
            " take one away."
        ),
        labels=_TAINT_LABELS,
    )


_TAINT_ASK = _taint(
    TAINT_ASK, "held for a person's approval", ("outbound", "run_code", "sends_out")
)
_TAINT_NARROW = _taint(TAINT_NARROW, "narrowed", ())
_TAINT_DENY = _taint(TAINT_DENY, "refused", ())

CHAT_NAME: Final = "chat:name"
"""The setting that says whether a new chat is named by itself, by a small model that reads what
began it (artifactr ADR-0123): on by default, and a tenant, a workspace or a person may turn it
off, never on again."""

COMPACT_AUTO: Final = "compact:auto"
"""The setting that says whether a long chat is compacted by itself (lattice ADR-0051, RFC-0018's
amendment)."""

COMPACT_AT: Final = "compact:at"
"""The setting that says how much of a chat's maximum it may use, in percent, before it is
compacted (lattice ADR-0051, RFC-0018's amendment)."""

COMPACT_HOW: Final = "compact:how"
"""The setting that says which strategy a long chat is compacted by (artifactr ADR-0116): a
preference, which the nearest layer decides (lattice ADR-0052)."""

COMPACT_KEEP: Final = "compact:keep"
"""The setting that says how much of a chat stays when it is compacted, in percent of its messages
(artifactr ADR-0116): a preference, as ``compact:how`` is."""

TURN_REQUESTS: Final = "turn-requests"
"""The setting that says the most requests to the model one turn of a chat may make, across its
pauses (artifactr ADR-0119): the operator's value is the ceiling, and a tenant, a workspace or a
person may only lower it."""

CONTEXT_MAX: Final = "context-max"
"""The setting that says the most tokens a chat may use, for each model (lattice ADR-0051,
RFC-0018's amendment). An application declares it over its models with :func:`context_max`."""

_CHAT_NAME = Setting(
    CHAT_NAME,
    Switch(),
    default=True,
    lowest="person",
    description=(
        "Whether a new chat is named by itself, from what began it; a tenant, a workspace or a"
        " person may turn it off, never on again."
    ),
)

_COMPACT_AUTO = Setting(
    COMPACT_AUTO,
    Switch(),
    default=True,
    lowest="person",
    description=(
        "Whether a long chat is compacted by itself; a tenant, a workspace or a person may turn"
        " it off, never on again."
    ),
)

_COMPACT_AT = Setting(
    COMPACT_AT,
    IntRange(20, 95),
    default=80,
    lowest="person",
    description=(
        "How much of a chat's maximum, in percent, it may use before it is compacted; a tenant, a"
        " workspace or a person may only make it earlier."
    ),
    fails_to="base",
)


_COMPACT_HOW = Setting(
    COMPACT_HOW,
    Choice(("newest", "fade", "words")),
    default="newest",
    lowest="person",
    description=(
        "How a long chat is compacted; the nearest of a person, a workspace and a tenant that"
        " chooses decides, and a chat may have its own."
    ),
    fails_to="base",
    rule="nearest",
    labels={
        "newest": "The newest part stays whole, and what is older is summarized",
        "fade": (
            "The newest part stays whole, the part before it without its tool results, and what"
            " is older is summarized"
        ),
        "words": "Old tool results are left out, and nothing is ever summarized",
    },
)

_COMPACT_KEEP = Setting(
    COMPACT_KEEP,
    IntRange(10, 60),
    default=40,
    lowest="person",
    description=(
        "How much of a chat's messages, in percent, stays when it is compacted; the nearest of a"
        " person, a workspace and a tenant that sets it decides, and a chat may have its own."
    ),
    fails_to="base",
    rule="nearest",
)

_TURN_REQUESTS = Setting(
    TURN_REQUESTS,
    IntRange(1, 1000),
    default=50,
    lowest="person",
    description=(
        "The most requests to the model one turn of a chat may make before it stops and keeps"
        " its work; a tenant, a workspace or a person may only lower it."
    ),
    fails_to="base",
)


def context_max(models: Iterable[str], *, high: int, low: int = 1) -> Setting:
    """``context-max``, for the settings registry, over the models an application offers.

    Each model's number is the most tokens a chat with it may use, from ``low`` to ``high``, which
    a tenant, a workspace and a person may each only lower. It is empty by default: with no number
    for a model, the model's own maximum stands. A model is a name of its universe and not part of
    the key, since a model's name, as ``openai/gpt-5.2``, may hold what a key can't. A failed read
    answers the operator's value, or the default: the floor would refuse every message.
    """
    return Setting(
        CONTEXT_MAX,
        Amounts(frozenset(models), low=low, high=high),
        default=AmountMap(),
        lowest="person",
        description=(
            "The most tokens a chat may use, for each model; a tenant, a workspace or a person"
            " may only lower it."
        ),
        fails_to="base",
    )


KNOWN_SETTINGS: Final = registry(
    _per_hour("freecad", "FreeCAD"),
    _per_hour("blender", "Blender"),
    _tools("freecad", "FreeCAD"),
    _tools("blender", "Blender"),
    _APPROVE_TIERS,
    _APPROVE_WITHIN,
    _TAINT_ASK,
    _TAINT_NARROW,
    _TAINT_DENY,
    _CHAT_NAME,
    _COMPACT_AUTO,
    _COMPACT_AT,
    _COMPACT_HOW,
    _COMPACT_KEEP,
    _TURN_REQUESTS,
)
"""lattice's settings. A connected app vetted later adds its own ``connect-per-hour:<app>`` and
``connect-tools:<app>``; an application with ``admin_high`` capabilities adds
:func:`lattice_core.approvals.admin_high_approvers`'s, and one with models adds
:func:`context_max`'s."""


def operator_layer(
    known: Mapping[str, Setting], given: Mapping[str, object]
) -> Mapping[str, Value]:
    """The operator's values, canonical, checked against the registry as the deployment starts.

    Raises:
        ValueError: If a key isn't declared, or a value isn't of its setting's kind.
    """
    layer: dict[str, Value] = {}
    for key, value in given.items():
        setting = known.get(key)
        if setting is None:
            raise ValueError(f"sets a setting no registry declares: {key}")
        try:
            layer[key] = setting.value(value)
        except ValueError as error:
            raise ValueError(f"{key} is {error}") from None
    return MappingProxyType(layer)


class Settings(Protocol):
    """A setting's value in a tenant's workspace: the port its package asks, each time it acts.

    An implementation that can't read its store answers what the setting declares in
    ``fails_to``: by default its :func:`floor`, its kind's lowest number, no names of a subset,
    or every name of a superset, so a failure never widens what a workspace may do; or, for a
    setting that says ``"base"``, :func:`failed_read`'s. Its arguments are positional, so an
    implementation names them as it likes.

    Raises:
        KeyError: For a key no registry it knows declares.
    """

    async def value(self, tenant_id: str, workspace_id: str | None, key: str, /) -> Value:
        """Return the setting's value in the tenant's workspace, or the tenant's, given none.

        A tenant-wide command is called with no workspace (lattice ADR-0044): its value is the
        tenant's, narrowed by no workspace's.
        """
        ...


class PersonSettings(Protocol):
    """Several settings' values for a person in a tenant's workspace: the port a chat asks.

    A person's own settings are the layer below the workspace's (lattice ADR-0051). The port
    answers each key's value with that layer applied, in one call, since a chat asks before every
    turn. It fails as :class:`Settings` does: each key answers what its setting declares. It says
    that it did by answering a :class:`FailedRead`, since a switch that is off because nobody could
    read it isn't one that somebody turned off.

    Raises:
        KeyError: For a key no registry it knows declares.
    """

    async def values(
        self,
        tenant_id: str,
        workspace_id: str | None,
        person_id: str | None,
        keys: Sequence[str],
        /,
    ) -> Mapping[str, Value]:
        """Return each key's value for the person in the tenant's workspace.

        With no person, the layer is the workspace's alone, as for a chat no person started or
        whose starter has left; with no workspace, it is the tenant's.
        """
        ...


class FailedRead(dict[str, Value]):
    """What a :class:`PersonSettings` answers while it can't read its store (lattice ADR-0051).

    It holds what each key's setting declares for that, as any answer does, so whoever needs only
    the values reads them as before. Whoever must not take them for somebody's choice, as before a
    message is refused, asks whether the answer is one of these. A port that answers a plain
    mapping instead is taken at its word.
    """


class SettingsDefaults:
    """Each setting's default, or the operator's value, everywhere: the answer without a store.

    It implements :class:`Settings` and :class:`PersonSettings`.

    Args:
        known: The settings it knows; :data:`KNOWN_SETTINGS` if omitted.
        operator: The operator's values, by key, which replace the defaults.

    Raises:
        ValueError: If the operator sets a key ``known`` doesn't declare, or a value of the
            wrong kind.
    """

    def __init__(
        self,
        known: Mapping[str, Setting] = KNOWN_SETTINGS,
        operator: Mapping[str, object] = MappingProxyType({}),
    ) -> None:
        self._known = known
        self._operator = operator_layer(known, operator)

    async def value(self, _tenant_id: str, _workspace_id: str | None, key: str, /) -> Value:
        """Return the operator's value, or the default."""
        return self._operator.get(key, self._known[key].default)

    async def values(
        self,
        _tenant_id: str,
        _workspace_id: str | None,
        _person_id: str | None,
        keys: Sequence[str],
        /,
    ) -> Mapping[str, Value]:
        """Return each key's operator's value, or default: no layer below it exists here."""
        return {key: self._operator.get(key, self._known[key].default) for key in keys}


def floor(setting: Setting) -> Value:
    """The narrowest value a setting may have: what an unreadable store answers by default.

    A number's lowest, a switch's off, a subset's no names, a superset's every name (an
    unreadable store asks for everything) and amounts' lowest for every name. A preference has none
    that is narrower than another, so its default stands in.
    """
    if setting.rule == "nearest" or isinstance(setting.kind, Choice):
        return setting.default
    if isinstance(setting.kind, IntRange):
        return setting.kind.low
    if isinstance(setting.kind, Switch):
        return False
    if isinstance(setting.kind, Amounts):
        return AmountMap(dict.fromkeys(setting.kind.universe, setting.kind.low))
    return tuple(sorted(setting.kind.universe)) if isinstance(setting.kind, Superset) else ()


def failed_read(setting: Setting, operator: Value | None) -> Value:
    """What a read that can't reach its store answers, as the setting declares (ADR-0051).

    Its :func:`floor`, or, where it says ``"base"``, the operator's value, else the default.
    """
    if setting.fails_to == "floor":
        return floor(setting)
    return setting.default if operator is None else operator
