"""A chat's own limits as core decides them: which is in effect, and how far one may go."""

from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from artifactr.core import (
    STRATEGIES,
    AboveCeiling,
    Actor,
    AgentActor,
    BelowLeast,
    Ceiling,
    Command,
    CreateThread,
    Envelope,
    ExternalAgentActor,
    InvalidState,
    MaximumInEffect,
    NotFound,
    PercentInEffect,
    Recorded,
    SetThreadSetting,
    SettingValues,
    State,
    Strategy,
    SwitchInEffect,
    SystemActor,
    Thread,
    ThreadFull,
    ThreadLimits,
    ThreadSettingChanged,
    ThreadSettings,
    TooFull,
    UserActor,
    WayOut,
    ceiling_of,
    change_notes,
    commit,
    least_maximum,
    limits_in_effect,
    needs,
    reply_room,
)
from artifactr.core.errors import WAYS_OUT
from lattice_core.context import UNKNOWN_WINDOW, ContextWindow
from lattice_core.settings import (
    COMPACT_AT,
    COMPACT_AUTO,
    COMPACT_HOW,
    COMPACT_KEEP,
    KNOWN_SETTINGS,
    Choice,
)

ALICE = UserActor(id="alice", name="Alice")
BOB = UserActor(id="bob", name="Bob")
HOLDS_100K = ContextWindow(tokens=100_000, source="operator")
NOBODYS = SettingValues()


def _limits(
    chat: ThreadSettings | None = None,
    *,
    starter: SettingValues | None = None,
    workspace: SettingValues = NOBODYS,
    window: ContextWindow = UNKNOWN_WINDOW,
    model: str | None = "fast",
) -> ThreadLimits:
    return limits_in_effect(
        chat or ThreadSettings(),
        model=model,
        starter=workspace if starter is None else starter,
        workspace=workspace,
        window=window,
    )


def _on(command: Any, thread: Thread | None, ceiling: Ceiling | None) -> Any:
    return commit(command, State(threads={"t1": thread}), actor=ALICE, ceiling=ceiling)


def test_nobodys_values_are_the_ones_lattice_core_declares() -> None:
    assert NOBODYS.compact_auto == KNOWN_SETTINGS[COMPACT_AUTO].default
    assert NOBODYS.compact_at == KNOWN_SETTINGS[COMPACT_AT].default
    assert NOBODYS.compact_how == KNOWN_SETTINGS[COMPACT_HOW].default
    assert NOBODYS.compact_keep == KNOWN_SETTINGS[COMPACT_KEEP].default
    assert KNOWN_SETTINGS[COMPACT_HOW].kind == Choice(STRATEGIES)
    assert limits_in_effect(
        ThreadSettings(), model=None, starter=NOBODYS, workspace=NOBODYS, window=UNKNOWN_WINDOW
    ) == ThreadLimits(
        model=None,
        compact_auto=SwitchInEffect(value=True, source="workspace", workspace=True),
        compact_at=PercentInEffect(value=80, source="workspace", workspace=80, tokens=None),
        context_max=MaximumInEffect(value=None, source=None, workspace=None, ceiling=None),
    ), "a context built without the preferences has the same ones"


@pytest.mark.parametrize(
    ("chat", "starter", "workspace", "expected"),
    [
        (None, ("newest", 40), ("newest", 40), (("newest", "workspace"), (40, "workspace"))),
        (None, ("fade", 60), ("newest", 40), (("fade", "starter"), (60, "starter"))),
        (("words", 10), ("fade", 60), ("newest", 40), (("words", "chat"), (10, "chat"))),
        (("newest", 40), ("fade", 60), ("newest", 40), (("newest", "chat"), (40, "chat"))),
    ],
)
def test_the_nearest_to_a_chat_says_how_it_is_compacted_and_none_bounds_it(
    chat: tuple[Strategy, int] | None,
    starter: tuple[Strategy, int],
    workspace: tuple[Strategy, int],
    expected: tuple[tuple[str, str], tuple[int, str]],
) -> None:
    def values(how: Strategy, keep: int) -> SettingValues:
        return SettingValues(compact_how=how, compact_keep=keep)

    how, keep = (None, None) if chat is None else chat
    limits = _limits(
        ThreadSettings(compact_how=how, compact_keep=keep),
        starter=values(*starter),
        workspace=values(*workspace),
    )
    assert (
        (limits.compact_how.value, limits.compact_how.source),
        (limits.compact_keep.value, limits.compact_keep.source),
    ) == expected
    assert (limits.compact_how.workspace, limits.compact_keep.workspace) == workspace


