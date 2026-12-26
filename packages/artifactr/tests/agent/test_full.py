"""A full thread refuses the next message, and says which ways out work (ADR-0115).

A refusal can lock people out of their chat, so most of what is here is about when there is none:
each thing that isn't known, each message that is never refused, and each way out, which ends with
a message that is accepted. The rooms are those of ``test_compacts_itself``.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Mapping
from functools import partial
from typing import Any, cast

import pytest
from mcp import Client
from mcp.types import TextContent
from pydantic_ai.exceptions import ModelHTTPError

from artifactr.capabilities import ArtifactrCatalogProvider, CommandRejected
from artifactr.core import (
    Actor,
    AnswerDeferred,
    Command,
    CommandResult,
    CompactThread,
    EditSummary,
    ExternalAgentActor,
    MessagePosted,
    PostMessage,
    RunEnded,
    RunPaused,
    SetFocus,
    SetThreadMode,
    SetThreadSetting,
    StopRun,
    ThreadSettingKey,
    UndoCompaction,
    acting_for,
    new_id,
    new_message_id,
)
from artifactr.mcp import ArtifactrMcp
from artifactr.workspace import Access, InMemoryStorage
from lattice_core.capabilities import CallContext, PersonCaller, Scope
from lattice_core.context import estimate_tokens
from lattice_core.settings import (
    CONTEXT_MAX,
    AmountMap,
    Value,
)
from lattice_core.taint import Clean
from tests.agent.conftest import ALICE, Gate, asking, in_words
from tests.agent.test_compacts_itself import (
    BOB,
    LARGE,
    MAXIMUM,
    READS_N2,
    START,
    TENTH,
    MakeRoom,
    Port,
    Room,
    Step,
    capped,
    fails,
    making,
    nothing,
    summary,
    unfounded,
    with_salaries,
    words,
)
from tests.agent.test_shown import FAILS

MORE = "Go on, then."
"""A message too short to fill anything by itself."""

LOOKS_UP = (("look_up", {"tokens": 600}), "It says 7.")


@pytest.fixture
async def make(caplog: pytest.LogCaptureFixture) -> AsyncIterator[MakeRoom]:
    async with making(caplog) as make_room:
        yield make_room


async def do(room: Room, command: Command | StopRun, *, by: Actor = ALICE) -> CommandResult:
    """A command, as every surface sends one."""
    return await room.runner.execute(await room.as_(by), command, command_id=new_id("cmd"))


async def limit(
    room: Room, key: ThreadSettingKey, value: bool | int | None, *, by: Actor = ALICE
) -> CommandResult:
    model = "local" if key == "context-max" else None
    command = SetThreadSetting(thread_id=room.thread.id, key=key, model=model, value=value)
    return await do(room, command, by=by)


async def say(
    room: Room,
    content: str = MORE,
    *,
    by: Actor = ALICE,
    model: str | None = None,
    message_id: str | None = None,
) -> CommandResult:
    message = PostMessage(
        thread_id=room.thread.id,
        content=content,
        message_id=message_id or new_message_id(),
        model=model,
    )
    return await do(room, message, by=by)


def refused(result: CommandResult) -> Mapping[str, Any]:
    """Why a message was refused, which is that its thread is full."""
    assert result.rejection is not None, "it was accepted"
    assert result.rejection["type"] == "invalid_state"
    assert result.rejection["reason"] == "thread_full", result.rejection
    return result.rejection


async def accepted(room: Room, result: CommandResult) -> None:
    """Holds that a message was, and that a run answered it."""
    assert result.ok, result.rejection
    await rest(room)
    ended = [e.event for e in await room.log() if isinstance(e.event, RunEnded)]
    assert ended[-1].status == "completed", ended[-1].error
    assert not await notices(room), "nobody was told that it got no reply"


async def rest(room: Room) -> None:
    """Wait until no run goes on in the room, and none is about to."""
    while (run := room.runner.running(room.thread.id)) is not None:
        await run.wait()
        await room.runner.drain()
    await room.runner.drain()


async def notices(room: Room) -> list[str]:
    said = [e.event for e in await room.log() if isinstance(e.event, MessagePosted)]
    return [e.content for e in said if e.kind == "notice" and "no reply" in e.content]


async def filled(
    make: MakeRoom, *first: Any, auto: bool | None = False, talk: bool = False, **how: Any
) -> Room:
    """A thread that has used 9,600 or so of its 10,000 tokens, and is left to its people.

    Its newest turn looks something up, which can be left out two turns later; not if it is all
    ``talk``.
    """
    room = await make(**how)
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(500 if first else 2_000 if talk else 1_400, *first)
    for _ in range(4):
        await room.turn(1_400)
    await (room.turn(1_345) if talk else room.turn(1_400, *LOOKS_UP))
    if auto is not False:
        assert (await limit(room, "compact:auto", value=auto)).ok
    assert MAXIMUM - 500 <= await room.used() < MAXIMUM
    return room


async def of_one_turn(make: MakeRoom, first: int, newest: int, *steps: Any) -> Room:
    """A thread left to its people, and nearly full of its newest turn: no compaction takes that
    out, whatever its size."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(first, *steps)
    await room.turn(4_000, words(9, newest - 4_000))
    return room


# ─── who is never refused ─────────────────────────────────────────────────────


async def test_a_full_thread_is_refused_a_message_and_keeps_nothing_of_it(make: MakeRoom) -> None:
    """The rest of this file would hold of a thread that isn't full."""
    room = await filled(make)
    log = await room.log()
    refused(await say(room))
    assert await room.log() == log


async def test_a_notice_is_no_message_for_the_agent(make: MakeRoom) -> None:
    room = await filled(make)
    notice = PostMessage(thread_id=room.thread.id, content="Lunch is at noon.", kind="notice")
    assert (await do(room, notice)).ok


async def test_a_message_that_joins_a_running_turn_is_taken_by_it(make: MakeRoom) -> None:
    """The turn began with room, and someone lowered the maximum since."""
    room = await filled(make, **capped(12_000))
    room.held = Gate()
    first = await say(room)
    await room.held.entered.wait()
    assert (await limit(room, "context-max", MAXIMUM)).ok
    joined = await say(room, "And hurry.")
    assert joined.ok, joined.rejection
    room.held.release.set()
    await accepted(room, first)
    assert "And hurry." in json.dumps(room.sent[-1]["messages"])


