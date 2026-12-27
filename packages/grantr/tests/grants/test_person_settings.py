"""A person's own settings: the layer below the workspace's (lattice ADR-0051, grantr ADR-0044).

Each test that takes ``storage`` runs against memory, SQLite and PostgreSQL, as its owner and as a
role its row-level security holds.
"""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any, cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from grantr.core import (
    AuditFilter,
    Forbidden,
    Invalid,
    PersonSettingSet,
    Resource,
    ServicePrincipal,
    Stale,
    User,
)
from grantr.grants import Grants, InMemoryStorage, Storage
from lattice_core.settings import (
    CHAT_NAME,
    COMPACT_AT,
    COMPACT_AUTO,
    COMPACT_HOW,
    COMPACT_KEEP,
    CONTEXT_MAX,
    KNOWN_SETTINGS,
    TURN_REQUESTS,
    AmountMap,
    Choice,
    FailedRead,
    Setting,
    context_max,
    registry,
)
from tests.catalogs import ARTIFACTR, PORTALR, REFLEXR
from tests.grants.conftest import ALICE, ROOT

BOB = User(id="bob")
"""acme's w1's admin."""

CAROL = User(id="carol")
"""acme's w1's editor."""

ERIN = User(id="erin")
"""A member of acme with no role in a workspace."""

DAVE = User(id="dave")
"""globex's owner."""

MALLORY = User(id="mallory")
"""No tenant's member."""

SERVICE = ServicePrincipal(id="svc")

W1 = Resource(kind="workspace", workspace="w1")
FAST, GPT = "anthropic/fast", "openai/gpt-5.2"
SPREAD = registry(*KNOWN_SETTINGS.values(), context_max([FAST, GPT], high=200_000))
SET_ONLY = AuditFilter(types=frozenset({"person_setting_set"}))
LIMIT = "connect-per-hour:freecad"


async def _grants(storage: Storage, **options: Any) -> Grants:
    options.setdefault("settings", SPREAD)
    grants = Grants(storage, catalogs=[ARTIFACTR, REFLEXR, PORTALR], **options)
    await grants.first_operator(ROOT.id)
    await grants.create_tenant("acme", owner=ALICE.id, by=ROOT)
    for member in (BOB, CAROL, ERIN, SERVICE):
        await grants.add_member("acme", member, by=ALICE)
    await grants.grant("acme", "admin", on=W1, to=BOB, by=ALICE)
    await grants.grant("acme", "editor", on=W1, to=CAROL, by=ALICE)
    await grants.create_tenant("globex", owner=DAVE.id, by=ROOT)
    return grants


async def _mine(grants: Grants, person: User, key: str, tenant: str = "acme") -> Any:
    [state] = [
        s for s in (await grants.person_settings(tenant, by=person)).settings if s.key == key
    ]
    return state


async def _got(grants: Grants, person: str | None, key: str, workspace: str | None = "w1") -> Any:
    return (await grants.values("acme", workspace, person, [key]))[key]


# ─── the layers ───────────────────────────────────────────────────────────────────────────


async def test_a_persons_value_narrows_what_their_workspace_does(storage: Storage) -> None:
    grants = await _grants(storage, operator_settings={COMPACT_AT: 90})
    await grants.set_setting("acme", COMPACT_AT, 70, by=ALICE)
    await grants.set_setting("acme", COMPACT_AT, 60, workspace="w1", by=BOB)
    assert await _got(grants, "carol", COMPACT_AT) == 60
    state = await grants.set_person_setting("acme", COMPACT_AT, 50, by=CAROL)
    assert (state.effective, state.ceiling, state.ceiling_set_by) == (50, 70, "tenant")
    assert await _got(grants, "carol", COMPACT_AT) == 50
    assert await _got(grants, "erin", COMPACT_AT) == 60, "another person's, by the workspace's"
    assert await _got(grants, None, COMPACT_AT) == 60, "no person: the workspace's"
    assert await _got(grants, "carol", COMPACT_AT, workspace="w2") == 50, "the tenant's, narrowed"
    assert await _got(grants, "carol", COMPACT_AT, workspace=None) == 50
    unset = await grants.set_person_setting("acme", COMPACT_AT, None, by=CAROL)
    assert unset.person is None
    assert await _got(grants, "carol", COMPACT_AT) == 60


