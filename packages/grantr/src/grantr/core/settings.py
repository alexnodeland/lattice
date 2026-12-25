"""Settings, narrowed: how five layers decide a setting's value in a workspace (lattice ADR-0030).

A setting's default is the registry's, which the operator's value, in the deployment's
configuration, replaces. A tenant's admins, then a workspace's and, for a setting meant for it, a
person's own (lattice ADR-0051, grantr ADR-0044) may each only narrow the layer above: a number
lowered, a switch turned off, amounts lowered for each name, a subset shrunk, a superset added to
(lattice ADR-0038). A preference is the one exception: the nearest layer that sets it decides, and
nothing bounds it (lattice ADR-0052). A person's layer is stored per tenant, not per workspace, and
is what the admin's reads never show. A stored value that would widen its layer, after the operator
lowered the ceiling under it, is kept but clamped: the narrower wins, and the value is shown as
clamped. A value a changed registry no longer takes is kept narrowed to it, never widened, and a
stored key no registry declares any more is never applied, and is listed as unknown.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr

from grantr.core.subjects import Subject
from lattice_core.settings import (
    AmountMap,
    Amounts,
    Choice,
    IntRange,
    LayerRule,
    Setting,
    Superset,
    Switch,
    Tier,
    Value,
)

type Wire = StrictBool | StrictInt | StrictStr | list[StrictStr] | dict[StrictStr, StrictInt]
"""A setting's value as JSON carries it: on or off, a whole number, a choice's name, names
(sorted), or a whole number for each of some names, as an object. Each is strict: a switch's True
is never read as the number 1, and a string is never read as a number."""


def wire(value: Value) -> Wire:
    """A value as JSON carries it."""
    if isinstance(value, tuple):
        return list(value)
    return dict(value) if isinstance(value, AmountMap) else value


class SettingRow(BaseModel):
    """One level's setting as stored: its value (``None`` once unset), version, who and when.

    Unsetting keeps the row, with no value, so its version keeps counting and a client that read
    an older one is told it is stale.
    """

    model_config = ConfigDict(frozen=True)

    value: Wire | None
    version: int
    by: Subject
    at: datetime
    """When it was set: its audit entry's time."""

    profile_version: str | None = None
    """The profile it was set under, for a later rollback to judge it by; none yet."""


@dataclass(frozen=True)
class SettingLayers:
    """The stored layers of a person's settings in a tenant's workspace, each by key."""

    tenant: dict[str, SettingRow]
    workspace: dict[str, SettingRow]
    """The workspace's rows; none when no workspace was asked for."""

    person: dict[str, SettingRow]
    """The person's rows in the tenant; none when no person was asked for."""


class SettingLayer(BaseModel):
    """One level's setting as an admin reads it."""

    model_config = ConfigDict(frozen=True)

    value: Wire
    version: int
    by: Subject
    at: datetime
    clamped: bool
    """Whether a layer above has since narrowed below it, so the narrower applies instead."""


class SettingKind(BaseModel):
    """What a setting's value is: a number, a switch, a number for each name, some names, or one.

    A number is whole and within bounds. A ``subset``'s names are what a layer allows, so a
    lower layer may only take names out; a ``superset``'s are what a layer asks for, so a lower
    layer may only add names (lattice ADR-0038). A ``switch`` is on or off, and a lower layer may
    only turn it off; ``amounts`` is a number from ``low`` to ``high`` for each of some names,
    such as a model's, which a lower layer may only lower (lattice ADR-0051). A ``choice`` is one of
    its ``universe``'s names, which stands in the order to list them in (lattice ADR-0052).
    """

    model_config = ConfigDict(frozen=True)

    type: Literal["int_range", "switch", "amounts", "subset", "superset", "choice"]
    low: int | None = None
    high: int | None = None
    universe: list[str] | None = None
    labels: dict[str, str] | None = None
    """What each of a subset's, superset's, choice's or amounts' names is, in words, where the
    registry says: such as a tool's risk."""

    rule: LayerRule = "narrows"
    """How the layers decide: each may only narrow the one above it, or, for a preference, the
    nearest that sets one does, and nothing bounds it (lattice ADR-0052)."""