async def test_a_message_that_joins_a_turn_of_another_process_is_too(make: MakeRoom) -> None:
    storage = InMemoryStorage()
    room = await filled(make, storage=storage, **capped(12_000))
    room.held = Gate()
    first = await say(room)
    await room.held.entered.wait()
    assert (await limit(room, "context-max", MAXIMUM)).ok
    other = await make(opens=False, storage=storage, **capped(12_000))
    other.thread = room.thread
    joined = await say(other, "And hurry.")
    assert joined.ok, joined.rejection
    room.held.release.set()
    await accepted(room, first)
    assert "And hurry." in json.dumps(room.sent[-1]["messages"])


@pytest.mark.parametrize("reply", [True, False], ids=["a-reply", "an-answer"])
async def test_what_a_paused_run_waits_for_is_taken(make: MakeRoom, *, reply: bool) -> None:
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    for _ in range(5):
        await room.turn(1_400)
    await room.turn(1_400, LOOKS_UP[0], ("ask_user", asking("Which day?")))
    paused = (await room.log())[-1].event
    assert isinstance(paused, RunPaused)
    assert await room.used() > MAXIMUM - 500, "full, for anything but an answer"
    [request] = paused.requests
    answer = AnswerDeferred(
        run_id=paused.run_id, tool_call_id=request.tool_call_id, answer=in_words("Monday")
    )
    await accepted(room, await (say(room, "Monday") if reply else do(room, answer)))


@pytest.mark.parametrize(
    "command",
    [
        lambda thread: SetThreadMode(thread_id=thread, mode="suggest"),
        lambda thread: SetFocus(thread_id=thread, artifact_ids=()),
        lambda thread: CompactThread(thread_id=thread),
        lambda thread: SetThreadSetting(thread_id=thread, key="compact:at", value=50),
        lambda thread: SetThreadSetting(thread_id=thread, key="compact:auto", value=True),
        lambda thread: SetThreadSetting(
            thread_id=thread, key="context-max", model="local", value=None
        ),
    ],
    ids=["mode", "focus", "compact", "start", "automatic", "maximum"],
)
async def test_whatever_helps_is_taken(make: MakeRoom, command: Any) -> None:
    room = await filled(make)
    result = await do(room, command(room.thread.id))
    assert result.ok, result.rejection


async def test_a_message_sent_again_is_there_already(make: MakeRoom) -> None:
    """Whoever sends again after a lost answer is told that it was posted, not that it wasn't."""
    room = await filled(make)
    first = next(e.event for e in await room.log() if isinstance(e.event, MessagePosted))
    refused(await say(room))
    again = await say(room, first.content, message_id=first.message_id)
    assert again.rejection is not None
    assert again.rejection["reason"] == "already_exists"


# ─── what isn't known refuses nothing ─────────────────────────────────────────


async def test_a_thread_whose_provider_counts_nothing_isnt_known_to_be_full(
    make: MakeRoom,
) -> None:
    room = await make(counts=False)
    assert (await limit(room, "compact:auto", value=False)).ok
    for _ in range(8):
        await accepted(room, await say(room, words(1, 1_400)))


async def test_a_thread_of_unknown_maximum_isnt_known_to_be_full(make: MakeRoom) -> None:
    room = await make(maximum=None)
    for _ in range(8):
        await accepted(room, await say(room, words(1, 1_400)))


async def test_another_models_count_is_no_count(make: MakeRoom) -> None:
    room = await filled(make, small=2_000)
    await accepted(room, await say(room, model="small"))


async def test_settings_that_cant_be_read_refuse_nothing(make: MakeRoom) -> None:
    """They answer that automatic compaction is off, as they would if someone had turned it off."""
    port = Port()
    room = await filled(make, auto=None, settings=port)
    port.unread = True
    limits = (await (await room.as_(ALICE)).thread_context(room.thread.id)).limits
    assert limits is not None
    assert not limits.compact_auto.value
    await accepted(room, await say(room))


async def test_settings_that_fail_refuse_nothing(make: MakeRoom) -> None:
    class Down(Port):
        async def values(self, *asked: Any) -> Mapping[str, Value]:
            if self.unread:
                raise OSError("the store is down")
            return await super().values(*asked)

    port = Down()
    room = await filled(make, auto=None, settings=port, raises=True)
    port.unread = True
    await accepted(room, await say(room))


async def test_a_figure_a_request_has_shown_to_be_wrong_refuses_nothing(make: MakeRoom) -> None:
    """The model answered more than it is said to read, so what it reads isn't known."""
    room = await filled(make)
    room.maximum = 9_000
    assert await room.used() > room.maximum
    await accepted(room, await say(room))


async def test_a_run_the_thread_kept_nothing_of_doesnt_measure_it(make: MakeRoom) -> None:
    """It failed after it had read a lot, and the next request carries none of that."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    reads = [("look_up", {"tokens": 3_900})] * 3
    with pytest.raises(ModelHTTPError):
        await room.turn(100, *reads, FAILS)
    await rest(room)
    [*_, ended] = await room.log()
    assert isinstance(ended.event, RunEnded)
    assert ended.event.status == "failed"
    assert MAXIMUM - 500 < await room.used() < MAXIMUM, "says the context, of its last request"
    await accepted(room, await say(room))
    assert await room.used() < 3_000


@pytest.mark.parametrize("said", [False, True], ids=["unsaid", "said"])
async def test_what_a_model_thought_isnt_in_the_next_request(make: MakeRoom, *, said: bool) -> None:
    """Few local servers say how much of an answer was thinking, which isn't sent back."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    for _ in range(4):
        await room.turn(1_400)
    room.thinks, room.says_so = 3_500, said
    await room.turn(100)
    assert (await room.used() > MAXIMUM - 500) is not said
    await accepted(room, await say(room))


async def test_it_is_asked_of_the_model_that_will_answer(make: MakeRoom) -> None:
    """Whoever may not use the one they ask for is answered by the thread's own."""

    def refuses(_actor: Actor, access: Access) -> bool:
        return access.action == "artifactr:use_model" and access.model == "large"

    room = await filled(make, refuses=refuses)
    assert refused(await say(room, model="large"))["model"] == "local"


