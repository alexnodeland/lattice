"""What an earlier turn read of an artifact hidden from whom a turn acts for isn't sent to it.

A thread's messages are everyone's in it. Alice may see ``n1`` and Bob may not, so a turn for Bob
holds nothing her turns were shown, read or wrote of it (ADR-0062's amendment).
"""

from collections.abc import Iterable
from dataclasses import replace
from itertools import pairwise
from typing import Any

import pytest
from pydantic_ai import (
    DeferredToolRequests,
    FunctionToolset,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.messages import RetryInfo

from artifactr.agent import Session
from artifactr.agent.shown import proposals_in, proposals_told, without
from artifactr.core import (
    Actor,
    AnswerDeferred,
    ArchiveArtifact,
    CompactThread,
    Forbidden,
    Proposal,
    RespondToProposal,
    SetThreadMode,
    Thread,
    UserActor,
    Visibility,
    acting_for,
)
from artifactr.workspace import InMemoryStorage, Workspace, Workspaces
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
SECRET = "Salaries: 100"


class Shared:
    """A thread Alice and Bob are both in, and what is hidden from Bob in its workspace."""

    def __init__(self, workspaces: Workspaces, hidden: set[str]) -> None:
        self.workspaces = workspaces
        self.hidden = hidden
        self.alice: Workspace
        self.bob: Workspace
        self.thread: Thread


@pytest.fixture
async def shared() -> Shared:
    hidden: set[str] = set()

    async def hides(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        person = acting_for(actor) or actor
        return Visibility(artifacts=frozenset(hidden) if person == BOB else frozenset())

    made = Shared(Workspaces(InMemoryStorage(), types=[Note, Checklist], hidden=hides), hidden)
    made.alice = await made.workspaces.open("tenant", "ws", actor=ALICE)
    made.thread = await made.alice.create_thread("Launch")
    await made.alice.create(Note(text=SECRET), artifact_id="n1")
    await made.alice.create(Note(text="Lunch: noon"), artifact_id="m2")
    return made


async def as_bob(shared: Shared) -> Workspace:
    """Bob's own handle, which asks afresh what is hidden from him."""
    return await shared.workspaces.open("tenant", "ws", actor=BOB)


def paired(messages: Iterable[ModelMessage]) -> None:
    """Every call has its one answer after it, and every answer its call before it."""
    open_calls: list[str] = []
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolCallPart):
                open_calls.append(part.tool_call_id)
            elif isinstance(part, ToolReturnPart):
                open_calls.remove(part.tool_call_id)
    assert open_calls == []


def read(artifact_id: str, call_id: str) -> ModelResponse:
    return call("read_artifact", call_id, artifact_id=artifact_id)


EARLIER: dict[str, list[ModelResponse]] = {
    "read": [read("n1", "c1")],
    "edited": [
        call("edit_text", "c1", artifact_id="n1", old=SECRET, new=f"{SECRET}, 200"),
    ],
    "refused": [
        call("edit_text", "c1", artifact_id="n1", old="Salaries: 1000", new=SECRET),
    ],
    "archived": [call("archive_artifact", "c1", artifact_id="n1")],
    "listed": [call("list_artifacts", "c1")],
    "read twice, by one id": [read("m2", "c1"), read("n1", "c1")],
}


@pytest.mark.parametrize("earlier", EARLIER.values(), ids=EARLIER.keys())
async def test_a_turn_isnt_sent_what_another_read_or_wrote_of_what_is_hidden_from_its_person(
    shared: Shared, gate: Gate, earlier: list[ModelResponse]
) -> None:
    shared.hidden.add("n1")
    script = Script(*earlier, say("It is done."), say("Hello, Bob."), say("Go on."))
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(shared.alice, shared.thread.id, "See to it")).wait()
    turn = len(earlier) + 1
    assert "n1" in str(script.requests[turn - 1]), "Alice's own turn holds it"
    await started(await runner.send(await as_bob(shared), shared.thread.id, "Hi")).wait()
    sent = script.requests[turn]
    assert "n1" not in str(sent)
    assert "Salaries" not in str(sent)
    assert "It is done." in str(sent), "what the agent said to everyone stays"
    paired(sent)
    await started(await runner.send(shared.alice, shared.thread.id, "And now?")).wait()
    again = str(script.requests[turn + 1])
    assert "n1" in again, "nothing is gone from the thread: Alice's next turn has it"


