"""What the agent is told of the workspace's state, and that a prompt cache can keep it (ADR-0109).

The first test is the gate: over a thread's requests, as their bodies are sent, each starts with
the whole of the one before it. A change that breaks it makes every later request of every thread
be read again from where it differs.
"""

import itertools
import json
from collections.abc import Iterator, Mapping
from typing import Any, override

import httpx2
import pytest
from pydantic_ai import Agent, DeferredToolRequests, ModelRequest

from artifactr.agent import ArtifactWorkspace, Runner, Session, load_history
from artifactr.agent.shown import shown, without
from artifactr.core import (
    Actor,
    AnswerDeferred,
    MarkdownArtifact,
    RespondToProposal,
    SetFocus,
    SetThreadMode,
    Thread,
    UserActor,
    Visibility,
    acting_for,
)
from artifactr.workspace import InMemoryStorage, Workspace, Workspaces
from lattice_core.litellm import litellm_model
from tests.agent.conftest import (
    ALICE,
    Gate,
    Script,
    asking,
    call,
    in_words,
    make_agent,
    make_runner,
    say,
    started,
)
from tests.artifact_types import Checklist, Note

BOB = UserActor(id="bob", name="Bob")


class Page(MarkdownArtifact, name="page"):
    """A page whose text a tool's result leaves out."""

    @override
    def render_for_tool(self) -> str:
        return "a page"


LINES = [f"Step {n}: the crew of {n} signs the survey, then moves the crane." for n in range(1, 9)]


def _chunks(step: str | tuple[str, dict[str, Any]], number: int) -> Iterator[Mapping[str, Any]]:
    """One scripted answer, as an OpenAI-compatible gateway streams it."""
    head = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "local"}
    if isinstance(step, str):
        delta, finish = {"role": "assistant", "content": step}, "stop"
    else:
        name, args = step
        function = {"name": name, "arguments": json.dumps(args)}
        call = {"index": 0, "id": f"call_{number}", "type": "function", "function": function}
        delta, finish = {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"
    yield {**head, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
    yield {**head, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}


async def test_each_request_starts_with_the_whole_of_the_one_before_it(
    ws: Workspace, thread: Thread
) -> None:
    async def edit(old: str, new: str) -> None:
        await ws.commit((await ws.get(Note, "plan")).edit_text(old, new))

    def step(old: str, new: str) -> tuple[str, dict[str, Any]]:
        return ("edit_text", {"artifact_id": "plan", "old": old, "new": new})

    script: list[str | tuple[str, dict[str, Any]]] = [
        "It holds together.",
        step("Step 9:", "Step 1, late:"),  # refused: no such passage, so the model tries again
        step("Step 1, urgent:", "Step 1, late:"),  # what Alice wrote between the turns
        "Done.",
        ("ask_user", asking("Which day?")),
        ("create_artifact", {"kind": "note", "data": {"text": "Monday"}}),
        "Kept.",
        "Nothing is missing.",
    ]
    sent: list[dict[str, Any]] = []

    async def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        if len(sent) == 3:  # Alice edits in the middle of a turn too
            await edit("Step 8:", "Step 8, last:")
        chunks = _chunks(script[len(sent) - 1], len(sent))
        events = [*(json.dumps(chunk) for chunk in chunks), "[DONE]"]
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(f"data: {event}\n\n" for event in events),
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    model = litellm_model("local", api_base="http://gateway", api_key="k", http_client=client)
    agent = Agent(
        model,
        deps_type=Session[None],
        output_type=[str, DeferredToolRequests],
        capabilities=[ArtifactWorkspace(types=[Note, Checklist], ask=True)],
    )
    runner = Runner(agent, app=None)
    await ws.create(Note(text="\n".join(LINES)), artifact_id="plan")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("plan",)))
    await started(await runner.send(ws, thread.id, "Does it hold together?")).wait()
    await edit("Step 1:", "Step 1, urgent:")
    await started(await runner.send(ws, thread.id, "Put step 1 later.")).wait()
    await ws.commit(SetThreadMode(thread_id=thread.id, mode="suggest"))
    paused = started(await runner.send(ws, thread.id, "Keep the day somewhere."))
    await paused.wait()
    chosen = AnswerDeferred(run_id=paused.run_id, tool_call_id="call_5", answer=in_words("Monday"))
    await started(await runner.answer(ws, chosen)).wait()
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=()))
    await started(await runner.send(ws, thread.id, "Is anything missing?")).wait()
    await client.aclose()

    assert len(sent) == len(script)
    for before, after in itertools.pairwise(sent):
        assert after["tools"] == before["tools"]
        assert after["messages"][: len(before["messages"])] == before["messages"]
    plan = await ws.get(Note, "plan")
    assert plan.data.text.startswith("Step 1, late:"), "the agent changed what Alice had written"
    told = [
        message["content"][0]["text"]
        for message in sent[-1]["messages"]
        if message["role"] == "user" and isinstance(message["content"], list)
    ]
    assert sum("Step 4:" in text for text in told) == 1, "the whole plan is sent once"