# ─── what no request will count can't fill a thread ───────────────────────────


async def test_a_bots_notices_never_fill_an_idle_thread(make: MakeRoom) -> None:
    """The agent isn't told of a notice, and no request would ever take them off again."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    bot = ExternalAgentActor(client_id="ci", name="CI")
    for number in range(20):
        notice = PostMessage(thread_id=room.thread.id, content=words(number, 1_000), kind="notice")
        assert (await do(room, notice, by=bot)).ok
    assert await room.used() > 2 * MAXIMUM, "as the context read says"
    await accepted(room, await say(room))
    assert await room.used() < 3_000


async def test_messages_that_got_no_turn_never_fill_a_thread(make: MakeRoom) -> None:
    """Bob may post and not start the assistant, so no request ever carries what he says."""

    def refuses(actor: Actor, access: Access) -> bool:
        return acting_for(actor) == BOB and access.action == "artifactr:record"

    room = await make(refuses=refuses)
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    bobs, alices = await room.as_(BOB), await room.as_(ALICE)
    for number in range(10):
        await bobs.post_message(room.thread.id, words(number, 1_000))
        await room.runner.ask(alices, room.thread.id)
    assert await room.used() > MAXIMUM
    result = await say(room)
    assert result.ok, result.rejection
    await rest(room)
    assert (await room.log())[-1].event.type == "run_ended"


# ─── a set maximum no thread could keep ───────────────────────────────────────


@pytest.mark.parametrize("auto", [False, None], ids=["off", "on"])
@pytest.mark.parametrize("whose", ["workspace", "person"])
async def test_a_setting_too_low_for_a_thread_doesnt_lock_it(
    make: MakeRoom, whose: str, *, auto: bool | None
) -> None:
    """It knows no thread: this one's instructions alone take more."""
    low = {CONTEXT_MAX: AmountMap({"local": 250})}
    port = Port(low) if whose == "workspace" else Port(person=low)
    room = await make(maximum=LARGE, settings=port)
    assert (await limit(room, "compact:auto", value=auto)).ok
    for _ in range(6):
        await accepted(room, await say(room))
    assert room.asked == [], "even the shortest summary wouldn't bring it below that"


async def test_a_threads_own_maximum_that_nobody_may_raise_doesnt_lock_it(make: MakeRoom) -> None:
    room = await make(**capped(400))
    assert (await limit(room, "context-max", 300)).ok, "nothing has measured it"
    assert (await limit(room, "compact:auto", value=False)).ok
    for _ in range(6):
        await accepted(room, await say(room))


async def at_the_top(make: MakeRoom, **how: Any) -> Room:
    """A thread that is full of its newest turn, by a maximum of its own."""
    room = await make(**how)
    assert (await limit(room, "context-max", MAXIMUM)).ok
    await room.turn(300)
    await room.turn(4_600, words(9, 4_000))
    return room


async def test_a_threads_own_maximum_holds_where_raising_it_is_the_way_out(make: MakeRoom) -> None:
    more = words(9, 300)
    room = await at_the_top(make, **capped(LARGE))
    why = refused(await say(room, more))
    assert (why["maximum_source"], why["compacting"]) == ("chat", False)
    assert why["ways"] == ["raise_maximum"]
    assert (await limit(room, "context-max", why["needed_tokens"])).ok
    await accepted(room, await say(room, more))
    bounded = await at_the_top(make, **capped())
    await accepted(bounded, await say(bounded, more))


# ─── the ways out ─────────────────────────────────────────────────────────────


async def test_compacting_is_a_way_out(make: MakeRoom) -> None:
    room = await filled(make)
    message = new_message_id()
    why = refused(await say(room, message_id=message))
    assert why["compacting"] is True
    assert why["ways"] == ["compact", "turn_on_automatic"]
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    await accepted(room, await say(room, message_id=message))
    assert "conversation-summary" in json.dumps(room.sent[-1]["messages"])


async def test_clearing_alone_is_one_where_a_summary_cant_be_asked_for(make: MakeRoom) -> None:
    """The request for one is the whole thread and an instruction, which the model can't read."""
    room = await filled(make, ("look_up", {"tokens": 900}), "It says 7.")
    room.maximum, room.strict = await room.used() + 40, True
    assert refused(await say(room))["compacting"] is True
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    [event] = await room.compactions()
    assert "too long" in event.reason
    assert event.lines == ()
    await accepted(room, await say(room))


async def test_where_neither_a_summary_nor_clearing_can_help_compacting_isnt_offered(
    make: MakeRoom,
) -> None:
    """The refusal says what works, and that is another model or a new thread."""
    room = await filled(make)
    assert refused(await say(room))["compacting"] is True
    room.maximum, room.strict = await room.used() + 40, True
    why = refused(await say(room))
    assert (why["compacting"], why["ways"]) == (False, [])
    await accepted(room, await say(room, model="large"))


async def test_a_compaction_that_frees_little_is_one_too(make: MakeRoom) -> None:
    """What it freed is an estimate, and the next request counts it: until then nobody knows."""

    room = await of_one_turn(make, 400, 9_000)
    refused(await say(room))
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    assert await room.used() > MAXIMUM - 500, "still, as the context read says"
    await accepted(room, await say(room))


async def test_a_thread_compacted_while_its_last_run_went_on_isnt_refused(make: MakeRoom) -> None:
    """The run's last request was sent before, so its count is of the longer thread, and what the
    compaction took out is taken off."""
    room = await filled(make, **capped(12_000))
    room.held = Gate()
    first = await say(room)
    await room.held.entered.wait()
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    room.held.release.set()
    await accepted(room, first)
    assert (await limit(room, "context-max", MAXIMUM)).ok
    assert await room.used() < MAXIMUM - 500
    await accepted(room, await say(room))


async def test_raising_the_maximum_is_a_way_out(make: MakeRoom) -> None:
    room = await filled(make, **capped(LARGE))
    assert (await limit(room, "context-max", MAXIMUM)).ok
    why = refused(await say(room))
    assert why["ways"] == ["compact", "raise_maximum", "turn_on_automatic"]
    assert why["ceiling_tokens"] == LARGE
    assert (await limit(room, "context-max", why["needed_tokens"])).ok
    await accepted(room, await say(room))


