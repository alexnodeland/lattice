"""A turn's limit of requests to the model, which stops it with its work kept (ADR-0119)."""

import contextlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

import httpx2
import pytest
from pydantic_ai import (
    Agent,
    DeferredToolRequests,
    FunctionToolset,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    RunContext,
    TextPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.usage import UsageLimits

from artifactr.agent import (
    DEFAULT_REQUESTS,
    ArtifactWorkspace,
    EndedTurn,
    Runner,
    Session,
    TurnRequestsReached,
    function_model,
)
from artifactr.agent.capability import _told
from artifactr.agent.runner import _requests_used
from artifactr.core import (
    Actor,
    AnswerDeferred,
    CreateThread,
    ExternalAgentActor,
    RunEnded,
    RunStarted,
    SetFocus,
    Thread,
    UserActor,
)
from artifactr.workspace import InMemoryStorage, Limits, Workspace, Workspaces
from lattice_core.litellm import litellm_model
from lattice_core.settings import KNOWN_SETTINGS, TURN_REQUESTS, SettingsDefaults, Value
from tests.agent.conftest import (
    ALICE,
    Gate,
    MakeRunner,
    Script,
    ask,
    call,
    in_words,
    make_agent,
    say,
    settle,
    settled,
    started,
)
from tests.agent.test_shown import chunks
from tests.artifact_types import Note


def _ping() -> FunctionToolset[Session[Gate]]:
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool_plain
    def ping() -> str:
        """Answer at once."""
        return "pong"

    return tools


def _limited(requests: int) -> Limits:
    return Limits(SettingsDefaults(operator={TURN_REQUESTS: requests}))


async def _workspace(requests: int) -> Workspace:
    return await Workspaces(InMemoryStorage(), limits=_limited(requests)).open(
        "tenant", "ws", actor=ALICE
    )


def _pings(count: int) -> list[ModelResponse]:
    return [call("ping", f"call_{i}") for i in range(1, count + 1)]


async def test_a_turn_that_reaches_its_limit_is_stopped_with_its_work_kept(
    runners: MakeRunner,
) -> None:
    ws = await _workspace(3)
    thread = await ws.create_thread("Launch")
    script = Script(*_pings(3), say("never reached"), say("Where I was."))
    runner = runners(make_agent(script, tools=[_ping()]))
    handle = started(await runner.send(ws, thread.id, "Ping."))
    with pytest.raises(TurnRequestsReached) as reached:
        await handle.wait()
    assert reached.value.limit == 3
    assert len(script.requests) == 3, "no request past the limit"

    ended = [e.event for e in await ws.read(threads={thread.id}) if isinstance(e.event, RunEnded)]
    assert [(e.status, e.reason, e.limit, e.error) for e in ended] == [
        ("stopped", "turn_requests", 3, None)
    ]
    assert ended[0].usage is not None
    assert ended[0].usage.requests == 3
    assert (await ws.run(handle.run_id)).status == "stopped"

    saved = [m for chunk in await ws.history(thread.id) for m in _messages(chunk.messages)]
    assert [type(m).__name__ for m in saved] == ["ModelRequest", "ModelResponse"] * 3 + [
        "ModelRequest"
    ], "everything, to the tool results of the last response"
    last = saved[-1]
    assert isinstance(last, ModelRequest)
    assert [p.content for p in last.parts if isinstance(p, ToolReturnPart)] == ["pong"]

    kept, _ = await ws.kept_context(thread.id)
    latest = await ws.thread_usage(thread.id)
    assert kept.measured_tokens == latest.measured_tokens, "the thread kept what it measured"
    assert kept.measured_tokens

    sent = started(await runner.send(ws, thread.id, "Go on."))
    await sent.wait()
    assert len(script.requests) == 4
    assert _bytes(script.requests[3][:5]) == _bytes(script.requests[2]), "the same start"


def _messages(raw: bytes) -> list[ModelRequest | ModelResponse]:
    return ModelMessagesTypeAdapter.validate_json(raw)


def _bytes(messages: Sequence[ModelMessage]) -> bytes:
    return ModelMessagesTypeAdapter.dump_json(list(messages))


READS: Sequence[tuple[str, dict[str, Any]]] = (("read_artifact", {"artifact_id": "plan"}),) * 3


async def _gateway_chat(limit: int, *, goes_on: bool) -> list[bytes]:
    """A chat through a real client to a gateway, and the body of each request it sent.

    Three reads of an artifact, then an answer. At a limit of three the turn stops before the
    answer, and "Go on." asks for it in the next turn.
    """
    sent: list[bytes] = []

    async def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(request.content)
        step = (*READS, "Done.")[len(sent) - 1]
        events = [*(json.dumps(chunk) for chunk in chunks(step, len(sent))), "[DONE]"]
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(f"data: {event}\n\n" for event in events),
        )

    ws = await Workspaces(InMemoryStorage(), types=[Note], limits=_limited(limit)).open(
        "t", "w", actor=ALICE
    )
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    model = litellm_model("local", api_base="http://gateway", api_key="k", http_client=client)
    agent = Agent(
        model,
        deps_type=Session[None],
        output_type=str,
        capabilities=[ArtifactWorkspace(types=[Note])],
    )
    runner = Runner(agent, app=None)
    await ws.commit(CreateThread(thread_id="t1", title="Plan"))
    await ws.create(Note(text="Friday"), artifact_id="plan")
    await ws.commit(SetFocus(thread_id="t1", artifact_ids=("plan",)))
    first = started(await runner.send(ws, "t1", "Read the plan."))
    if limit < len(READS) + 1:
        with pytest.raises(TurnRequestsReached):
            await first.wait()
    else:
        await first.wait()
    if goes_on:
        await started(await runner.send(ws, "t1", "Go on.")).wait()
    await client.aclose()
    return sent


