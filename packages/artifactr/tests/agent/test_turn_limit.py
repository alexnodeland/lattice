"""A turn's limit of requests to the model, which stops it with its work kept (ADR-0118)."""

import json
from collections.abc import Sequence
from typing import Any

import httpx2
import pytest
from pydantic_ai import (
    Agent,
    FunctionToolset,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ToolReturnPart,
)

from artifactr.agent import ArtifactWorkspace, Runner, Session, TurnRequestsReached
from artifactr.core import CreateThread, RunEnded, RunStarted, SetFocus
from artifactr.workspace import InMemoryStorage, Limits, Workspace, Workspaces
from lattice_core.litellm import litellm_model
from lattice_core.settings import TURN_REQUESTS, SettingsDefaults
from tests.agent.conftest import (
    ALICE,
    Gate,
    MakeRunner,
    Script,
    call,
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