async def test_turning_on_automatic_compaction_is_a_way_out(make: MakeRoom) -> None:
    room = await filled(make)
    assert "turn_on_automatic" in refused(await say(room))["ways"]
    assert (await limit(room, "compact:auto", value=None)).ok
    await accepted(room, await say(room))
    [event] = await room.compactions()
    assert event.automatic is not None


async def test_a_model_that_holds_more_is_a_way_out(make: MakeRoom) -> None:
    room = await filled(make)
    refused(await say(room))
    await accepted(room, await say(room, model="large"))


async def test_a_new_thread_is_a_way_out(make: MakeRoom) -> None:
    room = await filled(make)
    refused(await say(room))
    await room.open()
    await accepted(room, await say(room))


async def test_a_shorter_message_is_a_way_out(make: MakeRoom) -> None:
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    why = refused(await say(room, words(2, 9_000)))
    assert (why["compacting"], why["ways"]) == (False, [])
    assert "send a shorter message" in why["message"]
    await accepted(room, await say(room))


async def limited(make: MakeRoom, *, own: bool, **how: Any) -> Room:
    """A thread filled to a maximum that someone set: its own, which may be raised, or not."""
    if not own:
        return await filled(make, **how, **capped())
    room = await filled(make, **how, **capped(LARGE))
    assert (await limit(room, "context-max", MAXIMUM)).ok
    return room


@pytest.mark.parametrize("own", [False, True], ids=["workspaces", "its-own"])
@pytest.mark.parametrize("writes", [nothing, fails, unfounded], ids=["none", "fails", "unfounded"])
async def test_a_model_that_writes_no_summary_doesnt_lock_a_thread_someone_limited(
    make: MakeRoom, writes: Any, own: bool
) -> None:
    """The model could still read the message, and compacting the thread never works.

    So one that came to nothing is a way past the maximum too, until a tenth has grown old. That
    holds where the maximum may be raised too: not everyone who may post may raise it.
    """
    room = await limited(make, own=own, writes=writes)
    raises = ["raise_maximum"] if own else []
    refusals = 0
    for _ in range(12):
        said = await say(room)
        if not said.ok:
            refusals += 1
            assert refused(said)["ways"] == ["compact", *raises, "turn_on_automatic"]
            await do(room, CompactThread(thread_id=room.thread.id))
            said = await say(room)
        await accepted(room, said)
    assert all(event.lines == () for event in await room.compactions())
    assert len(room.asked) == refusals
    assert refusals <= 3, "two long turns grew old meanwhile"


@pytest.mark.parametrize("own", [False, True], ids=["workspaces", "its-own"])
@pytest.mark.parametrize("writes", [nothing, fails, unfounded], ids=["none", "fails", "unfounded"])
async def test_nor_does_it_with_automatic_compaction_on(
    make: MakeRoom, writes: Any, own: bool
) -> None:
    """There is nothing to clear in it either, which would make room without a summary."""
    room = await limited(make, own=own, auto=None, talk=True, writes=writes)
    for _ in range(12):
        await accepted(room, await say(room))
    assert await room.compactions() == []
    assert 1 <= len(room.asked) <= 3, "it isn't asked for one at every turn"


# ─── what a refusal says ──────────────────────────────────────────────────────


async def test_a_refusal_says_what_it_went_by_and_what_would_help(make: MakeRoom) -> None:
    room = await filled(make)
    used = await room.used()
    why = refused(await say(room))
    said = why["message"]
    assert why == {
        "type": "invalid_state",
        "message": said,
        "reason": "thread_full",
        "thread_id": room.thread.id,
        "model": "local",
        "used_tokens": used,
        "message_tokens": 9,
        "reply_tokens": 500,
        "maximum_tokens": MAXIMUM,
        "maximum_source": "model",
        "needed_tokens": why["needed_tokens"],
        "ceiling_tokens": MAXIMUM,
        "compacting": True,
        "automatic": False,
        "automatic_source": "chat",
        "ways": ["compact", "turn_on_automatic"],
    }
    assert why["needed_tokens"] > MAXIMUM
    assert said == (
        f"thread {room.thread.id} is full: it used {used} of the 10000 tokens it may with local, "
        "this message takes about 9, and 500 are kept for a reply. The message was not posted. "
        "You can compact it, turn on automatic compaction for it, choose a model that holds more, "
        "or start a new thread"
    )


async def test_what_the_notices_weigh_isnt_in_the_figure(make: MakeRoom) -> None:
    """So the page shows the refusal's figure beside it, and not the context read's."""
    room = await filled(make)
    used = await room.used()
    notice = PostMessage(thread_id=room.thread.id, content=words(1, 3_000), kind="notice")
    assert (await do(room, notice)).ok
    assert await room.used() > used + 2_000
    assert refused(await say(room))["used_tokens"] == used


async def test_someone_who_may_only_post_is_told_who_can_make_room(make: MakeRoom) -> None:
    """The maximum holds for them too: it is what the model reads, or what someone set."""

    def refuses(actor: Actor, access: Access) -> bool:
        changes = {"artifactr:compact_thread", "artifactr:set_thread_setting"}
        return actor == BOB and access.action in changes

    room = await filled(make, refuses=refuses, **capped(LARGE))
    assert (await limit(room, "context-max", MAXIMUM)).ok
    why = refused(await say(room, by=BOB))
    assert (why["compacting"], why["ceiling_tokens"], why["ways"]) == (True, LARGE, [])
    assert "ask someone who may change this thread to make room" in why["message"]
    assert refused(await say(room))["ways"] == ["compact", "raise_maximum", "turn_on_automatic"]
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    await accepted(room, await say(room, by=BOB))


async def test_what_is_hidden_from_someone_isnt_in_their_refusal(make: MakeRoom) -> None:
    """It says whether compacting helps as they see the thread, and never how much it frees."""
    room = await with_salaries(make)
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400, *READS_N2)
    for tokens in (1_300, 1_300, 1_300, 1_300, 1_100):
        await room.turn(tokens)
    more = words(9, 200)
    alices, bobs = refused(await say(room, more)), refused(await say(room, more, by=BOB))
    assert bobs == {**alices, "compacting": bobs["compacting"], "ways": bobs["ways"]} | {
        "message": bobs["message"]
    }
    context = await (await room.as_(BOB)).thread_context(room.thread.id)
    assert bobs["used_tokens"] == context.fill.measured_tokens, "which they may read anyway"
    assert "Salaries" not in json.dumps(bobs)


