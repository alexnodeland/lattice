"""Where a chat's limits come from: the settings' port, asked for the workspace and its starter."""

from collections.abc import Mapping, Sequence
from typing import Any, override

import pytest

from artifactr.core import (
    AboveCeiling,
    Actor,
    AlreadyExists,
    CreateThread,
    ExternalAgentActor,
    Forbidden,
    InvalidState,
    NotFound,
    PostMessage,
    Recorded,
    SetThreadSetting,
    SystemActor,
    ThreadLimits,
    ThreadSettingChanged,
    ThreadSettingKey,
    ThreadSettings,
    UserActor,
    ValidationFailed,
    Visibility,
)
from artifactr.workspace import (
    Access,
    InMemoryStorage,
    Limits,
    Storage,
    Workspace,
    Workspaces,
)
from lattice_core.context import UNKNOWN_WINDOW, ContextWindow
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
    FailedRead,
    SettingsDefaults,
    Value,
    context_max,
    registry,
)

ALICE = UserActor(id="alice", name="Alice")
BOB = UserActor(id="bob", name="Bob")
CLIENT = ExternalAgentActor(client_id="ide", on_behalf_of=ALICE)
MAXIMUM = context_max(("default", "fast"), high=1_000_000)
KNOWN = registry(*KNOWN_SETTINGS.values(), MAXIMUM)


class Port:
    """A settings' port: the operator's values, each person's own below them, and every call."""

    def __init__(
        self,
        workspace: Mapping[str, Value] | None = None,
        people: Mapping[str, Mapping[str, Value]] | None = None,
        *,
        unknown: Sequence[str] = (),
    ) -> None:
        self.workspace = dict(workspace or {})
        self._people = people or {}
        self._unknown = unknown
        self.asked: list[str | None] = []

    async def values(
        self, tenant_id: str, workspace_id: str | None, person: str | None, keys: Sequence[str], /
    ) -> Mapping[str, Value]:
        assert (tenant_id, workspace_id) == ("t", "w")
        self.asked.append(person)
        for key in keys:
            if key in self._unknown:
                raise KeyError(key)
        own = {} if person is None else self._people.get(person, {})
        return {key: own.get(key, self.workspace.get(key, KNOWN[key].default)) for key in keys}


async def _window_of(model: str | None) -> ContextWindow:
    sizes = {None: 200_000, "default": 200_000, "fast": 32_000}
    return (
        ContextWindow(tokens=sizes[model], source="gateway") if model in sizes else UNKNOWN_WINDOW
    )


def _limits(port: Port | None = None, **given: Any) -> Limits:
    options: dict[str, Any] = {
        "context_max": MAXIMUM,
        "window_of": _window_of,
        "own_model": "default",
        **given,
    }
    return Limits(port, **options)


async def _open(
    limits: Limits | None, *, starter: Any = ALICE, storage: Storage | None = None
) -> Workspace:
    """A chat ``t1`` that ``starter`` started, as Bob has it open."""
    workspaces = Workspaces(storage or InMemoryStorage(), limits=limits)
    started = await workspaces.open("t", "w", actor=starter)
    await started.commit(CreateThread(thread_id="t1", title="Plan"))
    return started.as_actor(BOB)


async def _said(ws: Workspace, thread_id: str, model: str | None = None) -> ThreadLimits:
    limits = (await ws.thread_context(thread_id, model=model)).limits
    assert limits is not None
    return limits


async def _set(
    ws: Workspace, key: ThreadSettingKey, value: bool | int | str | None, model: str | None = None
) -> None:
    command = SetThreadSetting.model_validate(
        {"thread_id": "t1", "key": key, "model": model, "value": value}
    )
    assert isinstance(await ws.commit(command), Recorded)


