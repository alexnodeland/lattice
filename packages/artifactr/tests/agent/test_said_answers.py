"""What a person answers to the agent is found once, as what it was (ADR-0121)."""

from pydantic_ai import DeferredToolRequests

from artifactr.core import AnswerDeferred, Thread
from artifactr.workspace import Workspace
from tests.agent.conftest import Gate, Script, ask, in_words, make_agent, make_runner, say

ASKING = [str, DeferredToolRequests]


async def test_an_answer_typed_as_a_message_is_one_hit_and_not_two(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    script = Script(ask("q1", "Which day?"), say("Tuesdayish then."))
    runner = make_runner(make_agent(script, ask=True, output_type=ASKING), gate)
    paused = (await runner.send(ws, thread.id, "Plan it")).run
    assert paused is not None
    await paused.wait()
    resumed = (await runner.send(ws, thread.id, "Tuesdayish please")).run
    assert resumed is not None
    await resumed.wait()
    assert [hit.kind for hit in (await ws.search(thread.id, "please")).hits] == ["message"]


async def test_an_answer_given_as_an_answer_is_found_as_one(
    ws: Workspace, thread: Thread, gate: Gate
) -> None:
    script = Script(ask("q1", "Which day?"), say("Done."))
    runner = make_runner(make_agent(script, ask=True, output_type=ASKING), gate)
    paused = (await runner.send(ws, thread.id, "Plan it")).run
    assert paused is not None
    await paused.wait()
    given = AnswerDeferred(run_id=paused.run_id, tool_call_id="q1", answer=in_words("Friday"))
    resumed = (await runner.answer(ws, given)).run
    assert resumed is not None
    await resumed.wait()
    assert [hit.kind for hit in (await ws.search(thread.id, "friday")).hits] == ["answer"]