async def test_whoever_may_not_post_is_told_that_first(make: MakeRoom) -> None:
    def refuses(actor: Actor, access: Access) -> bool:
        return actor == BOB and access.action == "artifactr:post_message"

    room = await filled(make, refuses=refuses)
    result = await say(room, by=BOB)
    assert result.rejection is not None
    assert result.rejection["type"] == "forbidden"
    assert "used_tokens" not in result.rejection


async def test_a_thread_that_isnt_there_is_not_found(make: MakeRoom) -> None:
    room = await make()
    message = PostMessage(thread_id="thr_none", content=MORE)
    setting = SetThreadSetting(thread_id="thr_none", key="context-max", model="local", value=500)
    for command in (message, setting):
        result = await do(room, command)
        assert result.rejection is not None
        assert result.rejection["type"] == "not_found"


async def test_an_mcp_client_is_told_in_words_what_would_help(make: MakeRoom) -> None:
    """It gets the message alone, once, and nothing is posted."""
    client = ExternalAgentActor(client_id="ide", name="IDE", on_behalf_of=ALICE)

    async def resolve(_context: Any) -> tuple[str, ExternalAgentActor]:
        return "tenant", client

    room = await filled(make)
    log = await room.log()
    server = ArtifactrMcp(room.workspaces, room.runner, resolve=resolve)
    post = {"workspace_id": "ws", "thread_id": room.thread.id, "content": MORE}
    async with Client(server.server) as session:
        result = await session.call_tool("post_message", post)
    await server.aclose()
    assert result.is_error
    [said] = result.content
    assert isinstance(said, TextContent)
    assert "is full: it used" in said.text
    assert "You can compact it, turn on automatic compaction for it, choose" in said.text
    assert await room.log() == log


async def test_the_catalogs_callers_get_every_field_of_the_refusal(make: MakeRoom) -> None:
    room = await filled(make)
    provider = ArtifactrCatalogProvider(room.workspaces, room.runner, types=[])
    context = CallContext(
        scope=Scope(tenant_id="tenant", workspace_id="ws"),
        caller=PersonCaller(id="alice"),
        taint=Clean(),
        correlation_id="c1",
        surface="mcp",
    )
    [post] = [c for c in provider.capabilities(context.scope) if c.name == "artifactr.post_message"]
    with pytest.raises(CommandRejected) as rejected:
        await provider.call(post, {"thread_id": room.thread.id, "text": MORE}, context)
    payload = rejected.value.payload()
    assert (payload["reason"], payload["ways"]) == ("thread_full", ["compact", "turn_on_automatic"])


async def test_a_command_sent_again_by_its_id_gets_the_same_refusal(make: MakeRoom) -> None:
    """A command id is carried out once, so whoever has made room sends a new one."""
    room = await filled(make)
    message = PostMessage(thread_id=room.thread.id, content=MORE)
    alice = await room.as_(ALICE)
    first = await room.runner.execute(alice, message, command_id="c1")
    refused(first)
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    assert await room.runner.execute(alice, message, command_id="c1") == first
    await accepted(room, await room.runner.execute(alice, message, command_id="c2"))


@pytest.mark.parametrize("own_model", ["local", None], ids=["named", "unnamed"])
async def test_an_agents_own_model_may_have_no_name(make: MakeRoom, own_model: str | None) -> None:
    room = await filled(make, own_model=own_model)
    why = refused(await say(room))
    assert why["model"] == own_model
    assert ("with local" in why["message"]) is (own_model is not None)


# ─── at the maximum, a thread that compacts by itself ─────────────────────────


async def test_a_discarded_summary_doesnt_stop_the_one_a_message_needs(make: MakeRoom) -> None:
    """The mark says that it wasn't worth it a turn ago; now it is that or no reply."""
    answers = iter([nothing, summary])

    async def writes(room: Room, body: str) -> Any:
        return await next(answers)(room, body)

    room = await make(writes=writes)
    for tokens in (1_720, 1_720, 1_720, 1_720, 200, 200):
        await room.turn(tokens)
    assert room.asked == []
    for _ in range(3):
        await room.turn(200)
        assert len(room.asked) == 1, "nothing much has grown old since"
    assert await room.compactions() == []
    await accepted(room, await say(room, words(9, 1_300)))
    assert len(room.asked) == 2
    [event] = await room.compactions()
    assert event.lines
    assert await room.used() < START


async def test_a_summary_that_makes_the_message_fit_is_kept_however_little_it_frees(
    make: MakeRoom,
) -> None:
    room = await of_one_turn(make, 900, 8_120)
    assert (await limit(room, "compact:auto", value=None)).ok
    await accepted(room, await say(room))
    [event] = await room.compactions()
    assert event.lines
    assert 100 < event.tokens_before - event.tokens_after < TENTH


@pytest.mark.parametrize("auto", [False, None], ids=["off", "on"])
async def test_where_even_the_shortest_summary_wouldnt_do_no_model_is_asked(
    make: MakeRoom, *, auto: bool | None
) -> None:
    """The newest turn stays whole, and it alone is too much."""
    room = await of_one_turn(make, 300, 8_600)
    assert (await limit(room, "compact:auto", value=auto)).ok
    for _ in range(3):
        why = refused(await say(room, words(9, 300)))
        assert (why["compacting"], why["ways"]) == (False, [])
        assert "make room" not in why["message"], "nobody can"
    assert room.asked == []
    await accepted(room, await say(room, model="large"))


async def test_where_clearing_alone_makes_it_fit_no_model_is_asked(make: MakeRoom) -> None:
    """It frees less than a compaction has to be worth, and so would the shortest summary."""
    room = await of_one_turn(make, 100, 7_900, ("look_up", {"tokens": 800}), "It says 7.")
    assert (await limit(room, "compact:auto", value=None)).ok
    await accepted(room, await say(room, words(9, 200)))
    [event] = await room.compactions()
    assert (event.lines, room.asked) == ((), [])
    assert 100 < event.tokens_before - event.tokens_after < TENTH


