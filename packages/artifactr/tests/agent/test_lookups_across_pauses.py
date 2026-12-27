"""What the request after a pause holds of what the request before it looked up (ADR-0121).

A run's pydantic-ai id is new for each segment, after a question and after an approval alike, so
after a pause the rule is a new turn's. Someone with nothing hidden keeps everything across it, and
the request starts with the bytes of the one before. Someone with something hidden has their
agent's lookups left out, and it looks again; and what became hidden during the pause is in no
request after it, whoever read it.
"""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from pydantic_ai import (
    ApprovalRequired,
    DeferredToolRequests,
    FunctionToolset,
    ModelMessage,
    RunContext,
)
from pydantic_ai.messages import ModelMessagesTypeAdapter

from artifactr.agent import Session
from artifactr.core import (
    Actor,
    AnswerDeferred,
    CompactThread,
    UserActor,
    Visibility,
    acting_for,
)
from artifactr.workspace import InMemoryStorage, Workspaces
from artifactr.workspace.storage import Storage
from tests.agent.conftest import (
    ALICE,
    Gate,
    Script,
    ask,
    call,
    in_words,
    make_agent,
    make_runner,
    say,
    started,
)
from tests.agent.test_compaction import AGED, LINES, NO_LINES
from tests.artifact_types import Checklist, Note

BOB = UserActor(id="bob", name="Bob")


def _tools() -> FunctionToolset[Session[Gate]]:
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool
    async def risky(ctx: RunContext[Session[Gate]]) -> str:
        """Ask for an approval."""
        if not ctx.tool_call_approved:
            raise ApprovalRequired
        return "done"

    return tools


def _looked_up(messages: list[ModelMessage]) -> bool:
    return any(getattr(part, "tool_call_id", None) == "s1" for m in messages for part in m.parts)


def _bytes(messages: list[ModelMessage]) -> bytes:
    return ModelMessagesTypeAdapter.dump_json(messages)


@pytest.mark.parametrize("person", [ALICE, BOB], ids=["alice", "bob"])
@pytest.mark.parametrize("pause", ["question", "approval"])
@pytest.mark.parametrize("lookup", ["search_conversation", "read_conversation"])
async def test_after_a_pause_the_lookups_stay_for_those_with_nothing_hidden_and_go_for_the_rest(
    storage: Storage, person: Actor, pause: str, lookup: str
) -> None:
    async def hides(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        who = acting_for(actor) or actor
        return Visibility(artifacts=frozenset({"zz"}) if who == BOB else frozenset())

    workspaces = Workspaces(storage, types=[Note, Checklist], hidden=hides)
    ws = await workspaces.open("t", "w", actor=person)
    thread = await ws.create_thread("x")
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    arguments: dict[str, Any] = (
        {"query": "crane"} if lookup == "search_conversation" else {"around": 3}
    )
    pausing = ask("q1") if pause == "question" else call("risky", "q1")
    script = Script(*AGED, NO_LINES, call(lookup, "s1", **arguments), pausing, say("Ok."))
    runner = make_runner(
        make_agent(script, ask=True, tools=[_tools()], output_type=[str, DeferredToolRequests]),
        Gate(),
    )
    for words in ("Read it", "Again", "Right?", "Sure?"):
        await started(await runner.send(ws, thread.id, words)).wait()
        await runner.drain()
    await runner.execute(ws, CompactThread(thread_id=thread.id), command_id="c")
    run = started(await runner.send(ws, thread.id, "look, then pause"))
    await run.wait()
    before = script.requests[-1]
    answer: Callable[..., AnswerDeferred] = AnswerDeferred
    given = (
        answer(run_id=run.run_id, tool_call_id="q1", answer=in_words("Friday"))
        if pause == "question"
        else answer(run_id=run.run_id, tool_call_id="q1", approved=True)
    )
    await started(await runner.answer(ws, given)).wait()
    await runner.drain()
    after = script.requests[-1]
    assert _looked_up(before)
    assert "interrupted before a result" not in str(after)
    if person == ALICE:
        assert _looked_up(after), "nothing is hidden: the lookup stays after the pause"
        assert _bytes(after[: len(before)]) == _bytes(before), "and the request starts as it did"
    else:
        assert not _looked_up(after), "something is hidden: it is left out, as for a new turn"


async def test_a_file_restricted_during_a_pause_is_in_no_request_after_it() -> None:
    hidden: set[str] = {"zz"}

    async def hides(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        who = acting_for(actor) or actor
        return Visibility(artifacts=frozenset(hidden) if who == BOB else frozenset())

    workspaces = Workspaces(InMemoryStorage(), types=[Note, Checklist], hidden=hides)
    alice = await workspaces.open("t", "w", actor=ALICE)
    bob = await workspaces.open("t", "w", actor=BOB)
    thread = await alice.create_thread("x")
    await alice.create(Note(text="Salaries: 100 for Dora"), artifact_id="n1")
    script = Script(
        call("read_artifact", "r1", artifact_id="n1"),
        call("search_conversation", "s1", query="salaries"),
        ask("q1"),
        say("Ok."),
    )
    runner = make_runner(
        make_agent(script, ask=True, output_type=[str, DeferredToolRequests]), Gate()
    )
    run = started(await runner.send(bob, thread.id, "Read it, then ask"))
    await run.wait()
    assert "Dora" in str(script.requests[-1]), "he could read it then"
    hidden.add("n1")
    given = AnswerDeferred(run_id=run.run_id, tool_call_id="q1", answer=in_words("Friday"))
    await started(await runner.answer(bob, given)).wait()
    after = str(script.requests[-1])
    assert "Dora" not in after
    assert "Salaries" not in after
    assert "interrupted before a result" not in after


async def test_a_lookup_left_out_beside_a_steering_message_leaves_no_interrupted_call(
    storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hides(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        who = acting_for(actor) or actor
        return Visibility(artifacts=frozenset({"zz"}) if who == BOB else frozenset())

    workspaces = Workspaces(storage, types=[Note, Checklist], hidden=hides)
    bob = await workspaces.open("t", "w", actor=BOB)
    thread = await bob.create_thread("x")
    await bob.create(Note(text="\n".join(LINES)), artifact_id="n1")
    script = Script(*AGED, NO_LINES, call("search_conversation", "s1", query="crane"), ask("q1"))
    script.steps.append(say("Ok."))
    runner = make_runner(
        make_agent(script, ask=True, output_type=[str, DeferredToolRequests]), Gate()
    )
    for words in ("Read it", "Again", "Right?", "Sure?"):
        await started(await runner.send(bob, thread.id, words)).wait()
        await runner.drain()
    await runner.execute(bob, CompactThread(thread_id=thread.id), command_id="c")
    real = storage.search

    async def steered(*args: Any, **named: Any) -> Any:
        await bob.post_message(thread.id, "a word while you work")
        await asyncio.sleep(0.05)
        return await real(*args, **named)

    monkeypatch.setattr(storage, "search", steered)
    run = started(await runner.send(bob, thread.id, "look, then ask"))
    await run.wait()
    given = AnswerDeferred(run_id=run.run_id, tool_call_id="q1", answer=in_words("Friday"))
    await started(await runner.answer(bob, given)).wait()
    after = script.requests[-1]
    assert not _looked_up(after)
    assert "interrupted before a result" not in str(after)
    assert "a word while you work" in str(after), "the steering message is still sent"
