"""What the agent is told of the workspace's state, and that a prompt cache can keep it (ADR-0109).

The first test is the gate: over a thread's requests, as their bodies are sent, each starts with
the whole of the one before it. A change that breaks it makes every later request of every thread
be read again from where it differs.
"""

import itertools
import json
from collections.abc import Collection, Iterator, Mapping
from typing import Any, override

import httpx2
import pytest
from pydantic_ai import Agent, DeferredToolRequests, ModelRequest, ToolReturnPart

from artifactr.agent import ArtifactWorkspace, Runner, Session, load_history
from artifactr.agent.shown import shown, without
from artifactr.core import (
    Actor,
    AnswerDeferred,
    CommandResult,
    CompactThread,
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


def chunks(step: str | tuple[str, dict[str, Any]], number: int) -> Iterator[Mapping[str, Any]]:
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
        answered = chunks(script[len(sent) - 1], len(sent))
        events = [*(json.dumps(chunk) for chunk in answered), "[DONE]"]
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
    assert len(left) == len(saved) - 2, "the messages that only told of n1 are gone"
    requests = [message for message in saved if isinstance(message, ModelRequest)]
    merged = ModelRequest(parts=[part for request in requests for part in request.parts])
    assert shown([merged]).artifacts == {"n1": (1, "Ship Friday")}, "a mark outlives a merge"
    [kept] = without([merged], {"n1"})
    assert [part.part_kind for part in kept.parts] == ["user-prompt"] * (len(merged.parts) - 2)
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


# ─── a compaction between requests (ADR-0110) ─────────────────────────────────

type Step = str | tuple[str, dict[str, Any]]


def read_plan() -> Step:
    return ("read_artifact", {"artifact_id": "plan"})


def step_edit(old: str, new: str) -> Step:
    return ("edit_text", {"artifact_id": "plan", "old": old, "new": new})


LOOKUP_TOOLS = ["read_conversation", "read_summaries", "search_conversation"]


def tools_change_once_to_gain_the_lookup(sent: list[dict[str, Any]]) -> bool:
    """The tools of every request are the first's, but for the three that look the chat up, which
    every request after the first compaction has and none before it (ADR-0121). They change once
    and never go back, so a cache holds all that follows the change."""
    first = sent[0]["tools"]
    names = [[tool["function"]["name"] for tool in body["tools"]] for body in sent]
    after = [at for at, each in enumerate(names) if each != names[0]]
    if not after:
        return True
    gained = sorted(set(names[after[0]]) - set(names[0]))
    return (
        gained == LOOKUP_TOOLS
        and set(names[0]) <= set(names[after[0]])
        and all(body["tools"] == sent[after[0]]["tools"] for body in sent[after[0] :])
        and all(body["tools"] == first for body in sent[: after[0]])
    )


class Chat:
    """A thread over a scripted gateway, whose requests are kept as their bodies were sent."""

    def __init__(self, ws: Workspace, thread: Thread, script: list[Step]) -> None:
        self.ws, self.thread, self.script = ws, thread, script
        self.sent: list[dict[str, Any]] = []
        self.during: dict[int, Any] = {}
        """Something to do as the gateway answers the nth request (counting from 1)."""

        async def answer(request: httpx2.Request) -> httpx2.Response:
            self.sent.append(json.loads(request.content))
            number, body = len(self.sent), self.sent[-1]
            step = self.script[number - 1]
            if (act := self.during.get(number)) is not None:
                await act()  # it may send requests of its own, which come before this answer
            if step == FAILS:
                return httpx2.Response(400, json={"error": {"message": "the model fell over"}})
            if not body.get("stream"):  # the request for a summary is not streamed
                message: dict[str, Any] = {"role": "assistant", "content": step}
                reason = "stop"
                if not isinstance(step, str):
                    name, args = step
                    function = {"name": name, "arguments": json.dumps(args)}
                    call = {"id": "call_s", "type": "function", "function": function}
                    message = {"role": "assistant", "content": None, "tool_calls": [call]}
                    reason = "tool_calls"
                choice = {"index": 0, "message": message, "finish_reason": reason}
                head = {"id": "x", "object": "chat.completion", "created": 0, "model": "local"}
                usage = {
                    "prompt_tokens": 1234,
                    "completion_tokens": 56,
                    "total_tokens": 1290,
                    "prompt_tokens_details": {"cached_tokens": 1000},
                }
                return httpx2.Response(200, json={**head, "choices": [choice], "usage": usage})
            answered = chunks(step, number)
            events = [*(json.dumps(chunk) for chunk in answered), "[DONE]"]
            return httpx2.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text="".join(f"data: {event}\n\n" for event in events),
            )

        self.client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
        model = litellm_model(
            "local", api_base="http://gateway", api_key="k", http_client=self.client
        )
        agent = Agent(
            model,
            deps_type=Session[None],
            output_type=[str, DeferredToolRequests],
            capabilities=[ArtifactWorkspace(types=[Note, Checklist], ask=True)],
        )
        self.runner = Runner(agent, app=None)

    async def say(self, words: str) -> None:
        await started(await self.runner.send(self.ws, self.thread.id, words)).wait()
        await self.runner.drain()  # a database's claim is released a moment after the run ends

    async def compact(self, note: str = "") -> CommandResult:
        result = await self.runner.execute(
            self.ws,
            CompactThread(thread_id=self.thread.id, note=note),
            command_id=f"c{len(self.sent)}",
        )
        assert result.ok, result.rejection
        return result

    async def try_compact(self, note: str = "") -> CommandResult:
        """Compact, whatever comes of it."""
        return await self.runner.execute(
            self.ws,
            CompactThread(thread_id=self.thread.id, note=note),
            command_id=f"c{len(self.sent)}",
        )

    async def edit(self, old: str, new: str) -> None:
        await self.ws.commit((await self.ws.get(Note, "plan")).edit_text(old, new))

    def starts_afresh(self, *, summaries: Collection[int] = ()) -> list[int]:
        """The requests (from 1) that don't start with the whole of the one before them.

        ``summaries`` are the requests that ask for a summary: they are measured, with
        :meth:`extends`, and the requests around them are compared as if they weren't there.
        """
        real = [n for n in range(1, len(self.sent) + 1) if n not in summaries]
        return [
            after
            for before, after in itertools.pairwise(real)
            if self.sent[after - 1]["messages"][: len(self.sent[before - 1]["messages"])]
            != self.sent[before - 1]["messages"]
        ]

    def extends(self, number: int) -> bool:
        """Whether a request starts with the whole of the one before it, and adds one message."""
        before, after = self.sent[number - 2]["messages"], self.sent[number - 1]["messages"]
        return after[: len(before)] == before

    def tools_never_change(self) -> bool:
        return tools_change_once_to_gain_the_lookup(self.sent)

    def body(self, number: int) -> str:
        return json.dumps(self.sent[number - 1]["messages"])


