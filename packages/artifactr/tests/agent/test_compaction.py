"""Compacting a thread: the command, and what a run does with it (ADR-0110).

A compaction leaves the thread's old tool results out of each request from then on; nothing is
deleted, and no run is told anything. These tests age a thread with real runs (the scripted model
records what each request holds) and compact it with the command every surface sends.
"""

from collections.abc import AsyncIterator, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import (
    DeferredToolRequests,
    FunctionToolset,
    ModelMessage,
    ModelRequest,
    RunContext,
    TextContent,
    ToolReturnPart,
    UserPromptPart,
)

from artifactr.agent import Runner, Session, load_history
from artifactr.agent.shown import shown
from artifactr.core import (
    NOTHING_NEW,
    NOTHING_TO_CLEAR,
    Actor,
    AnswerDeferred,
    CompactThread,
    Forbidden,
    InvalidState,
    RespondToProposal,
    SetFocus,
    SetThreadMode,
    Thread,
    ThreadCompacted,
    UserActor,
    Visibility,
    acting_for,
)
from artifactr.sql import SqlStorage, create_schema
from artifactr.workspace import Access, InMemoryStorage, Workspace, Workspaces
from tests.agent.conftest import (
    ALICE,
    NEWEST_TWO,
    Gate,
    Script,
    Step,
    ask,
    call,
    in_words,
    make_agent,
    make_runner,
    say,
    settle,
    started,
)
from tests.artifact_types import Checklist, Note
from tests.databases import SQL_BACKENDS, empty_database

BOB = UserActor(id="bob", name="Bob")
LINES = [f"Step {n}: the crew of {n} signs the survey, then moves the crane." for n in range(1, 9)]
LEFT_OUT = "was left out to make room."
NO_LINES = say("None.")
"""What a model answers a request for a summary with when it writes no line: a compaction then
leaves what clearing gave (ADR-0112)."""


def read(call_id: str, artifact_id: str = "n1") -> Step:
    return call("read_artifact", call_id, artifact_id=artifact_id)


AGED: list[Step] = [read("c1"), say("Read."), read("c2"), say("Read."), say("Two."), say("Three.")]
"""Four turns of a thread: two that read a long page, then two that don't."""


async def age(runner: Runner[Gate], ws: Workspace, thread: Thread) -> None:
    for words in ("Read it.", "Read it again.", "Is it right?", "Sure?"):
        await started(await runner.send(ws, thread.id, words)).wait()
        await runner.drain()


async def compact(
    runner: Runner[Gate], ws: Workspace, thread: Thread, *, command_id: str = "c"
) -> Any:
    return await runner.execute(ws, CompactThread(thread_id=thread.id), command_id=command_id)


def results(messages: Sequence[ModelMessage]) -> list[ToolReturnPart]:
    return [
        part
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]


@pytest.fixture
async def aged(ws: Workspace, thread: Thread, gate: Gate) -> Script:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    script = Script(*AGED)
    await age(make_runner(make_agent(script, ask=True), gate), ws, thread)
    return script


# ─── the command ──────────────────────────────────────────────────────────────