async def test_a_person_may_only_narrow_what_their_tenant_allows(storage: Storage) -> None:
    grants = await _grants(storage, operator_settings={COMPACT_AT: 90})
    with pytest.raises(Invalid, match="compact:at may be at most 90 here: the operator's value"):
        await grants.set_person_setting("acme", COMPACT_AT, 91, by=CAROL)
    await grants.set_setting("acme", COMPACT_AT, 70, by=ALICE)
    with pytest.raises(Invalid, match="compact:at may be at most 70 here: the tenant's value"):
        await grants.set_person_setting("acme", COMPACT_AT, 80, by=CAROL)
    await grants.set_setting("acme", COMPACT_AUTO, False, by=ALICE)
    with pytest.raises(Invalid, match="compact:auto may be off here: the tenant's value"):
        await grants.set_person_setting("acme", COMPACT_AUTO, True, by=CAROL)
    await grants.set_setting("acme", CONTEXT_MAX, {FAST: 100_000}, by=ALICE)
    with pytest.raises(Invalid, match=f"context-max may be at most 100000 for {FAST} here"):
        await grants.set_person_setting("acme", CONTEXT_MAX, {FAST: 100_001}, by=CAROL)
    state = await grants.set_person_setting("acme", CONTEXT_MAX, {FAST: 5, GPT: 9}, by=CAROL)
    assert state.effective == {FAST: 5, GPT: 9}, "a name the tenant says nothing of is free"
    assert (await _mine(grants, CAROL, COMPACT_AUTO)).person is None, "the refused wrote nothing"


async def test_a_persons_preference_is_theirs_whatever_the_layers_above_chose(
    storage: Storage,
) -> None:
    """None of its values lets anyone do more, so nothing bounds it (lattice ADR-0052)."""
    drink = Setting(
        "drink",
        Choice(("tea", "coffee", "water")),
        default="tea",
        lowest="person",
        description="What to drink.",
        fails_to="base",
        rule="nearest",
    )
    grants = await _grants(storage, settings=registry(drink), operator_settings={"drink": "coffee"})
    assert await _got(grants, "carol", "drink") == "coffee"
    await grants.set_setting("acme", "drink", "tea", by=ALICE)
    in_w1 = await grants.set_setting("acme", "drink", "coffee", workspace="w1", by=BOB)
    assert (in_w1.effective, in_w1.ceiling) == ("coffee", "tea")
    state = await grants.set_person_setting("acme", "drink", "water", by=CAROL)
    assert (state.effective, state.kind.rule) == ("water", "nearest")
    assert await _got(grants, "carol", "drink") == "water"
    assert await _got(grants, "erin", "drink") == "coffee", "another's is the workspace's"
    with pytest.raises(Invalid, match="drink is one of tea, coffee, water"):
        await grants.set_person_setting("acme", "drink", "juice", by=CAROL)
    await grants.set_person_setting("acme", "drink", None, by=CAROL)
    assert await _got(grants, "carol", "drink") == "coffee"


async def test_each_kind_is_switched_lowered_or_narrowed_by_a_person(storage: Storage) -> None:
    grants = await _grants(storage)
    assert await _got(grants, "carol", COMPACT_AUTO) is True
    await grants.set_person_setting("acme", COMPACT_AUTO, False, by=CAROL)
    assert await _got(grants, "carol", COMPACT_AUTO) is False
    assert await _got(grants, "erin", COMPACT_AUTO) is True
    await grants.set_person_setting("acme", CONTEXT_MAX, {GPT: 64_000}, by=CAROL)
    assert await _got(grants, "carol", CONTEXT_MAX) == AmountMap({GPT: 64_000})
    assert await _got(grants, "erin", CONTEXT_MAX) == AmountMap()