@pytest.mark.parametrize("writes", [nothing, fails], ids=["nothing", "fails"])
async def test_a_summary_the_model_never_writes_is_asked_for_once(
    make: MakeRoom, writes: Any
) -> None:
    """The model couldn't read the message, so it is refused, and only people have it tried again.

    The first is accepted, since a summary may still come; what comes of it is known after.
    """
    room = await make(writes=writes)
    assert (await limit(room, "compact:auto", value=False)).ok
    for tokens in (*[1_400] * 6, 350, 100):
        await room.turn(tokens)
    assert (await limit(room, "compact:auto", value=None)).ok
    first = await say(room, words(9, 100))
    assert first.ok, first.rejection
    await rest(room)
    assert len(room.asked) == 1
    for _ in range(3):
        why = refused(await say(room, words(9, 100)))
        assert (why["automatic"], why["compacting"]) == (True, True)
        assert why["ways"] == ["compact"]
    assert len(room.asked) == 1
    room.writes = summary
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    await accepted(room, await say(room, words(9, 100)))


# ─── after the fact ───────────────────────────────────────────────────────────


async def told(room: Room) -> str:
    """Holds that one message got no reply, that people were told so once, and gives the words."""
    await rest(room)
    [notice] = await notices(room)
    asked = len(room.sent)
    assert await room.runner.ask(await room.as_(ALICE), room.thread.id) is None
    await rest(room)
    assert len(room.sent) == asked, "it isn't planned again"
    assert await notices(room) == [notice]
    return notice


async def under(make: MakeRoom, **how: Any) -> Room:
    """A thread that takes one more message of 1,200 tokens, and not two."""
    room = await make(**how)
    assert (await limit(room, "compact:auto", value=False)).ok
    for _ in range(5):
        await room.turn(1_400)
    await room.turn(700)
    assert 8_000 < await room.used() < 8_300
    return room


async def test_of_two_messages_at_once_the_one_that_doesnt_fit_is_told_so(make: MakeRoom) -> None:
    room = await under(make)
    both = await asyncio.gather(say(room, words(1, 1_200)), say(room, words(2, 1_200), by=BOB))
    assert all(result.ok for result in both)
    used = 8_000
    said = await told(room)
    assert said.startswith("The last message got no reply: this chat is full. It has used 9,")
    assert said.endswith(
        "of the 10,000 tokens it may with `local`, and the message and its reply need more than "
        "is left. You can compact it, turn on automatic compaction or start a new chat, and then "
        "send the message again."
    )
    assert await room.used() > used
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    after = await say(room, words(2, 1_200), by=BOB)
    assert after.ok, after.rejection
    await rest(room)
    assert len(await notices(room)) == 1


async def test_a_message_that_waits_for_another_authors_turn_is_told_so(make: MakeRoom) -> None:
    room = await under(make)
    room.held = Gate()
    assert (await say(room, words(1, 1_200))).ok
    await room.held.entered.wait()
    waits = await say(room, words(2, 1_200), by=BOB)
    assert waits.ok, "a turn is under way, and what it leaves isn't known"
    room.held.release.set()
    await told(room)


async def test_a_maximum_lowered_before_the_turn_is_told(make: MakeRoom) -> None:
    room = await filled(make, **capped(12_000))
    alice = await room.as_(ALICE)
    await alice.post_message(room.thread.id, MORE)
    assert (await limit(room, "context-max", MAXIMUM)).ok
    assert await room.runner.ask(alice, room.thread.id) is None
    assert "compact it, raise its maximum, turn on" in await told(room)


async def test_a_runner_that_died_after_the_notice_doesnt_post_it_twice(
    make: MakeRoom, monkeypatch: pytest.MonkeyPatch
) -> None:
    room = await filled(make)
    alice, saves = await room.as_(ALICE), room.storage.save_cursor
    died: list[str] = []

    async def dies_once(scope: Any, name: str, *rest: Any, **more: Any) -> None:
        if name.endswith("/taken") and not died:
            died.append(name)
            raise ConnectionError("the process is gone")
        await saves(scope, name, *rest, **more)

    monkeypatch.setattr(room.storage, "save_cursor", dies_once)
    await alice.post_message(room.thread.id, MORE)
    with pytest.raises(ConnectionError):
        await room.runner.ask(alice, room.thread.id)
    assert len(await notices(room)) == 1
    assert await room.runner.ask(alice, room.thread.id) is None
    await told(room)


async def test_the_message_after_one_that_didnt_fit_gets_its_turn(make: MakeRoom) -> None:
    """Whoever wrote the long one doesn't hold up the short one."""
    room = await under(make)
    alice, bob = await room.as_(ALICE), await room.as_(BOB)
    await alice.post_message(room.thread.id, words(1, 3_000))
    await bob.post_message(room.thread.id, MORE)
    run = await room.runner.ask(bob, room.thread.id)
    assert run is not None
    await told(room)
    assert (await room.log())[-1].event.type == "run_ended"


async def test_a_message_no_way_out_makes_fit_is_told_what_would(make: MakeRoom) -> None:
    room = await make()
    await room.turn(1_400)
    alice = await room.as_(ALICE)
    await alice.post_message(room.thread.id, words(1, 9_000))
    assert await room.runner.ask(alice, room.thread.id) is None
    assert (await told(room)).endswith(
        "left. You can start a new chat, and then send the message again. A shorter message "
        "would fit."
    )


async def test_sending_and_planning_agree_to_the_token(make: MakeRoom) -> None:
    """One that is taken and then dropped, or is refused and would have fit, helps nobody."""
    room = await under(make)
    why = refused(await say(room, words(1, 3_000)))
    fits = MAXIMUM - why["used_tokens"] - why["reply_tokens"] - 1
    longest = "a" * int((fits - estimate_tokens("")) * 3.6)
    assert estimate_tokens(longest) == fits
    refused(await say(room, longest + "a" * 4))
    alice = await room.as_(ALICE)
    await alice.post_message(room.thread.id, longest + "a" * 4)
    assert await room.runner.ask(alice, room.thread.id) is None
    await told(room)
    assert (await say(room, longest)).ok
    await told(room)


# ─── what a maximum may be ────────────────────────────────────────────────────


def least(result: CommandResult) -> int:
    assert result.rejection is not None, "it was set"
    assert result.rejection["reason"] == "below_least", result.rejection
    assert result.rejection["type"] == "invalid_state"
    assert (result.rejection["key"], result.rejection["model"]) == ("context-max", "local")
    found = result.rejection["least"]
    assert isinstance(found, int)
    assert str(found) in str(result.rejection["message"])
    return found