async def test_a_change_is_told_as_the_lines_that_changed(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    script = Script(say("Read."), say("Seen."), say("Still seen."))
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(ws, thread.id, "Read it")).wait()
    await ws.commit((await ws.get(Note, "n1")).edit_text("Step 3:", "Step 3, first:"))
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    whole, changed = script.told(1)
    assert "\n".join(LINES) in whole
    assert changed == (
        '<workspace-state>\n<artifact id="n1" kind="note" version="2">\n'
        "The lines that changed since version 1:\n@@ -3 +3 @@\n"
        f"-{LINES[2]}\n+{LINES[2].replace('Step 3:', 'Step 3, first:')}\n"
        "</artifact>\n</workspace-state>"
    )
    assert script.told(2) == [whole, changed], "what didn't change isn't told again"


async def test_a_change_that_is_most_of_an_artifact_is_told_whole(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="Ship Friday"), artifact_id="n1")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    script = Script(say("Read."), say("Seen."))
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(ws, thread.id, "Read it")).wait()
    await ws.commit((await ws.get(Note, "n1")).edit_text("Friday", "Monday"))
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    assert 'version="2">\nShip Monday\n</artifact>' in script.told(1)[-1]


async def test_a_change_past_what_is_shown_says_so(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="x" * 5000 + " Friday"), artifact_id="n1")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    script = Script(say("Read."), say("Seen."))
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(ws, thread.id, "Read it")).wait()
    await ws.commit((await ws.get(Note, "n1")).edit_text("Friday", "Monday"))
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    assert "What is shown of it is as it was in version 1." in script.told(1)[-1]


async def test_what_the_agent_just_read_is_not_shown_again(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="n1")
    script = Script(call("read_artifact", artifact_id="n1"), say("Read."), say("Seen."))
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(ws, thread.id, "Read it")).wait()
    await ws.commit((await ws.get(Note, "n1")).edit_text("Step 3:", "Step 3, first:"))
    await started(await runner.send(ws, thread.id, "And now?")).wait()
    [read, changed] = script.told(2)
    assert "As read_artifact returned it to you." in read
    assert LINES[0] not in read
    assert "+Step 3, first:" in changed, "a change is told against what was read"


async def test_what_a_tool_leaves_out_of_an_artifact_is_still_shown(gate: Gate) -> None:
    """A type may leave text out of a tool's result, as a mini app's HTML: a read isn't enough."""
    workspaces = Workspaces(InMemoryStorage(), types=[Page])
    ws = await workspaces.open("tenant", "ws", actor=ALICE)
    thread = await ws.create_thread("Launch")
    await ws.create(Page(text="<h1>Launch</h1>"), artifact_id="p1")
    script = Script(call("read_artifact", artifact_id="p1"), say("Read."))
    await started(await make_runner(make_agent(script), gate).send(ws, thread.id, "Read it")).wait()
    [read] = script.answers()
    assert "<h1>" not in read
    [told] = script.told(1)
    assert "<h1>Launch</h1>" in told