async def test_an_application_that_gives_no_settings_has_the_defaults_and_no_maximum() -> None:
    ws = await _open(None)
    limits = await _said(ws, "t1")
    assert limits.model_dump() == {
        "model": None,
        "compact_auto": {"value": True, "source": "workspace", "workspace": True},
        "compact_at": {"value": 80, "source": "workspace", "workspace": 80, "tokens": None},
        "context_max": {"value": None, "source": None, "workspace": None, "ceiling": None},
        "compact_how": {"value": "newest", "source": "workspace", "workspace": "newest"},
        "compact_keep": {"value": 40, "source": "workspace", "workspace": 40},
        "unread": False,
    }
    await _set(ws, "compact:at", 50)
    assert (await _said(ws, "t1")).compact_at.source == "chat"
    with pytest.raises(NotFound, match="context-max"):
        await _set(ws, "context-max", 9000, "fast")
    await _set(ws, "context-max", None, "fast")  # following the settings is always possible


async def test_a_chat_follows_its_starter_and_not_who_reads_it() -> None:
    port = Port(
        {COMPACT_AT: 70},
        {
            "alice": {COMPACT_AUTO: False, COMPACT_AT: 40, CONTEXT_MAX: AmountMap({"fast": 8000})},
            "bob": {COMPACT_AT: 25},
        },
    )
    ws = await _open(_limits(port))
    limits = await _said(ws, "t1", model="fast")
    assert port.asked == [None, "alice"], "the workspace, then its starter, and never the reader"
    assert (limits.compact_auto.value, limits.compact_auto.source) == (False, "starter")
    assert (limits.compact_at.value, limits.compact_at.source) == (40, "starter")
    assert (limits.context_max.value, limits.context_max.source) == (8000, "starter")
    assert limits.compact_at.tokens == 3200
    assert limits.compact_at.workspace == 70
    assert limits.context_max.ceiling == 32_000
    assert limits == await _said(ws.as_actor(ALICE), "t1", model="fast")


async def test_how_a_chat_is_compacted_is_the_nearests_choice_whatever_the_workspaces() -> None:
    port = Port(
        {COMPACT_HOW: "words", COMPACT_KEEP: 20},
        {"alice": {COMPACT_HOW: "fade", COMPACT_KEEP: 50}},
    )
    ws = await _open(_limits(port))
    hers = await _said(ws, "t1")
    assert (hers.compact_how.value, hers.compact_how.source) == ("fade", "starter")
    assert (hers.compact_keep.value, hers.compact_keep.source) == (50, "starter")
    await _set(ws, "compact:how", "newest")
    await _set(ws, "compact:keep", 60)
    own = await _said(ws, "t1")
    assert (own.compact_how.value, own.compact_how.source) == ("newest", "chat")
    assert (own.compact_keep.value, own.compact_keep.source) == (60, "chat")
    assert (own.compact_how.workspace, own.compact_keep.workspace) == ("words", 20)
    await _set(ws, "compact:how", None)
    assert (await _said(ws, "t1")).compact_how == hers.compact_how


@pytest.mark.parametrize(
    "starter",
    [SystemActor(name="reflexr"), ExternalAgentActor(client_id="ide", on_behalf_of=ALICE)],
)
async def test_a_chat_no_person_started_follows_its_workspace(starter: Any) -> None:
    port = Port({COMPACT_AT: 70}, {"alice": {COMPACT_AT: 40}})
    ws = await _open(_limits(port), starter=starter)
    assert (await _said(ws, "t1")).compact_at.value == 70
    assert port.asked == [None]


async def test_anyone_who_may_write_can_go_past_its_starter_up_to_the_workspace() -> None:
    port = Port(
        {COMPACT_AT: 70},
        {"alice": {COMPACT_AUTO: False, COMPACT_AT: 40, CONTEXT_MAX: AmountMap({"fast": 8000})}},
    )
    ws = await _open(_limits(port))
    await _set(ws, "compact:auto", value=True)
    await _set(ws, "compact:at", 70)
    await _set(ws, "context-max", 32_000, "fast")
    assert port.asked == [None, None, None], "the ceiling is the workspace's, with no person"
    limits = await _said(ws, "t1", model="fast")
    assert (limits.compact_auto.value, limits.compact_auto.source) == (True, "chat")
    assert (limits.compact_at.value, limits.compact_at.source) == (70, "chat")
    assert (limits.context_max.value, limits.context_max.source) == (32_000, "chat")
    events = [e.event for e in await ws.read(threads=["t1"])]
    assert [e for e in events if isinstance(e, ThreadSettingChanged)][-1] == ThreadSettingChanged(
        thread_id="t1", key="context-max", model="fast", value=32_000
    )


