"""Whose private chats and files the handles of a turn read, on each way there is to one (ADR-0122).

Every turn here is Alice's, so all that is done in her chat must be done reading as Alice, inside
that chat: by its agent, by the Runner, and by whoever answers for her. That none is left out of
the chat is the ``asked`` fixture's, over every test of the agent; these tests hold that Alice
isn't lost on the way either.
"""

import asyncio
import contextlib
from collections.abc import AsyncGenerator

from pydantic_ai import DeferredToolRequests

from artifactr.agent import Session
from artifactr.core import (
    Actor,
    AnswerDeferred,
    CompactThread,
    SystemActor,
    Thread,
    UserActor,
    Visibility,
)
from artifactr.workspace import InMemoryStorage, Reader, Workspace, Workspaces
from lattice_core.approvals import Answer, Subject, arguments_digest
from tests.agent.conftest import (
    ALICE,
    Asked,
    Gate,
    MakeRunner,
    Script,
    ask,
    call,
    in_words,
    make_agent,
    say,
    settled,
    started,
)
from tests.agent.test_approvals import ARGS, TOOL, Store, World, _completed
from tests.agent.test_compaction import AGED, LINES, age
from tests.artifact_types import Note

BOB = UserActor(id="bob", name="Bob")


def _alice_in(thread: Thread) -> Reader:
    return Reader(person="alice", within=frozenset({thread.id}))


def _readers(asked: list[Asked], since: int = 0) -> set[Reader]:
    """Whose private chats and files the agent's and the Runner's work in a thread read."""
    return {each.reader for each in asked[since:] if each.at_work and each.reader.within}


async def test_a_message_and_the_one_that_waited_are_answered_reading_as_the_sender(
    ws: Workspace, thread: Thread, runners: MakeRunner, asked: list[Asked]
) -> None:
    script = Script(ask(), say("Monday, then."), say("And booked."))
    runner = runners(make_agent(script, ask=True, output_type=[str, DeferredToolRequests]))
    first = started(await runner.send(ws, thread.id, "When do we launch?"))
    await first.wait()
    answer = AnswerDeferred(run_id=first.run_id, tool_call_id="call_1", answer=in_words("Monday"))
    resumed = started(await runner.answer(ws, answer))
    assert (await runner.send(ws, thread.id, "Book the room")).run is None, "it waits its turn"
    await resumed.wait()
    await settled(thread.id, runner)
    assert script.conversation()[-1] == "Book the room"
    assert _readers(asked) == {_alice_in(thread)}
    assert _looking(asked) == {Reader(person="alice")}, "the run she answered was found as she can"


def _looking(asked: list[Asked], since: int = 0) -> set[Reader]:
    """What the Runner's look-ups read, before it knows the thread they are about."""
    return {each.reader for each in asked[since:] if each.at_work and not each.reader.within}


def _answering(asked: list[Asked]) -> set[tuple[Actor, Reader]]:
    """Who answered a paused run, and what the handle they did it by reads."""
    action = "artifactr:answer_deferred"
    return {(each.actor, each.reader) for each in asked if each.access.action == action}


async def test_a_reply_that_answers_a_question_is_its_writers_inside_the_chat(
    ws: Workspace, thread: Thread, runners: MakeRunner, asked: list[Asked]
) -> None:
    script = Script(ask(), say("Monday, then."))
    runner = runners(make_agent(script, ask=True, output_type=[str, DeferredToolRequests]))
    await started(await runner.send(ws, thread.id, "When do we launch?")).wait()
    await settled(thread.id, runner)
    await ws.as_actor(BOB).post_message(thread.id, "Monday")
    resumed = await runner.ask(ws, thread.id)
    assert resumed is not None
    await resumed.wait()
    await settled(thread.id, runner)
    assert _answering(asked) == {(BOB, _alice_in(thread))}


async def test_what_waited_behind_a_stopped_turn_is_taken_reading_as_the_sender(
    ws: Workspace, thread: Thread, runners: MakeRunner, asked: list[Asked]
) -> None:
    """A stopped run hands its thread over as it is cancelled, with no time to look anything up."""
    held = Gate()

    @contextlib.asynccontextmanager
    async def begins(_session: Session[Gate]) -> AsyncGenerator[None]:
        if not held.release.is_set():
            await held.wait()
        yield

    script = Script(say("Planned."), say("Booked."))
    runner = runners(make_agent(script), turn_context=begins)
    stuck = started(await runner.send(ws, thread.id, "Plan the launch"))
    await held.entered.wait()
    assert (await runner.send(ws, thread.id, "Book the room")).run is None
    since = len(asked)
    assert await runner.stop(stuck.run_id)
    held.release.set()
    await settled(thread.id, runner)
    assert script.conversation() == ["Plan the launch", "Book the room"]
    assert _readers(asked, since) == {_alice_in(thread)}