async def test_a_workspace_that_narrowed_later_clamps_a_persons_value(storage: Storage) -> None:
    grants = await _grants(storage)
    await grants.set_person_setting("acme", COMPACT_AT, 70, by=CAROL)
    await grants.set_person_setting("acme", COMPACT_AUTO, True, by=CAROL)
    await grants.set_person_setting("acme", CONTEXT_MAX, {FAST: 90_000}, by=CAROL)
    await grants.set_setting("acme", COMPACT_AT, 40, workspace="w1", by=BOB)
    await grants.set_setting("acme", COMPACT_AUTO, False, workspace="w1", by=BOB)
    await grants.set_setting("acme", CONTEXT_MAX, {FAST: 30_000}, workspace="w1", by=BOB)
    assert await _got(grants, "carol", COMPACT_AT) == 40
    assert await _got(grants, "carol", COMPACT_AUTO) is False
    assert await _got(grants, "carol", CONTEXT_MAX) == AmountMap({FAST: 30_000})
    assert await _got(grants, "carol", COMPACT_AT, workspace="w2") == 70, "another workspace's"
    state = await _mine(grants, CAROL, COMPACT_AT)
    assert (state.person.value, state.person.clamped, state.effective) == (70, False, 70)


async def test_a_lowered_operator_ceiling_wins_over_what_a_person_stored(storage: Storage) -> None:
    grants = await _grants(storage, operator_settings={COMPACT_AT: 90})
    await grants.set_person_setting("acme", COMPACT_AT, 85, by=CAROL)
    await grants.set_person_setting("acme", CONTEXT_MAX, {FAST: 150_000}, by=CAROL)
    await grants.set_person_setting("acme", COMPACT_AUTO, True, by=CAROL)
    lower = Grants(
        storage,
        catalogs=[ARTIFACTR],
        settings=SPREAD,
        operator_settings={COMPACT_AT: 30, COMPACT_AUTO: False, CONTEXT_MAX: {FAST: 10_000}},
    )
    got = await lower.values("acme", "w1", "carol", [COMPACT_AT, COMPACT_AUTO, CONTEXT_MAX])
    assert got == {COMPACT_AT: 30, COMPACT_AUTO: False, CONTEXT_MAX: AmountMap({FAST: 10_000})}
    state = (await lower.person_settings("acme", by=CAROL)).settings
    [at] = [s for s in state if s.key == COMPACT_AT]
    assert at.person is not None
    assert (at.person.value, at.person.clamped, at.effective) == (85, True, 30)


async def test_one_read_answers_several_keys_and_their_layers_apart(storage: Storage) -> None:
    grants = await _grants(storage, operator_settings={LIMIT: 20})
    await grants.set_person_setting("acme", COMPACT_AT, 55, by=CAROL)
    got = await grants.values("acme", "w1", "carol", [COMPACT_AT, COMPACT_AUTO, LIMIT])
    assert got == {COMPACT_AT: 55, COMPACT_AUTO: True, LIMIT: 20}
    assert await grants.values("acme", "w1", "carol", []) == {}
    with pytest.raises(KeyError):
        await grants.values("acme", "w1", "carol", ["nope"])
    assert await grants.values("nobody", "w1", "carol", [COMPACT_AT]) == {COMPACT_AT: 80}


# ─── whose they are ───────────────────────────────────────────────────────────────────────


async def test_a_person_reads_and_sets_only_their_own(storage: Storage) -> None:
    grants = await _grants(storage)
    await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    await grants.set_person_setting("acme", COMPACT_AT, 60, by=ERIN)
    assert (await _mine(grants, CAROL, COMPACT_AT)).effective == 40
    assert (await _mine(grants, ERIN, COMPACT_AT)).effective == 60
    assert (await _mine(grants, BOB, COMPACT_AT)).person is None
    assert (await _mine(grants, ALICE, COMPACT_AT)).person is None, "the owner's is their own"
    assert await _got(grants, "carol", COMPACT_AT) == 40
    assert await _got(grants, "erin", COMPACT_AT) == 60
    assert await _got(grants, "bob", COMPACT_AT) == 80