async def test_a_chats_own_limits_and_its_starter_are_kept_in_every_storage(
    storage: Storage,
) -> None:
    ws = await _open(_limits(Port()), storage=storage)
    await _set(ws, "compact:auto", value=False)
    await _set(ws, "context-max", 9000, "fast")
    await _set(ws, "context-max", 8000, "default")
    [thread] = await ws.threads()
    assert thread.started_by == ALICE
    assert thread.settings == ThreadSettings(
        compact_auto=False, context_max={"default": 8000, "fast": 9000}
    )
    assert (await _said(ws, "t1", model="fast")).context_max.value == 9000


async def test_past_the_workspace_is_refused_as_it_is_set_and_clamped_as_it_is_read() -> None:
    ws = await _open(_limits(Port({COMPACT_AUTO: False, COMPACT_AT: 60})))
    with pytest.raises(AboveCeiling, match="off in this workspace"):
        await _set(ws, "compact:auto", value=True)
    with pytest.raises(AboveCeiling) as refused:
        await _set(ws, "compact:at", 61)
    assert (refused.value.ceiling, refused.value.source) == (60, "workspace")
    with pytest.raises(AboveCeiling) as refused:
        await _set(ws, "context-max", 32_001, "fast")
    assert (refused.value.ceiling, refused.value.source) == (32_000, "model")
    assert [e.event.type for e in await ws.read(threads=["t1"])] == ["thread_created"]


async def test_a_workspace_that_narrows_later_holds_a_chats_own_value_too() -> None:
    port = Port()
    ws = await _open(_limits(port))
    await _set(ws, "compact:auto", value=True)
    await _set(ws, "compact:at", 75)
    await _set(ws, "context-max", 30_000, "fast")
    port.workspace.update(
        {COMPACT_AUTO: False, COMPACT_AT: 50, CONTEXT_MAX: AmountMap({"fast": 10_000})}
    )
    limits = await _said(ws, "t1", model="fast")
    assert (limits.compact_auto.value, limits.compact_auto.source) == (False, "workspace")
    assert (limits.compact_at.value, limits.compact_at.source) == (50, "workspace")
    assert (limits.context_max.value, limits.context_max.source) == (10_000, "workspace")


async def test_the_agents_own_model_has_the_hosts_name_for_it() -> None:
    port = Port({CONTEXT_MAX: AmountMap({"default": 50_000})})
    ws = await _open(_limits(port))
    await _set(ws, "context-max", 20_000, "default")
    assert (await ws.thread_context("t1")).model is None
    own = await _said(ws, "t1")
    assert own.model == "default"
    assert (own.context_max.value, own.context_max.source) == (20_000, "chat")
    assert own.context_max.workspace == 50_000
    unnamed = await _open(_limits(port, own_model=None))
    assert (await _said(unnamed, "t1")).context_max.value == 200_000


async def test_the_agents_own_model_is_held_to_what_it_can_read_by_its_name_too() -> None:
    async def only_its_own(model: str | None) -> ContextWindow:
        """A host whose list of models leaves its own out."""
        return UNKNOWN_WINDOW if model else ContextWindow(tokens=50_000, source="operator")

    ws = await _open(_limits(Port(), window_of=only_its_own))
    with pytest.raises(AboveCeiling) as refused:
        await _set(ws, "context-max", 50_001, "default")
    assert (refused.value.ceiling, refused.value.source) == (50_000, "model")
    assert (await _said(ws, "t1", model="default")).context_max.value == 50_000
    assert (await _said(ws, "t1", model="fast")).context_max.value is None