async def test_the_turn_after_a_limit_starts_with_every_byte_the_last_request_had() -> None:
    whole = await _gateway_chat(50, goes_on=False)
    limited = await _gateway_chat(3, goes_on=True)
    assert len(whole) == len(limited) == 4
    assert limited[:3] == whole[:3], "the limit changes nothing before it"
    unlimited, again = json.loads(whole[3]), json.loads(limited[3])
    kept = unlimited["messages"]
    assert again["messages"][: len(kept)] == kept, "all of it, the last tool results included"
    assert again["messages"][len(kept) :] == [{"role": "user", "content": "Go on."}]
    prefix = whole[3][: whole[3].index(b'],"stream_options"')]
    assert prefix.endswith(b'"tool_call_id":"call_3","content":"plan (note, v1)\\n\\nFriday"}')
    assert limited[3].startswith(prefix), "byte for byte, as the provider's prompt cache reads it"


async def test_a_message_posted_as_the_turn_stops_starts_the_next_turn(
    runners: MakeRunner,
) -> None:
    ws = await _workspace(2)
    thread = await ws.create_thread("Launch")
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool_plain
    async def ping() -> str:
        """Answer; the last time, as Alice says one more thing."""
        calls.append(1)
        if len(calls) == 2:  # the last call the limit allows the model to follow
            await runner.send(ws, thread.id, "Also, the second one.")
            await settle()  # the run's watcher takes it into the run's queue
        return "pong"

    calls: list[int] = []
    script = Script(*_pings(2), say("Both."))
    runner: Runner[Gate] = runners(make_agent(script, tools=[tools]))
    handle = started(await runner.send(ws, thread.id, "Ping."))
    with pytest.raises(TurnRequestsReached):
        await handle.wait()
    await settled(thread.id, runner)

    assert len(script.requests) == 3
    assert script.conversation() == ["Ping.", "Also, the second one."]
    posted = [
        e.event for e in await ws.read(threads={thread.id}) if isinstance(e.event, RunStarted)
    ]
    assert [(e.trigger, e.run_id == handle.run_id) for e in posted] == [
        ("message", True),
        ("message", False),
    ], "the message that came meanwhile began a turn of its own"


# ─── only the turn's own limit ends a turn this way ───────────────────────────


def _delegating(limits: str) -> FunctionToolset[Session[Gate]]:
    """A tool that asks a sub-agent for an answer, as an application's own agent may: ``limits``
    says how it is run, with the turn's usage and limits, with its own limit, or on its own."""
    tools = FunctionToolset[Session[Gate]]()
    sub = Agent(function_model(lambda messages, info: say("Done.")))

    @tools.tool
    async def delegate(ctx: RunContext[Session[Gate]]) -> str:
        """Ask the sub-agent."""
        match limits:
            case "turn's":
                run = sub.run("Help.", usage=ctx.usage, usage_limits=ctx.usage_limits)
            case "own request limit":
                run = sub.run("Help.", usage=ctx.usage, usage_limits=UsageLimits(request_limit=1))
            case "own token limit":
                limit = UsageLimits(total_tokens_limit=1)
                run = sub.run("Help.", usage=ctx.usage, usage_limits=limit)
            case _:
                run = sub.run("Help.")
        return (await run).output

    return tools