async def test_an_admin_reads_no_persons_setting_and_sets_none(storage: Storage) -> None:
    grants = await _grants(storage)
    await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    await grants.set_person_setting("acme", COMPACT_AUTO, False, by=CAROL)
    for who, workspace in ((ALICE, None), (ALICE, "w1"), (BOB, "w1")):
        view = await grants.settings("acme", workspace=workspace, by=who)
        for state in view.settings:
            dumped = state.model_dump_json()
            assert '"person":' not in dumped, "no layer of a person's is in the admin's state"
            if state.key in (COMPACT_AT, COMPACT_AUTO):
                assert state.tenant is None
                assert state.workspace is None
                assert state.effective in (80, True), "an admin sees nothing of a person's"
    # The owner narrows the layers above; no call of theirs sets or unsets a person's row.
    await grants.set_setting("acme", COMPACT_AT, 30, by=ALICE)
    assert (await _mine(grants, CAROL, COMPACT_AT)).person is not None
    assert await _got(grants, "carol", COMPACT_AT) == 30, "clamped by the layer above, still stored"


@pytest.mark.parametrize("who", [SERVICE, ServicePrincipal(id="carol")])
async def test_only_a_person_has_settings_of_their_own(storage: Storage, who: Any) -> None:
    grants = await _grants(storage)
    await grants.add_member("acme", ServicePrincipal(id="carol"), by=ALICE)
    with pytest.raises(Forbidden, match="only a person has settings of their own"):
        await grants.set_person_setting("acme", COMPACT_AT, 40, by=who)
    with pytest.raises(Forbidden, match="only a person"):
        await grants.person_settings("acme", by=who)
    assert await grants.audit("acme", by=ALICE, keep=SET_ONLY) == []


async def test_someone_who_is_no_member_has_no_layer_and_may_not(storage: Storage) -> None:
    grants = await _grants(storage)
    await grants.set_setting("acme", COMPACT_AT, 60, by=ALICE)
    assert await _got(grants, "mallory", COMPACT_AT) == 60, "never a member: the workspace's"
    with pytest.raises(Forbidden):
        await grants.set_person_setting("acme", COMPACT_AT, 40, by=MALLORY)
    with pytest.raises(Forbidden):
        await grants.person_settings("acme", by=MALLORY)
    with pytest.raises(Forbidden):  # a member of globex, not of acme
        await grants.set_person_setting("acme", COMPACT_AT, 40, by=DAVE)
    assert await _got(grants, "mallory", COMPACT_AT) == 60


async def test_a_member_who_leaves_takes_their_settings_and_a_return_starts_over(
    storage: Storage,
) -> None:
    grants = await _grants(storage)
    await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    await grants.set_person_setting("acme", COMPACT_AT, 45, by=ERIN)
    assert await _got(grants, "carol", COMPACT_AT) == 40
    await grants.remove_member("acme", CAROL, by=ALICE)
    assert await _got(grants, "carol", COMPACT_AT) == 80, "no layer: the workspace's value"
    assert await _got(grants, "erin", COMPACT_AT) == 45, "another's stay"
    assert await storage.person_settings("acme", "carol") == {}
    await grants.add_member("acme", CAROL, by=ALICE)
    assert (await _mine(grants, CAROL, COMPACT_AT)).person is None
    assert await _got(grants, "carol", COMPACT_AT) == 80


async def test_removing_a_service_principal_of_a_persons_id_takes_no_persons_settings(
    storage: Storage,
) -> None:
    grants = await _grants(storage)
    twin = ServicePrincipal(id="carol")
    await grants.add_member("acme", twin, by=ALICE)
    await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    await grants.remove_member("acme", twin, by=ALICE)
    assert await _got(grants, "carol", COMPACT_AT) == 40