@pytest.mark.parametrize("mode", ["edit", "suggest"])
async def test_a_call_that_made_what_is_now_hidden_goes_too(
    shared: Shared, gate: Gate, mode: Any
) -> None:
    """Its arguments hold the text, and name no artifact: what it returned does, or a proposal."""
    script = Script(
        call("create_artifact", "c1", kind="note", data={"text": "Bonus: 7"}),
        say("Made."),
        say("Hello, Bob."),
        say("Again."),
    )
    runner = make_runner(make_agent(script), gate)
    await shared.alice.commit(SetThreadMode(thread_id=shared.thread.id, mode=mode))
    await started(await runner.send(shared.alice, shared.thread.id, "Note the bonus")).wait()
    for proposal in await shared.alice.proposals():
        await shared.alice.commit(RespondToProposal(proposal_id=proposal.id, decision="accept"))
    [made] = [a.id for a in await shared.alice.artifacts() if a.id not in ("n1", "m2")]
    await started(await runner.send(await as_bob(shared), shared.thread.id, "Hi")).wait()
    assert "Bonus: 7" in str(script.requests[2]), "while nothing hides it, Bob's turn has it"
    shared.hidden.add(made)
    await started(await runner.send(await as_bob(shared), shared.thread.id, "Hi again")).wait()
    sent = str(script.requests[3])
    assert "Bonus" not in sent
    assert made not in sent
    assert "prp_" not in sent
    paired(script.requests[3])


async def test_a_call_whose_result_a_compaction_cleared_is_still_known_by_it(
    shared: Shared, gate: Gate
) -> None:
    """A result alone may name what the call is about, and a compaction leaves it out."""
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool_plain
    def write_up(text: str) -> str:
        return f"Written to n1, {len(text)} characters. " + "All is well. " * 50

    turns = [say(f"Turn {n}.") for n in range(4)]
    no_summary = say("I would rather not.")  # so the turns are cleared, and no line replaces them
    script = Script(call("write_up", "c1", text="Bonus: 7"), *turns, no_summary, say("Hello."))
    runner = make_runner(make_agent(script, tools=[tools]), gate)
    for text in ("Write it up", "Thanks", "And?", "Go on"):
        await started(await runner.send(shared.alice, shared.thread.id, text)).wait()
    await runner.drain()
    await runner.compact(shared.alice, CompactThread(thread_id=shared.thread.id))
    bob = await as_bob(shared)
    await started(await runner.send(bob, shared.thread.id, "Hi")).wait()
    assert "All is well" not in str(script.requests[-1])
    assert "Bonus" in str(script.requests[-1]), "a compaction leaves the call's arguments"
    await runner.drain()
    shared.hidden.add("n1")
    script.steps.append(say("Hello."))
    await started(await runner.send(await as_bob(shared), shared.thread.id, "Hi")).wait()
    assert "Bonus" not in str(script.requests[-1])
    paired(script.requests[-1])


async def test_a_run_another_person_answers_goes_on_without_what_it_had_read(
    shared: Shared, gate: Gate
) -> None:
    """Alice's run read ``n1`` and paused on a question, in one answer of the model's."""
    shared.hidden.add("n1")
    script = Script(
        ModelResponse(
            parts=[
                ThinkingPart("Salaries come first."),
                *read("n1", "c1").parts,
                *read("m2", "c2").parts,
                *call("ask_user", "c3", **asking("Which day?")).parts,
            ]
        ),
        read("m2", "c4"),
        say("Friday it is."),
    )
    agent = make_agent(script, ask=True, output_type=[str, DeferredToolRequests])
    runner = make_runner(agent, gate)
    paused = started(await runner.send(shared.alice, shared.thread.id, "Pick a day"))
    await paused.wait()
    answer = AnswerDeferred(run_id=paused.run_id, tool_call_id="c3", answer=in_words("Friday"))
    await started(await runner.answer(await as_bob(shared), answer)).wait()
    first, second = script.requests[1:]
    for sent in (first, second):
        assert "n1" not in str(sent)
        assert "Salaries" not in str(sent), "nor what the model thought of it"
        assert "Which day?" in str(sent)
        assert "Friday" in str(sent), "Bob's answer is there"
        assert "Lunch: noon" in str(sent), "and what else the run had read"
        paired(sent)
    assert second[: len(first)] == first, "one run's requests still start with the last one"