class SettingState(BaseModel):
    """A setting as an admin reads it, on the tenant or in a workspace."""

    model_config = ConfigDict(frozen=True)

    key: str
    description: str
    kind: SettingKind
    default: Wire
    lowest: Tier
    """The lowest tier that may set it: ``operator`` for configuration alone."""

    operator: Wire | None
    """The operator's value, which replaces the default; ``None`` if it sets none."""

    tenant: SettingLayer | None
    """The tenant's setting; ``None`` if unset."""

    workspace: SettingLayer | None
    """The workspace's setting; ``None`` if unset, and on the tenant."""

    version: int
    """The version of this level's setting, which a change names: 0 if it was never set."""

    ceiling: Wire
    """The widest value this level may set: the layer above's. A number may be no higher and a
    subset may name no more, and a superset must keep each of its names. It bounds no preference:
    there it is what applies where this level sets none."""

    ceiling_set_by: Literal["default", "operator", "tenant"]
    """Which layer the ceiling is."""

    effective: Wire
    """Its value in the workspace; on the tenant, in a workspace that sets nothing."""


class SettingsView(BaseModel):
    """Every setting as an admin reads it, and the stored keys no registry declares any more."""

    model_config = ConfigDict(frozen=True)

    settings: list[SettingState]
    unknown: list[str]
    """Keys set here that no setting declares: never applied."""


def stored(setting: Setting, row: SettingRow | None) -> Value | None:
    """A row's value as the registry keeps it now, or ``None`` if it is unset.

    A value an earlier registry took is never widened by a change of the registry: a number is
    clamped into today's bounds, names it no longer knows are dropped, and a value of another
    type is the setting's floor.
    """
    if row is None or row.value is None:
        return None
    return setting.kept(row.value)


def kind(setting: Setting) -> SettingKind:
    """A setting's kind, as JSON carries it."""
    of, rule = setting.kind, setting.rule
    if isinstance(of, IntRange):
        return SettingKind(type="int_range", low=of.low, high=of.high, rule=rule)
    if isinstance(of, Switch):
        return SettingKind(type="switch", rule=rule)
    labels = dict(setting.labels)
    if isinstance(of, Choice):
        return SettingKind(type="choice", universe=list(of.options), labels=labels, rule=rule)
    names = sorted(of.universe)
    if isinstance(of, Amounts):
        return SettingKind(
            type="amounts", low=of.low, high=of.high, universe=names, labels=labels, rule=rule
        )
    return SettingKind(
        type="superset" if isinstance(of, Superset) else "subset",
        universe=names,
        labels=labels,
        rule=rule,
    )


def state(
    setting: Setting,
    *,
    operator: Value | None,
    tenant: SettingRow | None,
    workspace: SettingRow | None,
    in_workspace: bool,
) -> SettingState:
    """A setting's state on the tenant, or in a workspace, worked out from its layers."""
    base = setting.default if operator is None else operator
    on_tenant_value = stored(setting, tenant)
    on_tenant = setting.narrow(base, on_tenant_value)
    in_workspace_value = stored(setting, workspace) if in_workspace else None
    effective = setting.narrow(on_tenant, in_workspace_value)
    if in_workspace:
        ceiling = on_tenant
        set_by = "tenant" if on_tenant_value is not None and on_tenant != base else _top(operator)
        version = 0 if workspace is None else workspace.version
    else:
        ceiling, set_by = base, _top(operator)
        version = 0 if tenant is None else tenant.version
    return SettingState(
        key=setting.key,
        description=setting.description,
        kind=kind(setting),
        default=wire(setting.default),
        lowest=setting.lowest,
        operator=None if operator is None else wire(operator),
        tenant=_layer(setting, tenant, on_tenant_value, base),
        workspace=_layer(setting, workspace, in_workspace_value, on_tenant)
        if in_workspace
        else None,
        version=version,
        ceiling=wire(ceiling),
        ceiling_set_by=set_by,
        effective=wire(effective),
    )