async def test_a_tenant_deleted_takes_its_persons_settings(storage: Storage) -> None:
    grants = await _grants(storage)
    await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    await grants.delete_tenant("acme", by=ALICE)
    await grants.create_tenant("acme", owner=ALICE.id, by=ROOT)
    assert await storage.person_settings("acme", "carol") == {}


async def test_one_tenants_persons_are_its_own(storage: Storage) -> None:
    grants = await _grants(storage)
    await grants.add_member("globex", CAROL, by=DAVE)
    await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    assert (await _mine(grants, CAROL, COMPACT_AT, "globex")).person is None
    assert (await grants.values("globex", "w1", "carol", [COMPACT_AT]))[COMPACT_AT] == 80
    await grants.set_person_setting("globex", COMPACT_AT, 50, by=CAROL)
    assert await _got(grants, "carol", COMPACT_AT) == 40


# ─── writing ──────────────────────────────────────────────────────────────────────────────


async def test_a_person_sees_only_the_settings_they_may_set(storage: Storage) -> None:
    grants = await _grants(storage)
    keys = [s.key for s in (await grants.person_settings("acme", by=CAROL)).settings]
    assert keys == [
        CHAT_NAME,
        COMPACT_AUTO,
        COMPACT_AT,
        COMPACT_HOW,
        COMPACT_KEEP,
        TURN_REQUESTS,
        CONTEXT_MAX,
    ]
    with pytest.raises(Forbidden, match="connect-per-hour:freecad is set by the workspace alone"):
        await grants.set_person_setting("acme", LIMIT, 1, by=CAROL)
    with pytest.raises(Invalid, match="there is no such setting"):
        await grants.set_person_setting("acme", "nope", 1, by=CAROL)
    with pytest.raises(Invalid, match="at most 256 long"):
        await grants.set_person_setting("acme", "k" * 257, 1, by=CAROL)


@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        (COMPACT_AT, True, "whole number"),
        (COMPACT_AT, 19, "from 20 to 95"),
        (COMPACT_AT, 96, "from 20 to 95"),
        (COMPACT_AT, "50", "whole number"),
        (COMPACT_AUTO, 1, "on or off"),
        (COMPACT_AUTO, "on", "on or off"),
        (CONTEXT_MAX, {"gone": 5}, "names it knows"),
        (CONTEXT_MAX, {FAST: True}, "whole number"),
        (CONTEXT_MAX, {FAST: 0}, "from 1 to 200000"),
        (CONTEXT_MAX, [FAST], "a number for each of some names"),
    ],
)
async def test_a_value_not_of_its_kind_is_refused(
    storage: Storage, key: str, value: object, match: str
) -> None:
    grants = await _grants(storage)
    with pytest.raises(Invalid, match=f"{key} is .*{match}"):
        await grants.set_person_setting("acme", key, value, by=CAROL)
    assert await grants.audit("acme", by=ALICE, keep=SET_ONLY) == [], "nothing recorded"


async def test_each_change_is_versioned_and_a_stale_one_refused(storage: Storage) -> None:
    grants = await _grants(storage)
    first = await grants.set_person_setting("acme", COMPACT_AT, 50, version=0, by=CAROL)
    assert first.version == 1
    with pytest.raises(Stale, match="at version 1 here, not 0"):
        await grants.set_person_setting("acme", COMPACT_AT, 40, version=0, by=CAROL)
    unset = await grants.set_person_setting("acme", COMPACT_AT, None, version=1, by=CAROL)
    assert unset.version == 2, "unsetting counts, so an older read stays stale"
    same = await grants.set_person_setting("acme", COMPACT_AT, None, by=CAROL)
    assert same.version == 2, "setting what is set records nothing"
    assert (await grants.set_person_setting("acme", COMPACT_AT, 50, by=CAROL)).version == 3
    assert (await grants.set_person_setting("acme", COMPACT_AT, 50, by=CAROL)).version == 3
    assert (await _mine(grants, ERIN, COMPACT_AT)).version == 0, "each person's own count"