async def test_a_maximum_serves_a_model_whose_window_isnt_known() -> None:
    ws = await _open(_limits(Port(), window_of=None))
    before = (await _said(ws, "t1", model="fast")).context_max
    assert (before.value, before.source, before.ceiling) == (None, None, None)
    await _set(ws, "context-max", 900_000, "fast")
    after = (await _said(ws, "t1", model="fast")).context_max
    assert (after.value, after.source, after.ceiling) == (900_000, "chat", None)


async def test_a_port_that_doesnt_know_one_key_still_answers_the_others() -> None:
    port = Port({COMPACT_AUTO: False}, {"alice": {COMPACT_AT: 40}}, unknown=(CONTEXT_MAX,))
    ws = await _open(_limits(port, context_max=None))
    limits = await _said(ws, "t1", model="fast")
    assert limits.compact_auto.value is False, "an admin's switch isn't lost with the call"
    assert limits.compact_at.value == 40
    assert (limits.context_max.value, limits.context_max.source) == (32_000, "model")
    nothing = await _open(_limits(Port(unknown=tuple(KNOWN))))
    assert (await _said(nothing, "t1")).compact_at.value == 80


@pytest.mark.parametrize(
    ("key", "model", "value", "error"),
    [
        ("compact:at", None, 19, "from 20 to 95"),
        ("compact:at", None, 96, "from 20 to 95"),
        ("compact:keep", None, 9, "from 10 to 60"),
        ("compact:keep", None, 61, "from 10 to 60"),
        ("context-max", "fast", 0, "from 1 to 1000000"),
        ("context-max", "fast", 1_000_001, "from 1 to 1000000"),
    ],
)
async def test_a_value_the_setting_never_has_is_invalid(
    key: ThreadSettingKey, model: str | None, value: int, error: str
) -> None:
    ws = await _open(_limits(Port()))
    with pytest.raises(ValidationFailed, match=error):
        await _set(ws, key, value, model)


async def test_a_maximum_is_for_a_model_the_application_offers() -> None:
    ws = await _open(_limits(Port()))
    with pytest.raises(NotFound, match="model"):
        await _set(ws, "context-max", 9000, "elsewhere")


@pytest.mark.parametrize(
    "values",
    [
        {COMPACT_AUTO: 1},
        {COMPACT_AT: True},
        {COMPACT_AT: ("a",)},
        {COMPACT_HOW: 1},
        {COMPACT_HOW: "shuffle"},
        {COMPACT_KEEP: True},
        {COMPACT_KEEP: "40"},
        {CONTEXT_MAX: 9},
    ],
)
async def test_a_port_that_answers_another_kind_is_wrong(values: dict[str, Value]) -> None:
    ws = await _open(_limits(Port(values)))
    with pytest.raises(TypeError):
        await ws.thread_context("t1")


def test_the_applications_context_max_is_one() -> None:
    with pytest.raises(ValueError, match="compact:at"):
        Limits(context_max=KNOWN_SETTINGS[COMPACT_AT])


async def test_a_chat_hidden_from_someone_has_no_settings_for_them() -> None:
    async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        return Visibility(threads=frozenset({"t1"})) if actor == BOB else Visibility()

    workspaces = Workspaces(InMemoryStorage(), hidden=hidden, limits=_limits(Port()))
    alices = await workspaces.open("t", "w", actor=ALICE)
    await alices.commit(CreateThread(thread_id="t1", title="Plan"))
    ws = alices.as_actor(BOB)
    with pytest.raises(NotFound):
        await ws.thread_context("t1")
    with pytest.raises(NotFound):
        await _set(ws, "compact:auto", value=False)
    assert (await alices.thread("t1")).settings.compact_auto is None