def test_a_preference_has_no_ceiling() -> None:
    for key in ("compact:how", "compact:keep"):
        ceiling = ceiling_of(key, SettingValues(compact_keep=10), HOLDS_100K)
        assert (ceiling, ceiling.allows("fade"), ceiling.allows(60)) == (Ceiling(None), True, True)


@pytest.mark.parametrize(
    ("chat", "starter", "workspace", "expected"),
    [
        (None, True, True, (True, "workspace")),
        (None, False, False, (False, "workspace")),
        (None, False, True, (False, "starter")),
        (False, True, True, (False, "chat")),
        (True, False, True, (True, "chat")),  # above what its starter chose, as anyone may set it
        (True, True, False, (False, "workspace")),  # on no more, now the workspace is off
        (False, False, False, (False, "chat")),
    ],
)
def test_whether_a_chat_is_compacted_by_itself(
    chat: bool | None, starter: bool, workspace: bool, expected: tuple[bool, str]
) -> None:
    limits = _limits(
        ThreadSettings(compact_auto=chat),
        starter=SettingValues(compact_auto=starter),
        workspace=SettingValues(compact_auto=workspace),
    )
    value, source = expected
    assert limits.compact_auto == SwitchInEffect.model_validate(
        {"value": value, "source": source, "workspace": workspace}
    )


@pytest.mark.parametrize(
    ("chat", "starter", "workspace", "expected"),
    [
        (None, 80, 80, (80, "workspace")),
        (None, 40, 80, (40, "starter")),
        (60, 40, 80, (60, "chat")),  # above its starter's, up to the workspace's
        (90, 40, 80, (80, "workspace")),
        (20, 80, 80, (20, "chat")),
    ],
)
def test_from_how_full_a_chat_is_compacted(
    chat: int | None, starter: int, workspace: int, expected: tuple[int, str]
) -> None:
    limits = _limits(
        ThreadSettings(compact_at=chat),
        starter=SettingValues(compact_at=starter),
        workspace=SettingValues(compact_at=workspace),
    )
    value, source = expected
    assert limits.compact_at == PercentInEffect.model_validate(
        {"value": value, "source": source, "workspace": workspace, "tokens": None}
    )


@pytest.mark.parametrize(
    ("chat", "starter", "workspace", "window", "expected", "ceiling"),
    [
        # Nobody set one: what the model can read, or nothing at all.
        (None, None, None, 100_000, (100_000, "model"), 100_000),
        (None, None, None, None, (None, None), None),
        # One that is set also serves a model whose window isn't known.
        (None, None, 50_000, None, (50_000, "workspace"), 50_000),
        (None, 30_000, None, None, (30_000, "starter"), None),
        (30_000, None, None, None, (30_000, "chat"), None),
        # The chat's own, else its starter's, else the workspace's.
        (None, 50_000, 50_000, 100_000, (50_000, "workspace"), 50_000),
        (None, 30_000, 50_000, 100_000, (30_000, "starter"), 50_000),
        (40_000, 30_000, 50_000, 100_000, (40_000, "chat"), 50_000),
        # Never past the workspace's, nor what the model can read.
        (60_000, 30_000, 50_000, 100_000, (50_000, "workspace"), 50_000),
        (60_000, None, 80_000, 32_000, (32_000, "model"), 32_000),
        (None, None, 80_000, 32_000, (32_000, "model"), 32_000),
        (None, 60_000, 80_000, 32_000, (32_000, "model"), 32_000),
        # Where both say the same, raising the workspace's would change nothing.
        (90_000, None, 32_000, 32_000, (32_000, "model"), 32_000),
    ],
)
def test_the_most_a_chat_may_use_with_a_model(
    chat: int | None,
    starter: int | None,
    workspace: int | None,
    window: int | None,
    expected: tuple[int | None, str | None],
    ceiling: int | None,
) -> None:
    limits = _limits(
        ThreadSettings(context_max={} if chat is None else {"fast": chat}),
        starter=SettingValues(context_max=starter),
        workspace=SettingValues(context_max=workspace),
        window=ContextWindow(tokens=window, source="operator") if window else UNKNOWN_WINDOW,
    )
    value, source = expected
    assert limits.context_max == MaximumInEffect.model_validate(
        {"value": value, "source": source, "workspace": workspace, "ceiling": ceiling}
    )