async def test_somebody_elses_approval_is_theirs_and_read_as_whose_chat_it_is(
    ws: Workspace, thread: Thread, runners: MakeRunner, asked: list[Asked]
) -> None:
    store = Store()
    script = Script(call(TOOL, call_id="a1", **ARGS), say("Published."))
    runner = runners(World(store).agent(script), approvals=store)
    handle = started(await runner.send(ws, thread.id, "Publish the weekly note"))
    await handle.wait()
    await runner.drain()
    [approval] = store.all()
    since = len(asked)
    yes = Answer(approved=True, arguments_digest=arguments_digest(ARGS), surface="slack")
    await store.answer(approval.id, yes, subject=Subject(id="bob"))
    await _completed(ws, handle.run_id)
    await settled(thread.id, runner)
    by_bob = {(UserActor(id="bob"), _alice_in(thread))}
    assert _answering(asked) == by_bob, "Bob answered, from Alice's chat"
    assert _readers(asked, since) == {_alice_in(thread)}


async def test_a_keepers_recovery_reads_in_each_chat_as_whose_it_is(
    storage: InMemoryStorage, thread: Thread, ws: Workspace, runners: MakeRunner, asked: list[Asked]
) -> None:
    other = await ws.create_thread("Another")
    for each in (thread, other):
        await ws.post_message(each.id, "Are you there?")
        await ws.save_cursor(f"artifactr.runner/{each.id}/asked", await ws.head_seq())
    script = Script(say("Yes."), say("Yes."))
    runner = runners(make_agent(script))
    keeper = await Workspaces(storage).keeper("tenant", "ws", actor=SystemActor())
    since = len(asked)
    taken = await runner.recover(keeper)
    await asyncio.gather(*(handle.wait() for handle in taken))
    await settled(thread.id, runner)
    await settled(other.id, runner)
    assert len(taken) == 2
    assert _readers(asked, since) == {
        Reader(everyone=True, within=frozenset({each.id})) for each in (thread, other)
    }, "whoever each chat is private to, and nobody in the other"
    assert _looking(asked, since) == {Reader(everyone=True)}, "it starts from everybody's lists"


async def test_a_recovery_asks_once_what_is_hidden_from_the_runner_however_many_chats(
    storage: InMemoryStorage, ws: Workspace, runners: MakeRunner
) -> None:
    for title in ("One", "Two", "Three"):
        await ws.create_thread(title)
    hears: list[Actor] = []

    async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        hears.append(actor)
        return Visibility()

    workspaces = Workspaces(storage, hidden=hidden)
    runner = runners(make_agent(Script()))
    await runner.recover(await workspaces.keeper("tenant", "ws", actor=SystemActor()))
    assert hears.count(SystemActor(name="runner")) == 1


async def test_an_approval_a_keeper_follows_is_settled_inside_its_chat(
    storage: InMemoryStorage, thread: Thread, ws: Workspace, runners: MakeRunner, asked: list[Asked]
) -> None:
    store = Store()
    script = Script(call(TOOL, call_id="a1", **ARGS), say("Published."))
    first = runners(World(store).agent(script))  # it keeps no store, as a process that died
    handle = started(await first.send(ws, thread.id, "Publish the weekly note"))
    await handle.wait()
    await first.drain()
    second = runners(World(store).agent(script), approvals=store)
    await second.recover(await Workspaces(storage).keeper("tenant", "ws", actor=SystemActor()))
    since = len(asked)
    [approval] = store.all()
    yes = Answer(approved=True, arguments_digest=arguments_digest(ARGS), surface="slack")
    await store.answer(approval.id, yes, subject=Subject(id="bob"))
    await _completed(ws, handle.run_id)
    await settled(thread.id, second)
    assert _readers(asked, since) == {Reader(everyone=True, within=frozenset({thread.id}))}
    assert not _looking(asked, since), "it knew the chat it was following in"


async def test_a_person_compacts_a_chat_from_inside_it(
    ws: Workspace, thread: Thread, runners: MakeRunner, asked: list[Asked]
) -> None:
    """What it finds goes into the chat's summary, so nothing private to them alone may."""
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    runner = runners(make_agent(Script(*AGED), ask=True))
    await age(runner, ws, thread)
    since = len(asked)
    await runner.compact(ws, CompactThread(thread_id=thread.id))
    assert {each.reader for each in asked[since:]} == {_alice_in(thread)}
    assert ALICE in [each.actor for each in asked[since:]]


async def test_a_turn_that_ran_for_somebody_else_reads_nothing_of_whose_handle_it_came_from(
    ws: Workspace, thread: Thread, runners: MakeRunner, asked: list[Asked]
) -> None:
    runner = runners(make_agent(Script(say("Hello, Bob."))))
    await started(await runner.send(ws.as_actor(BOB), thread.id, "Hello")).wait()
    await settled(thread.id, runner)
    assert _readers(asked) == {Reader(within=frozenset({thread.id}))}
    assert ws.reader == Reader(person=ALICE.id)