async def test_setting_one_is_its_own_action() -> None:
    asked: list[str] = []

    async def authorize(_tenant: str, _workspace: str | None, actor: Actor, to: Access) -> bool:
        if actor == BOB:
            asked.append(to.action)
        return actor != BOB

    port = Port()
    workspaces = Workspaces(InMemoryStorage(), authorize=authorize, limits=_limits(port))
    alices = await workspaces.open("t", "w", actor=ALICE)
    await alices.commit(CreateThread(thread_id="t1", title="Plan"))
    with pytest.raises(Forbidden):
        await _set(alices.as_actor(BOB), "compact:auto", value=False)
    assert asked == ["artifactr:set_thread_setting"]
    assert port.asked == [], "who may not set one learns nothing of the ceiling"


class Failing(Port):
    """A port whose store can't be read for some, as grantr's says it."""

    def __init__(self, *people: str | None, unknown: Sequence[str] = ()) -> None:
        super().__init__(unknown=unknown)
        self._failing = people

    @override
    async def values(
        self, tenant_id: str, workspace_id: str | None, person: str | None, keys: Sequence[str], /
    ) -> Mapping[str, Value]:
        found = await super().values(tenant_id, workspace_id, person, keys)
        return FailedRead({**found, COMPACT_AUTO: False}) if person in self._failing else found


@pytest.mark.parametrize("unknown", [(), (CONTEXT_MAX,)], ids=["in-one-call", "key-by-key"])
@pytest.mark.parametrize("fails", [None, "alice"], ids=["the-workspaces", "the-starters"])
async def test_an_off_nobody_chose_is_told_from_one_somebody_did(
    fails: str | None, unknown: Sequence[str]
) -> None:
    """A store that can't be read answers off, and so does a person's own setting."""
    failing = await _said(await _open(_limits(Failing(fails, unknown=unknown))), "t1")
    assert (failing.compact_auto.value, failing.unread) == (False, True)
    chosen = Port(people={"alice": {COMPACT_AUTO: False}}, unknown=unknown)
    said = await _said(await _open(_limits(chosen)), "t1")
    assert (said.compact_auto.value, said.unread) == (False, False)


async def test_whether_a_limit_may_be_set_is_asked_and_nothing_is_set() -> None:
    async def authorize(_tenant: str, _workspace: str | None, actor: Actor, to: Access) -> bool:
        return actor != CLIENT or to.action != "artifactr:set_thread_setting"

    port = Port({COMPACT_AUTO: False, CONTEXT_MAX: AmountMap({"fast": 9000})})
    workspaces = Workspaces(InMemoryStorage(), authorize=authorize, limits=_limits(port))
    ws = await workspaces.open("t", "w", actor=ALICE)
    await ws.commit(CreateThread(thread_id="t1", title="Plan"))

    def most(value: int | None, model: str = "fast") -> SetThreadSetting:
        return SetThreadSetting(thread_id="t1", key="context-max", model=model, value=value)

    assert await ws.may_set(most(9000))
    assert await ws.may_set(most(None))
    assert not await ws.may_set(most(9001)), "past the workspace's"
    assert not await ws.may_set(most(500, "unheard-of")), "no such model is offered"
    assert not await ws.may_set(SetThreadSetting(thread_id="t1", key="compact:auto", value=True))
    assert not await ws.as_actor(CLIENT).may_set(most(9000)), "it may not set any"
    port.workspace.clear()
    assert await ws.may_set(most(9001))
    assert await ws.may_set(SetThreadSetting(thread_id="t1", key="compact:auto", value=True))
    assert (await ws.thread("t1")).settings == ThreadSettings()