async def test_a_threads_own_maximum_is_no_lower_than_it_can_be_brought_to(
    make: MakeRoom,
) -> None:
    """And at the least there may be, compacting it once is still a way out."""
    room = await filled(make)
    floor = least(await limit(room, "context-max", 1_000))
    assert 2_800 < floor < 5_000, "the instructions, the newest turn, and room for three"
    assert least(await limit(room, "context-max", floor - 1)) == floor
    assert (await limit(room, "context-max", floor)).ok
    assert refused(await say(room))["ways"] == ["compact", "turn_on_automatic"]
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    await accepted(room, await say(room))
    await accepted(room, await say(room))


async def test_raising_a_maximum_is_never_refused(make: MakeRoom) -> None:
    room = await make(**capped(LARGE))
    assert (await limit(room, "context-max", 300)).ok
    await room.turn(1_000)
    assert (await limit(room, "context-max", 350)).ok, "too low still, and higher than it was"
    assert (await limit(room, "context-max", None)).ok


@pytest.mark.parametrize("why", ["unmeasured", "another-model", "compacted", "unread", "ceiling"])
async def test_a_maximum_whose_least_isnt_known_is_let_through(make: MakeRoom, why: str) -> None:
    port = Port()
    room = await make(settings=port, small=2_000)
    if why != "unmeasured":
        for _ in range(4):
            await room.turn(1_400, model="large" if why == "another-model" else None)
    if why == "compacted":
        assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    if why == "ceiling":
        port.workspace = {CONTEXT_MAX: AmountMap({"local": 2_000})}
    port.unread = why == "unread"
    assert (await limit(room, "context-max", 1_500)).ok