async def _delegation(limits: str, requests: int, steps: int) -> tuple[Script, Workspace, Thread]:
    ws = await _workspace(requests)
    thread = await ws.create_thread("Launch")
    script = Script(*[call("delegate", f"call_{i}") for i in range(1, steps + 1)], say("Fine."))
    runner = Runner(make_agent(script, tools=[_delegating(limits)]), app=Gate())
    try:
        await started(await runner.send(ws, thread.id, "Delegate.")).wait()
    finally:
        await runner.drain()
        await runner.aclose()
    return script, ws, thread


async def test_a_sub_agent_that_shares_the_turns_usage_counts_into_its_limit() -> None:
    with pytest.raises(TurnRequestsReached) as reached:
        await _delegation("turn's", requests=3, steps=2)
    assert reached.value.limit == 3


async def _ends(ws: Workspace, thread: Thread) -> list[RunEnded]:
    return [e.event for e in await ws.read(threads={thread.id}) if isinstance(e.event, RunEnded)]


async def test_a_sub_agent_that_shares_the_usage_counts_its_requests() -> None:
    ws = await _workspace(3)
    thread = await ws.create_thread("Launch")
    script = Script(call("delegate", "call_1"), call("delegate", "call_2"), say("Fine."))
    runner = Runner(make_agent(script, tools=[_delegating("turn's")]), app=Gate())
    handle = started(await runner.send(ws, thread.id, "Delegate."))
    with pytest.raises(TurnRequestsReached):
        await handle.wait()
    [ended] = await _ends(ws, thread)
    assert (ended.status, ended.reason) == ("stopped", "turn_requests")
    assert ended.usage is not None
    assert ended.usage.requests == 3, "its own two, and the sub-agent's first"
    sent = started(await runner.send(ws, thread.id, "Go on."))
    await sent.wait()
    last = script.requests[-1][-1]
    assert isinstance(last, ModelRequest)
    assert [type(p) for p in last.parts] == [ToolReturnPart, UserPromptPart]
    assert [p.content for p in last.parts if isinstance(p, UserPromptPart)] == ["Go on."]
    assert [p.tool_call_id for p in last.parts if isinstance(p, ToolReturnPart)] == ["call_2"], (
        "the call the limit cut short is closed, and the turn goes on from there"
    )


@pytest.mark.parametrize("limits", ["own request limit", "own token limit"])
async def test_a_limit_of_a_sub_agents_own_fails_the_run_as_before(limits: str) -> None:
    ws = await _workspace(50)
    thread = await ws.create_thread("Launch")
    script = Script(call("delegate", "call_1"), say("Fine."))
    runner = Runner(make_agent(script, tools=[_delegating(limits)]), app=Gate())
    handle = started(await runner.send(ws, thread.id, "Delegate."))
    with pytest.raises(UsageLimitExceeded) as raised:
        await handle.wait()
    await runner.drain()
    await runner.aclose()
    assert not isinstance(raised.value, TurnRequestsReached)
    [ended] = await _ends(ws, thread)
    assert (ended.status, ended.reason, ended.limit) == ("failed", None, None)
    assert await ws.history(thread.id) == [], "a failed turn keeps none of its messages"


async def test_a_sub_agent_with_a_usage_of_its_own_is_not_counted() -> None:
    script, ws, thread = await _delegation("alone", requests=2, steps=1)
    assert len(script.requests) == 2, "the turn's two requests, and the sub-agent's besides"
    [ended] = await _ends(ws, thread)
    assert (ended.status, ended.usage and ended.usage.requests) == ("completed", 2)


async def test_an_applications_own_usage_limit_error_fails_the_run_as_before() -> None:
    ws = await _workspace(50)
    thread = await ws.create_thread("Launch")
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool_plain
    def spend() -> str:
        """Run over a budget of the application's own."""
        raise UsageLimitExceeded("The request limit of 50 requests is the turn's, it says.")

    runner = Runner(make_agent(Script(call("spend")), tools=[tools]), app=Gate())
    handle = started(await runner.send(ws, thread.id, "Spend."))
    with pytest.raises(UsageLimitExceeded):
        await handle.wait()
    await runner.drain()
    await runner.aclose()
    [ended] = await _ends(ws, thread)
    assert (ended.status, ended.reason) == ("failed", None), "the words of a message tell nothing"


# ─── across a turn's pauses ───────────────────────────────────────────────────