async def test_a_switch_set_to_what_it_is_changes_nothing_and_off_is_not_zero(
    storage: Storage,
) -> None:
    grants = await _grants(storage)
    assert (await grants.set_person_setting("acme", COMPACT_AUTO, False, by=CAROL)).version == 1
    assert (await grants.set_person_setting("acme", COMPACT_AUTO, False, by=CAROL)).version == 1
    assert (await grants.set_person_setting("acme", COMPACT_AUTO, True, by=CAROL)).version == 2


async def test_a_change_is_audited_with_its_key_and_version_and_never_its_value(
    storage: Storage,
) -> None:
    grants = await _grants(storage)
    await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    await grants.set_person_setting("acme", COMPACT_AT, 35, by=CAROL)
    await grants.set_person_setting("acme", COMPACT_AUTO, False, by=ERIN)
    await grants.set_person_setting("acme", COMPACT_AT, None, by=CAROL)
    entries = await grants.audit("acme", by=ALICE, keep=SET_ONLY)
    assert [(e.by, e.event) for e in entries] == [
        (CAROL, PersonSettingSet(key=COMPACT_AT, version=1)),
        (CAROL, PersonSettingSet(key=COMPACT_AT, version=2)),
        (ERIN, PersonSettingSet(key=COMPACT_AUTO, version=1)),
        (CAROL, PersonSettingSet(key=COMPACT_AT, version=3)),
    ]
    dumped = " ".join(e.model_dump_json() for e in entries)
    for value in ("40", "35", "false"):
        assert value not in dumped


async def test_a_change_that_cant_be_stored_records_nothing(storage: Storage) -> None:
    class RefusingTransaction:
        """A transaction that takes everything but a person's setting's row."""

        def __init__(self, transaction: Any) -> None:
            self._transaction = transaction

        def __getattr__(self, name: str) -> Any:
            return getattr(self._transaction, name)

        async def set_person_setting(self, *_: Any) -> None:
            raise OSError("the disk is full")

    class Refusing:
        """The storage, on every backend, whose transactions refuse a person's setting."""

        def __getattr__(self, name: str) -> Any:
            return getattr(storage, name)

        @asynccontextmanager
        async def transaction(self, tenant: Any) -> AsyncGenerator[Any]:
            async with storage.transaction(tenant) as transaction:
                yield RefusingTransaction(transaction)

    grants = await _grants(cast("Storage", Refusing()))
    with pytest.raises(OSError, match="the disk is full"):
        await grants.set_person_setting("acme", COMPACT_AT, 40, by=CAROL)
    assert await grants.audit("acme", by=ALICE, keep=SET_ONLY) == [], "the entry went with it"
    assert await _got(grants, "carol", COMPACT_AT) == 80


# ─── a failed read ────────────────────────────────────────────────────────────────────────


class _Broken(InMemoryStorage):
    async def settings(self, tenant: str, workspace: str | None = None) -> Any:
        raise OSError("down")

    async def setting_layers(self, tenant: str, workspace: str | None, person: str | None) -> Any:
        raise OSError("down")


async def test_a_store_that_cant_be_read_answers_what_each_setting_declares() -> None:
    grants = Grants(_Broken(), settings=SPREAD, operator_settings={COMPACT_AT: 60})
    keys = [COMPACT_AUTO, COMPACT_AT, CONTEXT_MAX, LIMIT, "approve:tiers"]
    got = await grants.values("acme", "w1", "carol", keys)
    assert isinstance(got, FailedRead), "nobody turned it off, and whoever refuses by it can tell"
    assert got[COMPACT_AUTO] is False, "off is the harmless answer, and a person's off holds"
    assert got[COMPACT_AT] == 60, "the operator's value: never every chat compacted"
    assert got[CONTEXT_MAX] == AmountMap(), "no maximum of its own: never every message refused"
    assert got[LIMIT] == 0, "a permission keeps its floor"
    assert got["approve:tiers"] == ("outbound", "read", "run_code", "write")
    assert await grants.value("acme", "w1", COMPACT_AUTO) is False
    assert await grants.value("acme", "w1", COMPACT_AT) == 60
    assert await grants.value("acme", None, CONTEXT_MAX) == AmountMap()
    assert await grants.value("acme", "w1", LIMIT) == 0