async def test_a_history_that_cant_be_read_stops_no_message_and_no_setting(
    make: MakeRoom, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    room = await filled(make)

    def broken(*_: Any) -> Any:
        raise RuntimeError("no such history")

    monkeypatch.setattr("artifactr.agent.runner.Compactable", broken)
    await accepted(room, await say(room))
    assert (await limit(room, "context-max", 1_000)).ok
    said = [record.getMessage() for record in caplog.get_records("call")]
    assert any("so its message goes through" in line for line in said)
    assert any("so its turn starts" in line for line in said)
    assert any("so it is set" in line for line in said)


# ─── what people add to a summary ─────────────────────────────────────────────


LONG = ("A long line. " * 30).strip()


async def edits(room: Room, *adds: str, takes_out: tuple[str, ...] = ()) -> str:
    """Edit the thread's summary, and say why it wasn't."""
    of = (await room.compactions())[-1].compaction_id
    command = EditSummary(thread_id=room.thread.id, of=of, adds=adds, takes_out=takes_out)
    result = await do(room, command)
    return "" if result.ok else str((result.rejection or {})["reason"])


async def summarized(make: MakeRoom, used: int) -> Room:
    """A thread left to its people, with a summary, that has used so many tokens since."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    for _ in range(4):
        await room.turn(1_400)
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    while (left := used - await room.used()) > 50:
        await room.turn(min(left - 20, 1_400))
    return room


async def test_a_full_thread_stays_full_when_a_line_is_taken_out_of_its_summary(
    make: MakeRoom,
) -> None:
    """Compacting lets the next message through, whatever it freed. An edit isn't that: what it
    freed is known, and is next to nothing."""
    room = await summarized(make, MAXIMUM - 700)
    message = words(9, 400)
    refused(await say(room, message))
    [first, *_] = (await room.compactions())[-1].lines
    assert await edits(room, takes_out=(first.id,)) == ""
    refused(await say(room, message))
    await accepted(room, await say(room))


async def test_what_was_added_to_a_summary_counts_when_a_message_is_posted(make: MakeRoom) -> None:
    room = await summarized(make, MAXIMUM - 3_000)
    message = words(9, 1_500)
    assert await edits(room, *[LONG] * 12) == ""
    refused(await say(room, message))
    own = tuple(line.id for line in (await room.compactions())[-1].added)
    assert await edits(room, takes_out=own) == ""
    await accepted(room, await say(room, message))


async def test_the_least_maximum_is_known_after_an_edit(make: MakeRoom) -> None:
    room = await summarized(make, MAXIMUM - 3_000)

    async def least() -> int:
        result = await limit(room, "context-max", 1_000)
        assert result.rejection is not None, "it was set"
        assert result.rejection["reason"] == "below_least"
        return cast(int, result.rejection["least"])

    before = await least()
    assert await edits(room, *[LONG] * 12) == ""
    added = (await room.compactions())[-1]
    assert await least() - before >= added.tokens_after - added.tokens_before


async def test_people_add_to_a_full_threads_summary_only_what_leaves_room(make: MakeRoom) -> None:
    room = await summarized(make, MAXIMUM - 2_500)
    edit, long = partial(edits, room), LONG
    log = await room.log()
    assert await edit(*[long] * 19) == "no_room"
    assert await room.log() == log
    [first, *_] = (await room.compactions())[-1].lines
    assert await edit(takes_out=(first.id,)) == "", "what makes it shorter is always taken"
    assert await edit(*[long] * 19) == "no_room", "and opens no door to what doesn't fit"
    assert await edit("Ask Dana.") == ""
    few = [await edit(*[long] * 3) for _ in range(5)]
    assert few[0] == "", "three of them fit"
    assert few[-1] == "no_room", "but not as often as anyone likes: what was added counts"
    await accepted(room, await say(room))
    assert "Ask Dana." in json.dumps(room.sent[-1]["messages"])


async def test_people_add_to_a_summary_right_after_it_made_room(make: MakeRoom) -> None:
    """The last count is still of the full thread: what the compaction freed is taken off it."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    while await room.used() < MAXIMUM - 1_800:
        await room.turn(1_400)
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    [compaction] = await room.compactions()
    assert compaction.lines, "it was summarized"
    assert await edits(room, *[LONG] * 10) == ""


async def test_what_isnt_known_of_a_thread_refuses_no_edit(make: MakeRoom) -> None:
    room = await make(counts=False)
    for _ in range(4):
        await room.turn(1_400)
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    of = (await room.compactions())[-1].compaction_id
    edit = EditSummary(thread_id=room.thread.id, of=of, adds=("x" * 400,) * 20)
    assert (await do(room, edit)).ok


# ─── undoing a compaction (ADR-0117) ──────────────────────────────────────────


async def undoes(room: Room, to: str | None = None) -> str:
    """Undo what is in effect, and say why it wasn't."""
    of = (await room.compactions())[-1].compaction_id
    result = await do(room, UndoCompaction(thread_id=room.thread.id, of=of, to=to))
    return "" if result.ok else str((result.rejection or {})["reason"])


async def test_a_full_thread_that_was_compacted_and_undone_is_full_again(make: MakeRoom) -> None:
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    while (left := MAXIMUM - 1_100 - await room.used()) > 50:
        await room.turn(min(left - 20, 1_400))
    message = words(9, 1_000)
    refused(await say(room, message))
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    assert await undoes(room) == ""
    refused(await say(room, message))
    await accepted(room, await say(room))


async def test_a_full_thread_stays_full_when_a_version_a_line_shorter_is_put_back(
    make: MakeRoom,
) -> None:
    """It is shorter than what was counted, as a compacted thread is, but no compaction since."""
    room = await summarized(make, MAXIMUM - 3_000)
    before = (await room.compactions())[-1].compaction_id
    assert await edits(room, "Ask Dana.") == ""
    while (left := MAXIMUM - 700 - await room.used()) > 50:
        await room.turn(min(left - 20, 1_400))
    message = words(9, 400)
    refused(await say(room, message))
    assert await undoes(room, before) == ""
    refused(await say(room, message))
    await accepted(room, await say(room))


async def test_what_an_undo_puts_back_counts_when_a_message_is_posted(make: MakeRoom) -> None:
    """The thread was counted when it was compacted, so what came back is an estimate."""
    room = await summarized(make, 5_000)
    [compaction] = await room.compactions()
    back = compaction.tokens_before - compaction.tokens_after
    assert back > 1_000
    message = words(9, MAXIMUM - await room.used() - 1_200)
    assert await undoes(room) == ""
    refused(await say(room, message))
    await accepted(room, await say(room))


async def test_compacted_again_after_an_undo_the_next_message_goes_through(make: MakeRoom) -> None:
    """And so it does where the undo itself is undone: that is the compaction, made since."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    while (left := MAXIMUM - 1_100 - await room.used()) > 50:
        await room.turn(min(left - 20, 1_400))
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    [compaction] = await room.compactions()
    assert await undoes(room) == ""
    assert await undoes(room, compaction.compaction_id) == ""
    await accepted(room, await say(room, words(9, 1_000)))


async def test_no_undo_is_taken_where_the_thread_couldnt_answer_after_it(make: MakeRoom) -> None:
    room = await summarized(make, MAXIMUM - 1_200)
    log = await room.log()
    assert await undoes(room) == "no_room"
    assert await room.log() == log


async def test_a_thread_that_compacts_by_itself_is_not_undone_to_where_it_would_again(
    make: MakeRoom,
) -> None:
    """Nearly every compaction by itself is undone after its settings are, in one press."""
    room = await make()
    while not (made := await room.compactions()):
        await room.turn(1_400)
    assert made[0].automatic is not None
    assert await undoes(room) == "would_compact"
    assert (await limit(room, "compact:auto", value=False)).ok
    assert await undoes(room) == ""
    await accepted(room, await say(room, "Go on."))
    assert len(await room.compactions()) == 2, "the compaction, and that it was undone"


@pytest.mark.parametrize("said", [300, 1_100, 1_200, 1_350])
async def test_an_undo_that_is_taken_holds_for_the_next_message(make: MakeRoom, said: int) -> None:
    """Whatever room there is: where the next one would compact the thread, it wasn't taken. At
    1,200 the thread itself would be under its start, and a message more wouldn't."""
    room = await make()
    for _ in range(4):
        await room.turn(said)
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    for _ in range(2):
        await room.turn(said)
    made = len(await room.compactions())
    reason = await undoes(room)
    assert reason == ("would_compact" if said >= 1_200 else "")
    await accepted(room, await say(room, words(9, 400)))
    assert len(await room.compactions()) == made + (reason == "")


async def test_once_undone_a_summary_that_came_to_nothing_before_is_no_reason_not_to_ask(
    make: MakeRoom,
) -> None:
    """What it was to cover is there again with more before it, so compacting may help after all."""
    room = await make(**capped())
    assert (await limit(room, "compact:auto", value=False)).ok
    for tokens in (500, 500, 500, 500):
        await room.turn(tokens)
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    while (left := MAXIMUM - 2_400 - await room.used()) > 50:
        await room.turn(min(left - 20, 1_400))
    room.writes = nothing
    assert not (await do(room, CompactThread(thread_id=room.thread.id))).ok
    message = words(9, 2_000)
    assert "compact" not in refused(await say(room, message))["ways"], "it has just been tried"
    assert await undoes(room) == ""
    assert "compact" in refused(await say(room, message))["ways"]


@pytest.mark.parametrize("read", [False, True], ids=["not-read-by-the-turn", "read-by-it"])
async def test_a_thread_compacted_during_a_turn_and_undone_after_it_is_as_full_as_it_was(
    make: MakeRoom, *, read: bool
) -> None:
    """The turn's last request may have been sent before the thread was compacted, or after."""
    room = await make()
    assert (await limit(room, "compact:auto", value=False)).ok
    await room.turn(1_400)
    while (left := MAXIMUM - 1_300 - await room.used()) > 50:
        await room.turn(min(left - 20, 1_400))
    message = words(9, 1_000)
    refused(await say(room, message))
    whole = await room.used()
    room.held = Gate()
    steps: list[Step] = [("look_up", {"tokens": 10}), "Ok."] if read else ["Ok."]
    turn = await room.begin(20, *steps)
    await room.held.entered.wait()
    assert (await do(room, CompactThread(thread_id=room.thread.id))).ok
    room.held.release.set()
    await turn.wait()
    await rest(room)
    assert await undoes(room) == ""
    assert whole <= await room.used() < whole + 250, "as before it, and what the turn added"
    refused(await say(room, message))
    await accepted(room, await say(room))