async def _paused(requests: int, *steps: ModelResponse) -> tuple[Script, Workspace, Thread, Any]:
    """A chat whose turn made two requests and paused, asking which day, answered."""
    ws = await _workspace(requests)
    thread = await ws.create_thread("Launch")
    script = Script(call("ping", "call_1"), ask("call_2"), *steps)
    agent = make_agent(script, tools=[_ping()], ask=True, output_type=[str, DeferredToolRequests])
    runner = Runner(agent, app=Gate())
    paused = started(await runner.send(ws, thread.id, "Ping, then ask."))
    await paused.wait()
    answer = AnswerDeferred(run_id=paused.run_id, tool_call_id="call_2", answer=in_words("Monday"))
    return script, ws, thread, (runner, await runner.answer(ws, answer))


async def test_the_limit_holds_across_a_pause() -> None:
    script, ws, thread, (runner, sent) = await _paused(
        4, call("ping", "call_3"), call("ping", "call_4"), say("never reached")
    )
    with pytest.raises(TurnRequestsReached) as reached:
        await started(sent).wait()
    await runner.drain()
    await runner.aclose()
    assert len(script.requests) == 4, "two before the pause, two after: not four more"
    assert reached.value.limit == 4
    ends = await _ends(ws, thread)
    assert [(e.status, e.reason, e.limit) for e in ends] == [("stopped", "turn_requests", 4)]
    assert ends[0].usage is not None
    assert ends[0].usage.requests == 2, "a segment's usage counts from its resumption"


async def test_the_requests_before_a_pause_are_found_however_far_back_the_log_goes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("artifactr.agent.runner._LOOK_BACK", 2)
    script, ws, thread, (runner, sent) = await _paused(
        4, call("ping", "call_3"), call("ping", "call_4"), say("never reached")
    )
    with pytest.raises(TurnRequestsReached):
        await started(sent).wait()
    await runner.drain()
    await runner.aclose()
    assert len(script.requests) == 4, "read in pages of two, the two before the pause still count"
    assert [e.limit for e in await _ends(ws, thread)] == [4]


async def test_a_run_whose_start_the_log_doesnt_hold_has_no_requests_before_its_pause() -> None:
    ws = await _workspace(4)
    thread = await ws.create_thread("Launch")
    assert await _requests_used(ws, thread.id, "run_unknown") == 0