async def test_a_reason_to_refuse_comes_after_every_other() -> None:
    """Whoever may not send a command, or sends it again, is told that and nothing else."""

    async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        return Visibility(threads=frozenset({"t1"})) if actor == BOB else Visibility()

    async def authorize(_tenant: str, _workspace: str | None, actor: Actor, to: Access) -> bool:
        return actor != CLIENT or to.action != "artifactr:post_message"

    workspaces = Workspaces(InMemoryStorage(), hidden=hidden, authorize=authorize)
    ws = await workspaces.open("t", "w", actor=ALICE)
    await ws.commit(CreateThread(thread_id="t1", title="Plan"))
    first, second = (PostMessage(thread_id="t1", content="Hi", message_id=f"m{n}") for n in (1, 2))
    await ws.commit(first)
    refusal = InvalidState("it is full")
    with pytest.raises(AlreadyExists):
        await ws.commit(first, refusal=refusal)
    with pytest.raises(NotFound):
        await ws.as_actor(BOB).commit(second, refusal=refusal)
    with pytest.raises(Forbidden):
        await ws.as_actor(CLIENT).commit(second, refusal=refusal)
    with pytest.raises(InvalidState, match="it is full"):
        await ws.commit(second, refusal=refusal)
    await ws.commit(second)


async def test_without_settings_the_defaults_port_is_asked() -> None:
    ws = await _open(Limits(SettingsDefaults(KNOWN, operator={COMPACT_AT: 55})))
    assert (await _said(ws, "t1")).compact_at.value == 55


# ─── a turn's requests (ADR-0119) ─────────────────────────────────────────────


async def test_a_turns_requests_are_the_settings_for_the_person_it_acts_for() -> None:
    port = Port({TURN_REQUESTS: 40}, {"bob": {TURN_REQUESTS: 7}})
    limits = _limits(port)
    assert await limits.turn_requests("t", "w", "bob") == 7
    assert await limits.turn_requests("t", "w", "alice") == 40, "the workspace's, as theirs"
    assert await limits.turn_requests("t", "w", None) == 40
    assert port.asked == ["bob", "alice", None]


async def test_a_turns_requests_are_what_lattice_core_declares_where_nothing_says() -> None:
    assert await _limits().turn_requests("t", "w", "bob") == 50, "no port"
    unknown = _limits(Port(unknown=[TURN_REQUESTS]))
    assert await unknown.turn_requests("t", "w", "bob") == 50, "a port that has no such setting"


@pytest.mark.parametrize("answer", ["fifty", True, 2.5])
async def test_a_turns_requests_are_a_number(answer: Any) -> None:
    class Odd(Port):
        @override
        async def values(self, *_: Any) -> Mapping[str, Value]:
            return {TURN_REQUESTS: answer}

    with pytest.raises(TypeError, match=TURN_REQUESTS):
        await _limits(Odd()).turn_requests("t", "w", None)


# ─── whether a new chat is named by itself (ADR-0123) ─────────────────────────


async def test_naming_is_the_setting_for_the_person_who_started_the_chat() -> None:
    port = Port({}, {"bob": {CHAT_NAME: False}})
    limits = _limits(port)
    assert await limits.names_chats("t", "w", "bob") is False
    assert await limits.names_chats("t", "w", "alice") is True, "on, as lattice-core declares"
    assert await limits.names_chats("t", "w", None) is True
    assert port.asked == ["bob", "alice", None]
    assert await _limits(Port({CHAT_NAME: False})).names_chats("t", "w", "bob") is False


async def test_naming_is_on_where_nothing_says_and_off_where_the_store_cant_be_read() -> None:
    assert await _limits().names_chats("t", "w", "bob") is True, "no port"
    unknown = _limits(Port(unknown=[CHAT_NAME]))
    assert await unknown.names_chats("t", "w", "bob") is True, "a port that has no such setting"

    class Unread(Port):
        @override
        async def values(self, *_: Any) -> Mapping[str, Value]:
            return FailedRead({CHAT_NAME: False})

    assert await _limits(Unread()).names_chats("t", "w", "bob") is False


@pytest.mark.parametrize("answer", ["yes", 1, None])
async def test_naming_is_on_or_off(answer: Any) -> None:
    class Odd(Port):
        @override
        async def values(self, *_: Any) -> Mapping[str, Value]:
            return {CHAT_NAME: answer}

    with pytest.raises(TypeError, match=CHAT_NAME):
        await _limits(Odd()).names_chats("t", "w", None)
