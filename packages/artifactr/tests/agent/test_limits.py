"""A chat's own limits change nothing of what its model is sent (ADR-0113, ADR-0109).

The same chat is had twice, through a real client to a gateway: once as it is, and once with each
of its limits set between its turns, during one and while one waits. The two must send the same
bytes, or a click in the chat's menu would make the whole of it be read again.
"""

import json
from collections.abc import Sequence
from typing import Any

import httpx2
from pydantic_ai import Agent, DeferredToolRequests

from artifactr.agent import ArtifactWorkspace, Runner, Session
from artifactr.core import (
    AnswerDeferred,
    CreateThread,
    SetFocus,
    SetThreadSetting,
    ThreadSettingChanged,
    ThreadSettings,
    UserActor,
)
from artifactr.workspace import InMemoryStorage, Limits, Workspace, Workspaces
from lattice_core.litellm import litellm_model
from lattice_core.settings import context_max
from tests.agent.conftest import ALICE, asking, in_words, started
from tests.agent.test_shown import chunks
from tests.artifact_types import Note

BOB = UserActor(id="bob", name="Bob")
SCRIPT: Sequence[str | tuple[str, dict[str, Any]]] = (
    "It holds together.",
    ("read_artifact", {"artifact_id": "plan"}),
    "Read.",
    ("ask_user", asking("Which day?")),
    "Monday it is.",
    "Nothing is missing.",
)
CHANGES = (
    SetThreadSetting(thread_id="t1", key="compact:auto", value=False),
    SetThreadSetting(thread_id="t1", key="compact:at", value=50),
    SetThreadSetting(thread_id="t1", key="context-max", model="local", value=9000),
    SetThreadSetting(thread_id="t1", key="compact:at", value=None),
)


async def _set(ws: Workspace, change: int, *, really: bool) -> None:
    """Bob, who isn't the one the turns act for, changes one of the chat's limits."""
    if really:
        await ws.as_actor(BOB).commit(CHANGES[change])


async def _had(*, changed: bool) -> tuple[list[bytes], Workspace]:
    """The whole chat, and each request its model was sent, as it was sent."""
    sent: list[bytes] = []
    limits = Limits(context_max=context_max(("local",), high=100_000), own_model="local")
    ws = await Workspaces(InMemoryStorage(), types=[Note], limits=limits).open(
        "t", "w", actor=ALICE
    )

    async def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(request.content)
        if len(sent) == 2:  # in the middle of a turn, before its next request
            await _set(ws, 1, really=changed)
        events = [
            *(json.dumps(chunk) for chunk in chunks(SCRIPT[len(sent) - 1], len(sent))),
            "[DONE]",
        ]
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
        capabilities=[ArtifactWorkspace(types=[Note], ask=True)],
    )
    runner = Runner(agent, app=None)
    await ws.commit(CreateThread(thread_id="t1", title="Plan"))
    await ws.create(Note(text="Friday"), artifact_id="plan")
    await ws.commit(SetFocus(thread_id="t1", artifact_ids=("plan",)))
    await started(await runner.send(ws, "t1", "Does it hold together?")).wait()
    await _set(ws, 0, really=changed)
    await started(await runner.send(ws, "t1", "Read it again.")).wait()
    paused = started(await runner.send(ws, "t1", "Keep the day somewhere."))
    await paused.wait()
    await _set(ws, 2, really=changed)
    call_id = "call_4"
    chosen = AnswerDeferred(run_id=paused.run_id, tool_call_id=call_id, answer=in_words("Monday"))
    await started(await runner.answer(ws, chosen)).wait()
    await _set(ws, 3, really=changed)
    await started(await runner.send(ws, "t1", "Is anything missing?")).wait()
    await client.aclose()
    return sent, ws


async def test_a_chats_settings_change_no_byte_of_what_its_model_is_sent() -> None:
    plain, _ = await _had(changed=False)
    with_settings, ws = await _had(changed=True)
    assert len(plain) == len(SCRIPT)
    assert with_settings == plain

    events = [e.event for e in await ws.read(threads=["t1"])]
    assert len([e for e in events if isinstance(e, ThreadSettingChanged)]) == len(CHANGES)
    own = (await ws.thread("t1")).settings
    assert own == ThreadSettings(compact_auto=False, context_max={"local": 9000})