async def test_requests_that_cant_be_counted_are_none_and_never_fail_the_turn(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(*_: object) -> int:
        raise RuntimeError("the log is down")

    monkeypatch.setattr("artifactr.agent.runner._requests_used", broken)
    script, _, _, (runner, sent) = await _paused(
        2, call("ping", "call_3"), call("ping", "call_4"), say("never reached")
    )
    with pytest.raises(TurnRequestsReached):
        await started(sent).wait()
    await runner.drain()
    await runner.aclose()
    assert len(script.requests) == 4, "two before the pause, and the whole limit of two after"
    assert "before its pause couldn't be counted" in caplog.text


def test_notes_no_request_carried_are_told_in_the_last_request_or_a_new_one() -> None:
    request = ModelRequest(parts=[UserPromptPart("hi")])
    response = ModelResponse(parts=[TextPart("ok")])
    assert _told([request], []) == [request]
    [told] = _told([request], ["note"])
    assert isinstance(told, ModelRequest)
    assert [p.content for p in told.parts if isinstance(p, UserPromptPart)] == ["hi", "note"]
    after = _told([request, response], ["note"])
    assert after[:2] == [request, response]
    assert isinstance(after[2], ModelRequest)
    [only] = _told([], ["note"])
    assert isinstance(only, ModelRequest)
    assert [p.content for p in only.parts if isinstance(p, UserPromptPart)] == ["note"]


async def test_a_turn_resumed_with_nothing_left_ends_at_once_with_the_answers_kept() -> None:
    script, ws, thread, (runner, sent) = await _paused(2, say("never reached"))
    with pytest.raises(TurnRequestsReached):
        await started(sent).wait()
    await runner.drain()
    await runner.aclose()
    assert len(script.requests) == 2, "the resumed run sent no request"
    [ended] = await _ends(ws, thread)
    assert (ended.status, ended.reason, ended.limit) == ("stopped", "turn_requests", 2)
    kept = [m for chunk in await ws.history(thread.id) for m in _messages(chunk.messages)]
    last = kept[-1]
    assert isinstance(last, ModelRequest)
    assert [p.tool_call_id for p in last.parts if isinstance(p, ToolReturnPart)] == ["call_2"], (
        "the answer the person gave is in the history"
    )


# ─── whose limit ──────────────────────────────────────────────────────────────

BOB = UserActor(id="bob", name="Bob")


class Layers:
    """Settings that lower ``turn-requests`` for Bob alone, asked for each person the port is."""

    def __init__(self, *, fail: Exception | None = None, answer: Value | None = None) -> None:
        self.asked: list[tuple[str | None, tuple[str, ...]]] = []
        self.fail, self.answer = fail, answer

    async def values(
        self,
        tenant_id: str,
        workspace_id: str | None,
        person_id: str | None,
        keys: Sequence[str],
        /,
    ) -> Mapping[str, Value]:
        self.asked.append((person_id, tuple(keys)))
        if self.fail is not None:
            raise self.fail
        if self.answer is not None:
            return {TURN_REQUESTS: self.answer}
        return {TURN_REQUESTS: 2 if person_id == "bob" else 3}


async def _turn_of(actor: Actor, settings: Layers) -> RunEnded:
    ws = await Workspaces(InMemoryStorage(), limits=Limits(settings)).open("t", "w", actor=ALICE)
    thread = await ws.create_thread("Launch")
    script = Script(*_pings(5), say("Done."))
    runner = Runner(make_agent(script, tools=[_ping()]), app=Gate())
    handle = started(await runner.send(ws.as_actor(actor), thread.id, "Ping."))
    with contextlib.suppress(TurnRequestsReached):
        await handle.wait()
    await runner.drain()
    await runner.aclose()
    [ended] = await _ends(ws, thread)
    return ended


async def test_a_turn_has_the_limit_of_whom_it_acts_for() -> None:
    settings = Layers()
    assert (await _turn_of(ALICE, settings)).limit == 3
    assert (await _turn_of(BOB, settings)).limit == 2
    asked = [person for person, keys in settings.asked if keys == (TURN_REQUESTS,)]
    assert asked == ["alice", "bob"], "each turn asks for its own person, and for this setting"


async def test_a_client_acting_for_a_person_has_their_limit() -> None:
    client = ExternalAgentActor(client_id="claude", on_behalf_of=BOB)
    assert (await _turn_of(client, Layers())).limit == 2


async def test_a_client_acting_for_no_one_has_the_workspaces_limit() -> None:
    settings = Layers()
    assert (await _turn_of(ExternalAgentActor(client_id="claude"), settings)).limit == 3
    assert [person for person, keys in settings.asked if keys == (TURN_REQUESTS,)] == [None]


@pytest.mark.parametrize(
    "settings",
    [Layers(fail=RuntimeError("the store is down")), Layers(answer="many"), Layers(answer=True)],
    ids=["the port fails", "not a number", "a switch"],
)
async def test_a_limit_that_cant_be_read_is_the_default_and_never_fails_the_turn(
    settings: Layers, caplog: pytest.LogCaptureFixture
) -> None:
    ended = await _turn_of(ALICE, settings)
    assert (ended.status, ended.limit) == ("completed", None), "the turn ran, with 50 requests"
    assert ended.usage is not None
    assert ended.usage.requests == 6
    assert "couldn't be read, so it has 50" in caplog.text


# ─── what reads a turn's end ──────────────────────────────────────────────────


class Collected:
    """A turn evaluator that keeps the turns it is given."""

    def __init__(self) -> None:
        self.outcomes: list[str] = []

    def submit(self, turn: EndedTurn) -> None:
        self.outcomes.append(turn.outcome)


async def test_the_evaluators_are_told_it_was_stopped_not_completed() -> None:
    ws = await _workspace(2)
    thread = await ws.create_thread("Launch")
    judged = Collected()
    runner = Runner(
        make_agent(Script(*_pings(2), say("Unreached.")), tools=[_ping()]),
        app=Gate(),
        evaluators=[judged],
    )
    with pytest.raises(TurnRequestsReached):
        await started(await runner.send(ws, thread.id, "Ping.")).wait()
    await runner.drain()
    await runner.aclose()
    assert judged.outcomes == ["stopped"], "a turn it did not finish is not one to score"


async def test_a_turn_near_its_limit_is_not_warned_of_the_librarys_own() -> None:
    """pydantic-ai warns at 40 requests of its default 50; warnings are errors in these tests."""
    ws = await _workspace(50)
    thread = await ws.create_thread("Launch")
    script = Script(*_pings(45), say("Done."))
    runner = Runner(make_agent(script, tools=[_ping()]), app=Gate())
    await started(await runner.send(ws, thread.id, "Ping a lot.")).wait()
    await runner.drain()
    await runner.aclose()
    assert len(script.requests) == 46


def test_what_a_turn_has_where_its_setting_cant_be_read_is_what_lattice_core_declares() -> None:
    assert KNOWN_SETTINGS[TURN_REQUESTS].default == DEFAULT_REQUESTS