@pytest.mark.parametrize("approved", [True, False], ids=["approved", "declined"])
async def test_no_one_approves_what_they_may_not_see(
    shared: Shared, gate: Gate, approved: bool
) -> None:
    """Bob is shown a call to approve without what it says, so he can only decline it."""
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool_plain(requires_approval=True)
    def send(artifact_id: str) -> str:
        return f"Sent {artifact_id}."

    script = Script(call("send", "c1", artifact_id="n1"), say("All done."))
    agent = make_agent(script, tools=[tools], output_type=[str, DeferredToolRequests])
    runner = make_runner(agent, gate)
    shared.hidden.add("n1")
    paused = started(await runner.send(shared.alice, shared.thread.id, "Send it"))
    await paused.wait()
    bob = await as_bob(shared)
    assert [r.args for r in (await bob.run(paused.run_id)).pending] == [{}]
    answer = AnswerDeferred(run_id=paused.run_id, tool_call_id="c1", approved=approved)
    if approved:
        with pytest.raises(Forbidden, match="you may not see"):
            await runner.answer(bob, answer)
        assert len(script.requests) == 1, "nothing went on"
        await started(await runner.answer(shared.alice, answer)).wait()
        assert script.tool_returns(1) == ["Sent n1."]
        return
    await started(await runner.answer(bob, answer)).wait()
    [asked_for] = [p for m in script.requests[1] for p in m.parts if isinstance(p, ToolCallPart)]
    assert asked_for.args == {}, "his turn goes on with a call that says nothing"
    paired(script.requests[1])


def thinking(*parts: TextPart | ToolCallPart) -> ModelResponse:
    """A response of a model that thinks first, with its provider's ids."""
    named = [replace(part, id=f"i{n}") for n, part in enumerate(parts)]
    return ModelResponse(parts=[ThinkingPart("Hm.", signature="s"), *named])


async def test_each_request_starts_as_the_last_up_to_its_persons_own_last_turn(
    shared: Shared, gate: Gate
) -> None:
    """What leaving out costs a prompt cache: a turn's own thoughts are sent while it runs, and
    not from the next turn on, so each turn reads the one before it afresh, and nothing older."""
    shared.hidden.add("n1")
    lunch = ToolCallPart("read_artifact", {"artifact_id": "m2"}, "c2")
    script = Script(read("n1", "c1"), *[thinking(TextPart("Done."))])
    for _ in range(3):
        script.steps += [thinking(lunch), thinking(TextPart("Noon."))]
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(shared.alice, shared.thread.id, "See to it")).wait()
    for _ in range(3):
        await started(await runner.send(await as_bob(shared), shared.thread.id, "Lunch?")).wait()
    turns = [script.requests[n : n + 2] for n in (2, 4, 6)]
    for first, second in turns:
        assert second[: len(first)] == first, "within a turn, each starts with the last"
    for (_, last), (first, _) in pairwise(turns):
        own = max(n for n, message in enumerate(last) if "Lunch?" in str(message))
        assert first[: own + 1] == last[: own + 1], "what is older than the last turn is as sent"
        assert "Hm." in str(last[own + 1 :])
        assert "Hm." not in str(first), "the last turn's thoughts have gone"


async def test_what_a_runs_own_calls_were_answered_stays(shared: Shared, gate: Gate) -> None:
    """They were carried out as Bob, so what they say is his to see."""
    script = Script(read("n1", "c1"), say("Can't."))
    shared.hidden.add("n1")
    runner = make_runner(make_agent(script), gate)
    await started(await runner.send(await as_bob(shared), shared.thread.id, "Read n1")).wait()
    last = script.requests[-1]
    assert "n1 does not exist" in str(last), "it is told what Bob is"
    assert SECRET not in str(last)
    paired(last)


def asked(text: str, *, run_id: str = "r1") -> ModelRequest:
    return ModelRequest(parts=[UserPromptPart(text)], run_id=run_id)


def called(*parts: ToolCallPart | TextPart | ThinkingPart, run_id: str = "r1") -> ModelResponse:
    return ModelResponse(parts=list(parts), run_id=run_id, provider_response_id="resp_1")


def returned(call_id: str, content: Any, *, run_id: str = "r1") -> ModelRequest:
    return ModelRequest(parts=[ToolReturnPart("read_artifact", content, call_id)], run_id=run_id)


def reading(args: str | dict[str, Any] | None, call_id: str = "c1") -> ToolCallPart:
    return ToolCallPart("read_artifact", args, call_id, id="fc_1")


def test_nothing_hidden_leaves_the_very_messages() -> None:
    messages = [asked("Hi"), called(reading({"artifact_id": "n1"})), returned("c1", SECRET)]
    assert without(messages, set()) is messages
    assert without(messages, {"n9"}) is messages


@pytest.mark.parametrize(
    "args",
    [
        {"artifact_id": "n1"},
        {"id": "n1"},
        {"of": [{"n1": True}]},
        '{"artifact_id": "n1"}',
        '{"artifact_id": "n\\u0031"}',
        '{"artifact_id": "n1", "te',
    ],
    ids=["by name", "by another name", "deep", "as text", "escaped", "cut off"],
)
def test_a_call_names_what_its_arguments_say_however_they_say_it(args: Any) -> None:
    messages = [asked("Hi"), called(reading(args)), returned("c1", SECRET), called(TextPart("Ok"))]
    assert [m.parts for m in without(messages, {"n1"})] == [messages[0].parts, messages[3].parts]