LEFT_OUT = "was left out to make room."
FAILS = "(the gateway answers 400)"


@pytest.fixture
async def chat(ws: Workspace, thread: Thread) -> Chat:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="plan")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("plan",)))
    return Chat(ws, thread, [])


async def test_a_compaction_between_turns_changes_one_request_and_no_other(chat: Chat) -> None:
    chat.script += [
        read_plan(),  # 1
        "Read.",
        "No.",  # 3
        "Fine.",
        "Ok.",  # 5
        "None.",  # 6: the request for a summary, which keeps no line
        "Yes.",  # 7: the first request after the compaction
        step_edit("Step 1, urgent:", "Step 1, late:"),
        "Done.",  # 9
        "Fine.",
    ]
    await chat.say("Read it.")
    await chat.say("Is anything wrong?")
    await chat.edit("Step 1:", "Step 1, urgent:")
    await chat.say("Look again.")
    await chat.say("Ok?")
    await chat.compact()
    await chat.say("And now?")
    await chat.edit("Step 8:", "Step 8, last:")
    await chat.say("Put step 1 later.")
    await chat.say("Fine?")
    await chat.client.aclose()

    assert len(chat.sent) == len(chat.script)
    assert chat.starts_afresh(summaries=[6]) == [7], (
        "once, and each request after starts with the last"
    )
    assert chat.extends(6), "and the request for a summary starts as the last request did"
    assert chat.tools_never_change()
    assert LEFT_OUT not in chat.body(5)
    assert chat.body(7).count(LEFT_OUT) == 1, "the first turn's read, and no other result"
    assert "Step 1: the crew" in chat.body(5)
    told = [
        text
        for message in chat.sent[-1]["messages"]
        if message["role"] == "user" and isinstance(message["content"], list)
        for text in (part["text"] for part in message["content"])
    ]
    assert sum("Step 5:" in text for text in told) == 1, "the plan is shown whole, once more"
    assert "Step 1, urgent: the crew" in told[0], "as it was, with what Alice wrote between turns"


