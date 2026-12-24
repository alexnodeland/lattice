"""A connected app's code call through lattice's enforcer: one person's approval, not two."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic_ai import Agent, DeferredToolRequests, RunContext

from artifactr.agent import (
    ARTIFACT_TOOLS,
    ArtifactWorkspace,
    Runner,
    Session,
    thread_caller,
    thread_taint,
)
from artifactr.connect import connected_app_capabilities, connected_app_tools
from artifactr.core import Actor, AnswerDeferred
from artifactr.workspace import Access, InMemoryStorage, Workspaces
from lattice_core.agents import Enforced
from lattice_core.approvals import Answerers, FakeApprovals, NoCoverage
from lattice_core.capabilities import CallContext, Capability, OwnTools, Registry, Scope
from lattice_core.enforcement import (
    Enforcer,
    FakeAudit,
    FakeCounter,
    FixedCeilings,
    SettingsTaint,
)
from lattice_core.settings import KNOWN_SETTINGS, SettingsDefaults
from tests.agent.conftest import ALICE, Script, call, say, started
from tests.artifact_types import Note
from tests.connect.test_tools import CODE, FAKE, Switch, connected

NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)


class _Asks:
    """The enforcer's policy: it asks Alice about code, or no one."""

    def __init__(self, *, code: bool) -> None:
        self._code = code

    async def needed(self, capability: Capability, _context: CallContext, /) -> Answerers | None:
        asks = self._code and capability.tier == "run_code"
        return Answerers(subjects=frozenset({ALICE.id})) if asks else None


async def _everyone(_tenant: str, _workspace: str | None, _actor: Actor, _access: Access) -> bool:
    return True


@pytest.mark.parametrize("enforcer_asks", [True, False])
async def test_code_runs_once_on_one_approval_whichever_of_the_two_asks_it(
    enforcer_asks: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_TOKEN", "s3cret")
    ws = await Workspaces(InMemoryStorage(), authorize=_everyone).open("acme", "ws", actor=ALICE)
    thread = await ws.create_thread("Bracket")
    names, capabilities = connected_app_capabilities(FAKE)
    switch = Switch({FAKE.key, FAKE.code_key})
    store, audit = FakeApprovals(clock=lambda: NOW), FakeAudit()

    async def authorize(_context: CallContext, _action: str) -> bool:
        return True

    enforcer = Enforcer(
        Registry(OwnTools(*capabilities)),
        integrations=switch,
        authorize=authorize,
        ceilings=FixedCeilings(),
        settings=SettingsDefaults(KNOWN_SETTINGS),
        counter=FakeCounter(),
        taint=SettingsTaint(SettingsDefaults(KNOWN_SETTINGS)),
        approvals=_Asks(code=enforcer_asks),
        coverage=NoCoverage(),
        store=store,
        audit=audit,
        clock=lambda: NOW,
    )

    async def context(ctx: RunContext[Session[Any]]) -> CallContext:
        return CallContext(
            scope=Scope(tenant_id="acme", workspace_id="ws"),
            caller=thread_caller(ctx.deps),
            taint=thread_taint(),
            correlation_id=ctx.deps.run_id,
            surface="portalr",
        )

    script = Script(call("fake_execute_code", "c1", code=CODE), say("Done."))
    connection = connected(allow=("execute_code",), secrets=("FAKE_TOKEN",))
    agent = Agent[Session[Any], Any](
        script.model,
        deps_type=Session[Any],
        output_type=[str, DeferredToolRequests],
        toolsets=[connected_app_tools(connection, integrations=switch)],
        capabilities=[
            ArtifactWorkspace(types=[Note]),
            Enforced(enforcer, context, {**ARTIFACT_TOOLS, **names}),
        ],
    )
    runner = Runner(agent, app=None, approvals=store)
    paused = started(await runner.send(ws, thread.id, "Make a box"))
    assert isinstance((await paused.wait()).output, DeferredToolRequests)
    [request] = (await ws.run(paused.run_id)).pending
    assert request.args == {"code": CODE}, "the person is shown the code, whoever asks"
    assert ("findings" in request.review) is not enforcer_asks, (
        "but what the app's own review found is shown only when the app asks (ADR-0050)"
    )
    approved = AnswerDeferred(run_id=paused.run_id, tool_call_id="c1", approved=True)
    resumed = started(await runner.answer(ws, approved))
    assert (await resumed.wait()).output == "Done.", "no second approval"
    assert f"ran {len(CODE)} characters" in "\n".join(script.answers())
    assert [entry.outcome for entry in audit.entries] == ["pending", "called"]
    assert len(list(store.all())) == int(enforcer_asks)