def test_an_id_a_result_writes_as_json_does_is_found() -> None:
    messages = [asked("Hi"), called(reading({})), returned("c1", {"of": ["plan-é"]})]
    escaped = [asked("Hi"), called(reading({})), returned("c1", '{"of": ["plan-\\u00e9"]}')]
    assert without(messages, {"plan-é"}) == messages[:1]
    assert without(escaped, {"plan-é"}) == escaped[:1]


def test_what_was_thought_before_is_kept_and_what_was_thought_from_there_on_goes() -> None:
    before = called(ThinkingPart("Hello."), TextPart("Hi", id="msg_1"))
    messages = [
        asked("Hi"),
        before,
        asked("Read it"),
        called(ThinkingPart("A read."), reading({"artifact_id": "n1"})),
        returned("c1", SECRET),
        called(ThinkingPart("100 each."), TextPart("Read.", id="msg_2")),
        asked("Read the other"),
        called(ThinkingPart("Not 100."), reading({"artifact_id": "m2"}, "c2")),
        returned("c2", "Lunch: noon"),
        asked("And?", run_id="r2"),
        called(ThinkingPart("Bob asks."), reading({"artifact_id": "m2"}, "c3"), run_id="r2"),
        returned("c3", "Lunch: noon", run_id="r2"),
    ]
    sent = without(messages, {"n1"}, run_id="r2")
    assert sent[:3] == messages[:3], "what came before is as it was, so a cache keeps it"
    assert sent[1] is before
    _, _, _, said, _, read_other, *rest = sent
    assert said.parts == [TextPart("Read.")], "without its provider's id, which names the thought"
    assert isinstance(said, ModelResponse)
    assert said.provider_response_id is None, "a provider would answer from what it keeps"
    assert read_other.parts == [ToolCallPart("read_artifact", {"artifact_id": "m2"}, "c2")]
    assert rest == messages[8:], "this run's own are its person's"
    paired(sent)


def test_a_call_given_its_answer_in_this_run_stays_without_its_arguments() -> None:
    messages = [
        asked("Edit it"),
        called(reading({"artifact_id": "n1"})),
        returned("c1", "artifact n1 does not exist", run_id="r2"),
    ]
    _, call_sent, answer = without(messages, {"n1"}, run_id="r2")
    assert call_sent.parts == [ToolCallPart("read_artifact", {}, "c1")]
    assert answer == messages[2], "the answer is this run's own"


def test_a_call_of_this_run_by_an_earlier_ones_id_is_not_taken_for_it() -> None:
    """A local model's server may count its calls from one again in each run."""
    earlier = [asked("Read"), called(reading({"artifact_id": "n1"})), returned("c1", SECRET)]
    now = [
        asked("Hi", run_id="r2"),
        called(reading({"artifact_id": "m2"}), run_id="r2"),
        returned("c1", "Lunch: noon", run_id="r2"),
    ]
    assert without([*earlier, *now], {"n1"}, run_id="r2") == [earlier[0], *now]


def test_an_answer_without_its_call_and_the_notes_that_name_it_go() -> None:
    notes = "<workspace-changes>\n- bob edited n1 to v2\n</workspace-changes>"
    retry = ToolReturnPart("edit_text", "no such passage in n1", "c8", outcome="retried")
    feedback = RetryFeedbackPart("n1 is not a day", retry=RetryInfo("model_retry"))
    messages: list[ModelMessage] = [
        asked("Hi"),
        returned("c9", "n1 (note, v1)"),
        ModelRequest(parts=[retry]),
        ModelRequest(parts=[feedback]),
        asked(notes),
        asked(notes, run_id="r2"),
        ModelRequest(parts=[feedback], run_id="r2"),
        asked("Is n1 done?"),
    ]
    assert without(messages, {"n1"}, run_id="r2") == [messages[0], *messages[5:]], (
        "a person's words stay, and what this run was told"
    )


def test_the_proposals_messages_name_are_those_told_and_those_made() -> None:
    change = ArchiveArtifact(artifact_id="n1", base_version=1)
    told = proposals_told([Proposal(id="prp_3", change=change, proposed_by=ALICE)])
    messages = [
        asked("prp_1"),
        returned("c1", "Proposed as prp_2. A person will review it"),
        ModelRequest(parts=[told]),
        ModelRequest(
            parts=[ToolReturnPart("withdraw", "prp_4 is decided", "c2", outcome="retried")]
        ),
    ]
    assert proposals_in(messages) == {"prp_2", "prp_3", "prp_4"}, "a person's words name none"