def test_a_chats_maximum_for_one_model_says_nothing_of_another() -> None:
    chat = ThreadSettings(context_max={"fast": 10_000})
    assert _limits(chat, window=HOLDS_100K).context_max.value == 10_000
    assert _limits(chat, window=HOLDS_100K, model="big").context_max.value == 100_000
    unnamed = _limits(chat, window=HOLDS_100K, model=None)
    assert (unnamed.model, unnamed.context_max.value) == (None, 100_000)


@pytest.mark.parametrize(
    ("most", "percent", "tokens"),
    [(100_000, 80, 80_000), (1001, 80, 801), (3, 20, 1), (None, 80, None)],
)
def test_the_start_in_tokens_is_the_fewest_that_reach_its_percent(
    most: int | None, percent: int, tokens: int | None
) -> None:
    limits = _limits(workspace=SettingValues(compact_at=percent, context_max=most))
    assert limits.compact_at.tokens == tokens


def test_what_a_starter_set_is_nowhere_where_the_chat_has_its_own() -> None:
    limits = _limits(
        ThreadSettings(compact_auto=True, compact_at=70, context_max={"fast": 44_444}),
        starter=SettingValues(compact_auto=False, compact_at=33, context_max=22_222),
        window=HOLDS_100K,
    )
    said = limits.model_dump_json(exclude={"unread"})
    assert "starter" not in said
    assert "33" not in said
    assert "22222" not in said
    assert "false" not in said


def test_the_ceiling_is_the_workspaces_and_what_the_model_can_read() -> None:
    workspace = SettingValues(compact_auto=False, compact_at=50, context_max=None)
    assert ceiling_of("compact:auto", workspace, HOLDS_100K) == Ceiling(value=False)
    assert ceiling_of("compact:at", workspace, HOLDS_100K) == Ceiling(50)
    assert ceiling_of("context-max", workspace, HOLDS_100K) == Ceiling(100_000, "model")
    assert ceiling_of("context-max", workspace, UNKNOWN_WINDOW) == Ceiling(None)
    assert Ceiling(None).allows(10**9)


# ─── setting one ───


@pytest.mark.parametrize(
    ("key", "model", "value", "settings"),
    [
        ("compact:auto", None, False, ThreadSettings(compact_auto=False)),
        ("compact:at", None, 50, ThreadSettings(compact_at=50)),
        ("compact:how", None, "fade", ThreadSettings(compact_how="fade")),
        ("compact:keep", None, 55, ThreadSettings(compact_keep=55)),
        ("context-max", "fast", 9000, ThreadSettings(context_max={"fast": 9000})),
    ],
)
def test_a_setting_is_kept_on_the_thread_and_recorded_once(
    key: str, model: str | None, value: bool | int | str, settings: ThreadSettings
) -> None:
    command = SetThreadSetting.model_validate(
        {"thread_id": "t1", "key": key, "model": model, "value": value}
    )
    result = _on(command, Thread(id="t1", title="Plan"), Ceiling(None))
    assert result.outcome == Recorded()
    assert result.events == (
        ThreadSettingChanged(thread_id="t1", key=key, model=model, value=value),
    )
    assert result.threads == (Thread(id="t1", title="Plan", settings=settings),)

    again = _on(command, result.threads[0], Ceiling(None))
    assert (again.outcome, again.events, again.threads) == (Recorded(), (), ())

    follow = command.model_copy(update={"value": None})
    back = _on(follow, result.threads[0], None)
    assert back.events == (ThreadSettingChanged(thread_id="t1", key=key, model=model, value=None),)
    assert back.threads == (Thread(id="t1", title="Plan"),)
    assert _on(follow, back.threads[0], None).events == ()