async def test_the_default_is_the_answer_where_the_operator_says_nothing() -> None:
    grants = Grants(_Broken(), settings=SPREAD)
    assert await grants.value("acme", "w1", COMPACT_AT) == 80


@pytest.mark.parametrize(("tenant", "workspace"), [("bad~id", "w1"), ("", "w1"), ("acme", "")])
async def test_a_malformed_id_answers_what_each_setting_declares(
    storage: Storage, tenant: str, workspace: str
) -> None:
    grants = await _grants(storage, operator_settings={COMPACT_AT: 60})
    got = await grants.values(tenant, workspace, "carol", [COMPACT_AUTO, COMPACT_AT, LIMIT])
    assert got == {COMPACT_AUTO: False, COMPACT_AT: 60, LIMIT: 0}
    assert isinstance(got, FailedRead)
    assert await grants.value(tenant, workspace, COMPACT_AT) == 60
    assert await grants.value(tenant, workspace, COMPACT_AUTO) is False


# ─── the layers never widen ───────────────────────────────────────────────────────────────

KINDS: dict[str, Any] = {
    COMPACT_AUTO: st.booleans(),
    COMPACT_AT: st.integers(20, 95),
    CONTEXT_MAX: st.dictionaries(st.sampled_from([FAST, GPT]), st.integers(1, 200_000)),
}
LAYERS = ("tenant", "workspace", "person")


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    key=st.sampled_from(sorted(KINDS)),
    data=st.data(),
)
def test_no_lower_layer_ever_widens_in_any_order_of_writes(key: str, data: st.DataObject) -> None:
    value = KINDS[key]
    operator = data.draw(value)
    writes = data.draw(
        st.lists(st.tuples(st.sampled_from(LAYERS), st.none() | value), min_size=1, max_size=12)
    )
    lowered = data.draw(value)

    async def run() -> None:
        storage = InMemoryStorage()
        grants = await _grants(storage, operator_settings={key: operator})
        setting = SPREAD[key]
        by: dict[str, Callable[[object], Any]] = {
            "tenant": lambda v: grants.set_setting("acme", key, v, by=ALICE),
            "workspace": lambda v: grants.set_setting("acme", key, v, workspace="w1", by=BOB),
            "person": lambda v: grants.set_person_setting("acme", key, v, by=CAROL),
        }
        for layer, written in writes:
            with suppress(Invalid):  # a widening write is refused, and wrote nothing
                await by[layer](written)
            await _never_wider(grants, key, setting.value(operator))
        # The operator lowers its ceiling, and every stored value is read under it.
        lower = Grants(
            storage, catalogs=[ARTIFACTR], settings=SPREAD, operator_settings={key: lowered}
        )
        await _never_wider(lower, key, setting.value(lowered))

    asyncio.run(run())


async def _never_wider(grants: Grants, key: str, ceiling: Any) -> None:
    setting = SPREAD[key]
    tenant = await grants.value("acme", None, key)
    workspace = await grants.value("acme", "w1", key)
    person = (await grants.values("acme", "w1", "carol", [key]))[key]
    assert setting.within(setting.value(tenant), setting.value(ceiling))
    assert setting.within(setting.value(workspace), setting.value(tenant))
    assert setting.within(setting.value(person), setting.value(workspace))
    other = (await grants.values("acme", "w1", "erin", [key]))[key]
    assert other == workspace, "no one's else is changed by a person's"