async def test_a_compaction_is_a_fact_on_the_log_as_whoever_asked(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    runner = make_runner(make_agent(Script(*AGED, say("Four."), say("Five.")), ask=True), gate)
    await age(runner, ws, thread)
    command = CompactThread(thread_id=thread.id, note="keep the survey")
    result = await runner.execute(ws, command, command_id="c1")
    assert result.ok, result.rejection
    [envelope] = [e for e in await ws.read() if isinstance(e.event, ThreadCompacted)]
    event = envelope.event
    assert isinstance(event, ThreadCompacted)
    assert envelope.actor == ALICE, "who asked is the envelope's actor"
    assert (event.thread_id, event.compaction_id, event.note) == (
        thread.id,
        command.compaction_id,
        "keep the survey",
    )
    assert event.form == 1
    assert 0 < event.tokens_after < event.tokens_before
    held = await ws.thread(thread.id)
    assert held.compaction is not None
    assert held.compaction.compaction_id == command.compaction_id
    assert held.compaction.clears_to == event.clears_to
    again = await runner.execute(ws, command, command_id="c1")
    assert again == result, "a repeated command id carries nothing out again"
    assert len([e for e in await ws.read() if isinstance(e.event, ThreadCompacted)]) == 1


async def test_a_thread_with_nothing_older_to_clear_is_refused_plainly(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    runner = make_runner(make_agent(Script(say("Hello.")), ask=True), gate)
    empty = await compact(runner, ws, thread)
    assert not empty.ok
    assert empty.rejection is not None
    assert empty.rejection["type"] == "invalid_state"
    assert NOTHING_TO_CLEAR in empty.rejection["message"]
    await started(await runner.send(ws, thread.id, "Hi")).wait()
    assert not (await compact(runner, ws, thread, command_id="d")).ok, "one turn: still nothing"
    assert (await ws.thread(thread.id)).compaction is None


async def test_a_second_compaction_that_would_clear_nothing_new_is_refused(
    ws: Workspace, thread: Thread, gate: Gate, aged: Script
) -> None:
    runner = make_runner(make_agent(Script(say("Four.")), ask=True), gate)
    assert (await compact(runner, ws, thread, command_id="a")).ok
    first = (await ws.thread(thread.id)).compaction
    again = await compact(runner, ws, thread, command_id="b")
    assert again.rejection is not None
    assert again.rejection["type"] == "invalid_state"
    assert NOTHING_NEW in again.rejection["message"]
    assert (await ws.thread(thread.id)).compaction == first
    assert len([e for e in await ws.read() if isinstance(e.event, ThreadCompacted)]) == 1


async def test_a_missing_thread_is_not_found(ws: Workspace, gate: Gate) -> None:
    runner = make_runner(make_agent(Script(), ask=True), gate)
    result = await runner.execute(ws, CompactThread(thread_id="thr_none"), command_id="c")
    assert result.rejection is not None
    assert result.rejection["type"] == "not_found"


async def test_a_hidden_thread_is_not_found_and_one_that_may_not_be_compacted_is_forbidden(
    gate: Gate,
) -> None:
    secret: set[str] = set()

    async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        person = acting_for(actor) or actor
        return Visibility(threads=frozenset(secret) if person == BOB else frozenset())

    async def authorize(_tenant: str, _workspace: str | None, actor: Actor, access: Access) -> bool:
        return not (actor == BOB and access.action == "artifactr:compact_thread")

    workspaces = Workspaces(
        InMemoryStorage(), hidden=hidden, authorize=authorize, limits=NEWEST_TWO
    )
    alice = await workspaces.open("tenant", "ws", actor=ALICE)
    bob = await workspaces.open("tenant", "ws", actor=BOB)
    shared = await alice.create_thread("Plans")
    private = await alice.create_thread("Private")
    secret.add(private.id)
    runner = make_runner(make_agent(Script(), ask=True), gate)
    unseen = await runner.execute(bob, CompactThread(thread_id=private.id), command_id="a")
    assert unseen.rejection is not None
    assert unseen.rejection["type"] == "not_found", "as one that doesn't exist"
    refused = await runner.execute(bob, CompactThread(thread_id=shared.id), command_id="b")
    assert refused.rejection is not None
    assert refused.rejection["type"] == "forbidden"
    assert Forbidden  # the rejection is the workspace's own


async def test_a_command_committed_without_a_runner_is_refused(
    ws: Workspace, thread: Thread
) -> None:
    with pytest.raises(InvalidState, match="through a Runner"):
        await ws.commit(CompactThread(thread_id=thread.id))


# ─── what a request holds, and what stays whole ───────────────────────────────


async def test_old_results_are_left_out_of_the_next_request_and_kept_whole_in_storage(
    ws: Workspace, thread: Thread, gate: Gate, aged: Script
) -> None:
    script = Script(NO_LINES, say("Five."))
    runner = make_runner(make_agent(script, ask=True), gate)
    assert (await compact(runner, ws, thread)).ok
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    sent = results(script.requests[1])
    assert [part.tool_name for part in sent] == ["read_artifact", "read_artifact"]
    assert [part.tool_call_id for part in sent] == ["c1", "c2"], "each call keeps its result"
    assert [part.content for part in sent] == [
        "[The result of read_artifact was left out to make room.]"
    ] * 2
    saved = results(await load_history(ws, thread.id))
    assert all(LINES[0] in str(part.content) for part in saved), "what is saved is whole"
    assert all(LEFT_OUT not in str(part.content) for part in saved)


async def test_a_run_s_own_messages_stay_whole_beside_what_its_request_is_sent(
    ws: Workspace, thread: Thread, gate: Gate, aged: Script
) -> None:
    seen: list[str] = []
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool
    async def inspect(ctx: RunContext[Session[Gate]]) -> str:
        """Say what the run's own messages hold."""
        seen.extend(str(part.content) for part in results(ctx.messages))
        return "looked"

    script = Script(NO_LINES, call("inspect", "i1"), say("Looked."))
    runner = make_runner(make_agent(script, tools=[tools], ask=True), gate)
    assert (await compact(runner, ws, thread)).ok
    await started(await runner.send(ws, thread.id, "Look at what you hold")).wait()
    assert seen, "the tool saw the run's results"
    assert sum(LINES[0] in text for text in seen) == 2, "ctx.messages holds the two reads whole"
    assert all(LEFT_OUT not in text for text in seen)
    assert LEFT_OUT in str(script.requests[2]), "while the request sent them as a line"
    saved = results(await load_history(ws, thread.id))
    assert sum(LINES[0] in str(part.content) for part in saved) == 2


async def test_a_chat_from_before_compaction_has_no_compaction_in_its_marks(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    runner = make_runner(make_agent(Script(*AGED, NO_LINES, say("Four.")), ask=True), gate)
    await age(runner, ws, thread)
    saved = await load_history(ws, thread.id)
    assert shown(saved).artifacts["n1"][0] == 1
    raw = [
        item.metadata
        for message in saved
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
        for item in part.content
        if isinstance(item, TextContent) and item.metadata
    ]
    assert raw
    assert all("compaction" not in mark["artifactr.shown"] for mark in raw)
    assert (await compact(runner, ws, thread)).ok, "such a chat is compacted as any other"
    await started(await runner.send(ws, thread.id, "Again?")).wait()


# ─── a run that is active, or paused ──────────────────────────────────────────


async def test_a_compaction_during_a_run_holds_from_its_next_request(
    ws: Workspace,
    thread: Thread,
    gate: Gate,
    app_tools: FunctionToolset[Session[Gate]],
    aged: Script,
) -> None:
    script = Script(call("hold", "h1"), NO_LINES, say("Done."))
    runner = make_runner(make_agent(script, tools=[app_tools], ask=True), gate)
    handle = started(await runner.send(ws, thread.id, "Hold on"))
    await gate.entered.wait()
    assert (await compact(runner, ws, thread)).ok, "a running thread is compacted"
    await settle()
    gate.release.set()
    await handle.wait()
    first, _summary, second = script.requests
    assert not any(LEFT_OUT in str(part.content) for part in results(first))
    assert [part.content for part in results(second)][:2] == [
        "[The result of read_artifact was left out to make room.]"
    ] * 2
    assert [part.content for part in results(second)][2:] == ["released"], "its own result: whole"
    assert [part.tool_call_id for part in results(second)] == ["c1", "c2", "h1"]


async def test_a_compaction_while_a_run_waits_for_an_answer_leaves_its_answer_matching(
    ws: Workspace, thread: Thread, gate: Gate, aged: Script
) -> None:
    script = Script(ask("q1", "Which day?"), NO_LINES, say("Kept."))
    runner = make_runner(
        make_agent(script, ask=True, output_type=[str, DeferredToolRequests]), gate
    )
    paused = started(await runner.send(ws, thread.id, "Pick a day"))
    assert isinstance((await paused.wait()).output, DeferredToolRequests)
    assert (await compact(runner, ws, thread)).ok, "a paused thread is compacted"
    answer = AnswerDeferred(run_id=paused.run_id, tool_call_id="q1", answer=in_words("Monday"))
    resumed = await started(await runner.answer(ws, answer)).wait()
    assert resumed.output == "Kept."
    sent = results(script.requests[-1])
    assert [part.tool_call_id for part in sent] == ["c1", "c2", "q1"], "every call has its result"
    assert [part.tool_name for part in sent][-1] == "ask_user"
    assert "Monday" in str(sent[-1].content), "people's words are never left out"
    assert LEFT_OUT not in str(sent[-1].content)
    assert [part.content for part in sent[:2]] == [
        "[The result of read_artifact was left out to make room.]"
    ] * 2


# ─── every kind of open item across a compaction ──────────────────────────────


async def test_an_open_proposal_is_still_open_and_not_told_again(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    await ws.commit(SetThreadMode(thread_id=thread.id, mode="suggest"))
    script = Script(
        read("c1"),
        say("Read."),
        call("edit_text", "c2", artifact_id="n1", old="Step 1:", new="Step 1, late:"),
        say("Proposed."),
        say("Two."),
        say("Three."),
        NO_LINES,
        say("Four."),
    )
    runner = make_runner(make_agent(script, ask=True), gate)
    for words in ("Read it.", "Move step 1.", "Is it right?", "Sure?"):
        await started(await runner.send(ws, thread.id, words)).wait()
    [proposal] = await ws.proposals()
    assert (await compact(runner, ws, thread)).ok
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    kept = [text for text in _told(script.requests[-1]) if "Your proposals awaiting review" in text]
    assert len(kept) == 1, "the mode and the proposals pieces stay: they say nothing of a result"
    assert proposal.id in kept[0]
    assert len([text for text in _told(script.requests[-1]) if "suggest mode" in text]) == 1
    await ws.commit(RespondToProposal(proposal_id=proposal.id, decision="accept"))
    assert (await ws.get(Note, "n1")).data.text.startswith("Step 1, late:")


def _told(messages: Sequence[ModelMessage]) -> list[str]:
    """What the messages tell of the workspace's state, oldest first."""
    return [
        item.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
        for item in part.content
        if isinstance(item, TextContent) and item.metadata
    ]


async def test_what_is_hidden_from_a_turns_person_is_not_sent_and_comes_back_whole_for_the_rest(
    gate: Gate,
) -> None:
    async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        person = acting_for(actor) or actor
        return Visibility(artifacts=frozenset({"n2"}) if person == BOB else frozenset())

    workspaces = Workspaces(
        InMemoryStorage(), types=[Note, Checklist], hidden=hidden, limits=NEWEST_TWO
    )
    alice = await workspaces.open("tenant", "ws", actor=ALICE)
    bob = await workspaces.open("tenant", "ws", actor=BOB)
    thread = await alice.create_thread("Launch")
    await alice.create(Note(text="\n".join(LINES)), artifact_id="n1")
    await alice.create(Note(text="Salaries: 100"), artifact_id="n2")
    await alice.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1", "n2")))
    script = Script(read("c1"), say("Read."), read("c2"), say("Read."), say("Two."), say("Three."))
    script.steps += [NO_LINES, say("Hello, Bob."), say("Back to Alice.")]
    runner = make_runner(make_agent(script, ask=True), gate)
    for words in ("Read it.", "Again.", "Right?", "Sure?"):
        await started(await runner.send(alice, thread.id, words)).wait()
    assert (await compact(runner, alice, thread)).ok
    await started(await runner.send(bob, thread.id, "Hi")).wait()
    assert "Salaries" not in str(script.requests[-1]), "Bob is not sent what is hidden from him"
    assert LEFT_OUT in str(script.requests[-1])
    await started(await runner.send(alice, thread.id, "Hi again")).wait()
    whole = [text for text in _told(script.requests[-1]) if "Salaries: 100" in text]
    assert len(whole) == 1, "Alice's next turn has it, shown whole, once, at the end"


@pytest.fixture(params=SQL_BACKENDS)
async def sql_workspace(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Workspace]:
    async with empty_database(request.param, tmp_path) as database:
        engine = database.engine()
        await create_schema(engine)
        yield await Workspaces(SqlStorage(engine), limits=NEWEST_TWO).open("t", "w", actor=ALICE)


async def test_a_compaction_is_kept_in_sql_and_read_by_the_next_request(
    sql_workspace: Workspace, gate: Gate
) -> None:
    ws = sql_workspace
    thread = await ws.create_thread("Launch")
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    runner = make_runner(make_agent(Script(*AGED, NO_LINES, say("Four.")), ask=True), gate)
    await age(runner, ws, thread)
    assert (await compact(runner, ws, thread)).ok
    held = await ws.thread(thread.id)
    assert held.compaction is not None
    assert held.compaction.clears_to.utcoffset() == timedelta(0), "its moment keeps its zone"
    [envelope] = [e for e in await ws.read() if isinstance(e.event, ThreadCompacted)]
    assert isinstance(envelope.event, ThreadCompacted)
    assert envelope.event.clears_to == held.compaction.clears_to
    size = await ws.thread_usage(thread.id)
    assert size.measured_tokens is not None, "the last count is kept"
    assert size.measured_tokens + size.estimated_tokens >= held.compaction.tokens_after
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    saved = results(await load_history(ws, thread.id))
    assert sum(LINES[0] in str(part.content) for part in saved) == 2, "stored whole in SQL"