def test_setting_one_leaves_the_others() -> None:
    own = ThreadSettings(compact_auto=False, compact_at=50, context_max={"fast": 9000, "big": 1})
    thread = Thread(id="t1", settings=own)
    command = SetThreadSetting(thread_id="t1", key="context-max", model="big", value=None)
    [changed] = _on(command, thread, None).threads
    assert changed.settings == own.model_copy(update={"context_max": {"fast": 9000}})


@pytest.mark.parametrize(
    ("key", "model", "value", "ceiling", "words"),
    [
        ("compact:auto", None, True, Ceiling(value=False), "no one can turn it on here"),
        ("compact:at", None, 90, Ceiling(80), "at most 80 here, which is what the workspace"),
        ("context-max", "fast", 9, Ceiling(8, "model"), "at most 8 here, which is all the model"),
    ],
)
def test_one_past_the_ceiling_is_refused_with_the_ceiling(
    key: str, model: str | None, value: bool | int, ceiling: Ceiling, words: str
) -> None:
    command = SetThreadSetting.model_validate(
        {"thread_id": "t1", "key": key, "model": model, "value": value}
    )
    with pytest.raises(AboveCeiling, match=words) as refused:
        _on(command, Thread(id="t1"), ceiling)
    assert refused.value.code == "invalid_state"
    assert refused.value.details() == {
        "reason": "above_ceiling",
        "key": key,
        "model": model,
        "ceiling": ceiling.value,
        "source": ceiling.source,
    }


def test_the_ceiling_itself_may_be_set_and_so_may_off_where_the_workspace_is_off() -> None:
    at = SetThreadSetting(thread_id="t1", key="compact:at", value=80)
    assert _on(at, Thread(id="t1"), Ceiling(80)).events
    off = SetThreadSetting(thread_id="t1", key="compact:auto", value=False)
    assert _on(off, Thread(id="t1"), Ceiling(value=False)).events


def test_a_setting_needs_its_thread_and_its_ceiling() -> None:
    command = SetThreadSetting(thread_id="t1", key="compact:at", value=50)
    assert needs(command, actor=ALICE).threads == {"t1"}
    with pytest.raises(NotFound):
        _on(command, None, Ceiling(80))
    with pytest.raises(InvalidState, match="through a Workspace"):
        _on(command, Thread(id="t1"), None)


@pytest.mark.parametrize(
    "fields",
    [
        {"key": "compact:soon", "value": 50},
        {"key": "compact:keep", "value": "fade"},
        {"key": "compact:how", "value": 50},
        {"key": "compact:how", "value": True},
        {"key": "compact:how", "value": "shuffle"},
        {"key": "compact:how", "model": "fast", "value": "fade"},
        {"key": "compact:at", "value": True},  # JSON's true is not 1
        {"key": "compact:at", "value": 50.0},
        {"key": "compact:at", "value": "50"},
        {"key": "compact:at"},
        {"key": "compact:auto", "value": 1},
        {"key": "compact:auto", "value": 0},
        {"key": "compact:auto", "model": "fast", "value": True},
        {"key": "context-max", "value": 9000},
        {"key": "context-max", "value": None},
        {"key": "context-max", "model": "fast", "value": True},
        {"key": "context-max", "model": "not a name", "value": 9000},
    ],
)
def test_a_command_that_doesnt_fit_its_key_isnt_one(fields: dict[str, Any]) -> None:
    given = {"type": "set_thread_setting", "thread_id": "t1", **fields}
    with pytest.raises(ValidationError):
        TypeAdapter[Any](Command).validate_python(given)


# ─── who started it ───


@pytest.mark.parametrize(
    ("actor", "started_by"),
    [
        (ALICE, ALICE),
        (AgentActor(thread_id="t0", on_behalf_of=ALICE), None),
        (ExternalAgentActor(client_id="ide", on_behalf_of=ALICE), None),
        (SystemActor(name="reflexr"), None),
    ],
)
def test_a_thread_keeps_the_person_who_started_it(
    actor: Actor, started_by: UserActor | None
) -> None:
    [thread] = commit(
        CreateThread(thread_id="t1"), State(threads={"t1": None}), actor=actor
    ).threads
    assert thread.started_by == started_by