async def test_the_mode_and_proposals_are_told_as_they_change(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="Ship Friday"), artifact_id="n1")
    await ws.commit(SetThreadMode(thread_id=thread.id, mode="suggest"))
    script = Script(
        call("edit_text", artifact_id="n1", old="Friday", new="Monday"), say("Proposed."), say("Ok")
    )
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(ws, thread.id, "Move it")).wait()
    [proposal] = await ws.proposals()
    await ws.commit(RespondToProposal(proposal_id=proposal.id, decision="reject"))
    await ws.commit(SetThreadMode(thread_id=thread.id, mode="edit"))
    await started(await runner.send(ws, thread.id, "Never mind")).wait()
    news = script.told(2)[len(script.told(1)) :]
    assert news == [
        "<workspace-state>\nThis thread is no longer in suggest mode.\n</workspace-state>",
        "<workspace-state>\nNone of your proposals awaits review now.\n</workspace-state>",
    ]


async def test_an_artifact_no_longer_followed_is_told_once(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="Ship Friday"), artifact_id="n1")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    script = Script(say("Read."), say("Ok."), say("Ok."), say("Read."))
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(ws, thread.id, "Read it")).wait()
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=()))
    await started(await runner.send(ws, thread.id, "Leave it")).wait()
    await started(await runner.send(ws, thread.id, "Go on")).wait()
    assert "This thread no longer follows n1" in script.told(1)[-1]
    assert script.told(2) == script.told(1)
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    await started(await runner.send(ws, thread.id, "Read it again")).wait()
    assert "Ship Friday" in script.told(3)[-1], "followed again, it is shown again, whole"


async def test_a_turn_for_someone_an_artifact_is_hidden_from_is_not_sent_it(gate: Gate) -> None:
    """A thread's messages are everyone's in it: what Alice's turn was shown isn't Bob's to see."""

    async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        person = acting_for(actor) or actor
        return Visibility(artifacts=frozenset({"n1"}) if person == BOB else frozenset())

    workspaces = Workspaces(InMemoryStorage(), types=[Note, Checklist], hidden=hidden)
    alice = await workspaces.open("tenant", "ws", actor=ALICE)
    bob = await workspaces.open("tenant", "ws", actor=BOB)
    thread = await alice.create_thread("Launch")
    await alice.create(Note(text="Salaries: 100"), artifact_id="n1")
    await alice.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    script = Script(say("Read."), say("Hello, Bob."), say("Still here."))
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(alice, thread.id, "Read it")).wait()
    await started(await runner.send(bob, thread.id, "Hi")).wait()
    await started(await runner.send(alice, thread.id, "Go on")).wait()
    [shown_to_alice] = script.told(0)
    assert "Salaries: 100" in shown_to_alice
    assert "Salaries: 100" not in str(script.requests[1]), "nor anywhere else in Bob's turn"
    assert script.told(1) == []
    assert script.told(2) == [shown_to_alice], "Alice's next turn has it where it was"


async def test_messages_left_with_nothing_are_left_out(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    await ws.create(Note(text="Ship Friday"), artifact_id="n1")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    runner = make_runner(make_agent(Script(say("Read."))), gate)
    await started(await runner.send(ws, thread.id, "Read it")).wait()
    saved = await load_history(ws, thread.id)
    assert shown(saved).artifacts == {"n1": (1, "Ship Friday")}
    assert without(saved, frozenset()) is saved
    assert without(saved, {"n2"}) == saved
    left = without(saved, {"n1"})
    assert len(left) == len(saved) - 1, "the message that only showed n1 is gone"
    requests = [message for message in saved if isinstance(message, ModelRequest)]
    merged = ModelRequest(parts=[part for request in requests for part in request.parts])
    assert shown([merged]).artifacts == {"n1": (1, "Ship Friday")}, "a mark outlives a merge"
    [kept] = without([merged], {"n1"})
    assert [part.part_kind for part in kept.parts] == ["user-prompt"] * (len(merged.parts) - 1)
    assert shown([kept]).artifacts == {}


@pytest.mark.parametrize("limit", [0, 11])
async def test_a_followed_artifact_is_shown_as_far_as_the_limit(
    ws: Workspace, thread: Thread, limit: int
) -> None:
    await ws.create(Note(text="Ship Friday"), artifact_id="n1")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("n1",)))
    script = Script(say("ok"))
    agent = Agent(
        script.model,
        deps_type=Session[None],
        capabilities=[ArtifactWorkspace(types=[Note], max_render_chars=limit)],
    )
    await agent.run("hi", deps=Session.start(ws, thread.id, app=None))
    assert f'version="1">\n{"Ship Friday"[:limit]}\n</artifact>' in script.told(0)[0]