def _top(operator: Value | None) -> Literal["default", "operator"]:
    return "default" if operator is None else "operator"


def _layer(
    setting: Setting, row: SettingRow | None, value: Value | None, above: Value
) -> SettingLayer | None:
    """A level's row as an admin reads it: what was set, and whether something else applies.

    It is clamped when a layer above has since narrowed below it, or when today's registry
    keeps it as something other than what was set.
    """
    if row is None or row.value is None or value is None:
        return None
    return SettingLayer(
        value=row.value,
        version=row.version,
        by=row.by,
        at=row.at,
        clamped=_differs(value, row.value) or not setting.within(value, above),
    )


def _differs(kept: Value, stored: Wire) -> bool:
    """Whether what applies of a row differs from what was set: names compared as a set."""
    if isinstance(kept, tuple):
        return not isinstance(stored, list) or set(kept) != set(stored)
    if isinstance(kept, AmountMap):
        return not isinstance(stored, dict) or dict(kept) != stored
    return same(kept, stored) is False


def same(one: Wire | Value | None, other: Wire | Value | None) -> bool:
    """Whether two values are the same: a switch's True is never the number 1."""
    return type(one) is type(other) and one == other


def resolved(
    setting: Setting,
    *,
    operator: Value | None,
    tenant: SettingRow | None,
    workspace: SettingRow | None,
    person: SettingRow | None,
) -> Value:
    """A setting's value for a person: each layer narrows the one above it, as stored today.

    A layer that isn't there, or is unset, leaves the one above as it is. A person's row holds in
    every workspace of the tenant, so a workspace that narrowed since it was written clamps it
    here, and so does an operator who lowered the ceiling: the narrower wins (lattice ADR-0051). For
    a preference, the nearest layer that sets one wins (lattice ADR-0052).
    """
    value = setting.default if operator is None else operator
    for row in (tenant, workspace, person):
        value = setting.narrow(value, stored(setting, row))
    return value


class PersonSettingState(BaseModel):
    """A setting as a person reads their own: the ceiling their tenant sets, and their own row.

    It names no workspace's value and no other person's, and an admin reads none of it (grantr
    ADR-0044).
    """

    model_config = ConfigDict(frozen=True)

    key: str
    description: str
    kind: SettingKind
    default: Wire
    person: SettingLayer | None
    """The person's own setting; ``None`` if unset."""

    version: int
    """The version of the person's setting, which a change names: 0 if it was never set."""

    ceiling: Wire
    """The widest value the person may set: the operator's, narrowed by the tenant's. It bounds no
    preference: there it is what applies where they set none."""

    ceiling_set_by: Literal["default", "operator", "tenant"]
    """Which layer the ceiling is."""

    effective: Wire
    """The person's value in the tenant, before any workspace narrows it."""


class PersonSettingsView(BaseModel):
    """Every setting a person may set, as they read their own."""

    model_config = ConfigDict(frozen=True)

    settings: list[PersonSettingState]


def person_state(
    setting: Setting,
    *,
    operator: Value | None,
    tenant: SettingRow | None,
    person: SettingRow | None,
) -> PersonSettingState:
    """A setting as its person reads it, worked out from the layers above and their own."""
    base = setting.default if operator is None else operator
    on_tenant_value = stored(setting, tenant)
    on_tenant = setting.narrow(base, on_tenant_value)
    own = stored(setting, person)
    return PersonSettingState(
        key=setting.key,
        description=setting.description,
        kind=kind(setting),
        default=wire(setting.default),
        person=_layer(setting, person, own, on_tenant),
        version=0 if person is None else person.version,
        ceiling=wire(on_tenant),
        ceiling_set_by="tenant"
        if on_tenant_value is not None and not same(on_tenant, base)
        else _top(operator),
        effective=wire(setting.narrow(on_tenant, own)),
    )