# ─── what the agent is told ───


def test_the_agent_is_told_nothing_of_a_chats_settings() -> None:
    envelope = Envelope.model_validate(
        {
            "seq": 1,
            "id": "e",
            "ts": "2026-01-01T00:00:00Z",
            "workspace_id": "w",
            "thread_id": "t1",
            "actor": BOB.model_dump(),
            "event": {
                "type": "thread_setting_changed",
                "thread_id": "t1",
                "key": "compact:auto",
                "value": False,
            },
        }
    )
    assert isinstance(envelope.event, ThreadSettingChanged)
    assert envelope.event.value is False
    agent = AgentActor(thread_id="t1")
    assert change_notes([envelope], viewer=agent, focus=set(), notices=True) == []


def test_a_reply_has_a_twentieth_kept_free_and_never_more_than_a_model_is_asked_for() -> None:
    assert [reply_room(most) for most in (19, 1_000, 81_920, 1_000_000)] == [0, 50, 4_096, 4_096]


@pytest.mark.parametrize("replies", [1, 3])
def test_the_least_maximum_is_the_first_that_holds_that_many(replies: int) -> None:
    for tokens in (*range(150), 9_641, 77_000, 200_000):
        least = least_maximum(tokens, replies=replies)
        assert tokens + replies * reply_room(least) < least
        assert tokens + replies * reply_room(least - 1) >= least - 1


def test_whether_a_message_fits_is_to_the_token_and_at_what_maximum_it_would() -> None:
    full = TooFull(used=9_400, message=200, maximum=10_000)
    assert (full.fits(100), full.fits(101)) == (False, True)
    raised = TooFull(used=9_400, message=200, maximum=full.needed)
    assert raised.fits(0)
    assert not TooFull(used=9_400, message=200, maximum=full.needed - 1).fits(0)
    assert (full.takes_one(400), full.takes_one(401)) == (False, True), "one as long as a reply"


CAN = "compact it", "raise its maximum", "turn on automatic compaction for it"


@pytest.mark.parametrize(
    ("ways", "compacting", "most", "used", "out"),
    [
        (("turn_on_automatic", "compact"), True, 10_000, 9_600, (CAN[0], CAN[2])),
        (("raise_maximum",), False, 100_000, 9_600, (CAN[1],)),
        ((), True, 10_000, 9_600, ("ask someone who may change this thread to make room",)),
        ((), False, 100_000, 9_600, ("ask someone who may change this thread to make room",)),
        ((), False, None, 9_600, ("ask someone who may change this thread to make room",)),
        ((), False, 10_000, 9_600, ()),
        ((), False, 10_000, 5_000, ("send a shorter message",)),
    ],
)
def test_a_full_threads_refusal_says_every_way_out_there_is_in_words(
    ways: tuple[WayOut, ...],
    compacting: bool,
    most: int | None,
    used: int,
    out: tuple[str, ...],
) -> None:
    """Some surfaces show nothing else of it."""
    limits = _limits(window=ContextWindow(tokens=most, source=None if most is None else "gateway"))
    full = TooFull(used=used, message=4_600, maximum=10_000)
    refusal = ThreadFull("t1", full, limits, compacting=compacting, ways=ways)
    always = "choose a model that holds more, or start a new thread"
    assert refusal.message.endswith(f". You can {', '.join([*out, always])}")
    assert f"it used {used} of the 10000 tokens it may with fast" in refusal.message
    said = refusal.details()
    assert (said["compacting"], said["ways"]) == (compacting, [w for w in WAYS_OUT if w in ways])
    assert said["ceiling_tokens"] == most


def test_a_maximum_below_the_least_is_refused_with_the_least() -> None:
    refused = BelowLeast("context-max", model="fast", least=4_321)
    assert "must be at least 4321" in refused.message
    assert refused.details() == {
        "reason": "below_least",
        "key": "context-max",
        "model": "fast",
        "least": 4_321,
    }