async def test_what_a_kept_turn_read_is_still_what_the_agent_was_shown(chat: Chat) -> None:
    chat.script += [
        read_plan(),
        "Read.",
        read_plan(),
        "Read again.",
        "Ok.",
        "None.",
        "Yes.",
        "Fine.",
    ]
    await chat.say("Read it.")
    await chat.say("Read it again.")
    await chat.say("Ok?")
    await chat.compact()
    await chat.say("And now?")
    await chat.edit("Step 8:", "Step 8, last:")
    await chat.say("Fine?")
    await chat.client.aclose()

    assert chat.starts_afresh(summaries=[6]) == [7]
    assert chat.extends(6)
    assert chat.body(7).count(LEFT_OUT) == 1
    told = [
        text
        for message in chat.sent[-1]["messages"]
        if message["role"] == "user" and isinstance(message["content"], list)
        for text in (part["text"] for part in message["content"])
    ]
    assert sum("As read_artifact returned it" in text for text in told) == 1
    assert sum("Step 5:" in text for text in told) == 0, "the read that is kept is the whole"
    assert sum("The lines that changed since version 1" in text for text in told) == 1


async def test_a_compaction_during_a_run_changes_one_request_and_no_other(
    chat: Chat, ws: Workspace, thread: Thread
) -> None:
    chat.script += [
        read_plan(),  # 1
        "Read.",
        "Nothing wrong.",  # 3
        "Ok.",  # 4
        read_plan(),  # 5: the compaction is made as it is answered
        "None.",  # 6: the request for a summary
        "Read it, and it holds.",  # 7: the first request that leaves results out
        "Anything else?",
    ]
    chat.during[5] = chat.compact
    await chat.say("Read it.")
    await chat.say("Is anything wrong?")
    await chat.say("Ok?")
    await chat.say("Read it once more.")
    await chat.say("Go on.")
    await chat.client.aclose()

    assert chat.starts_afresh(summaries=[6]) == [7]
    assert chat.tools_never_change()
    assert chat.body(7).count(LEFT_OUT) == 1
    assert "Step 1: the crew" in chat.body(5)
    reads = [
        part
        for message in await load_history(ws, thread.id)
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.tool_name == "read_artifact"
    ]
    assert len(reads) == 2
    assert all("Step 1: the crew" in str(part.content) for part in reads), "saved whole"


async def test_two_compactions_in_turn_change_two_requests(chat: Chat) -> None:
    chat.script += [
        read_plan(),  # 1
        "Read.",
        "Two.",  # 3
        "Three.",
        read_plan(),  # 5
        "Read.",
        "None.",  # 7: the request for a summary
        "Five.",  # 8: the first compaction's first request
        "Six.",
        "Seven.",  # 10
        "None.",  # 11: the request for a summary
        "Eight.",  # 12: the second compaction's first request
        "Nine.",
    ]
    await chat.say("One.")
    await chat.say("Two.")
    await chat.say("Three.")
    await chat.say("Four.")
    await chat.compact()
    await chat.say("Five.")
    await chat.say("Six.")
    await chat.say("Seven.")
    await chat.compact()
    await chat.say("Eight.")
    await chat.say("Nine.")
    await chat.client.aclose()

    assert chat.starts_afresh(summaries=[7, 11]) == [8, 12]
    assert chat.extends(7)
    assert chat.extends(11)
    assert chat.tools_never_change()
    assert chat.body(13).count(LEFT_OUT) == 2, "each of the older read results, once"
