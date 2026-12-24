"""A firing's agent calls its tools through lattice's enforcer where they run (lattice ADR-0050).

``emit_event`` through ``Enforced`` is still reflexr's own ``ctx.deps.emit``, inside the fenced
attempt: it is published once however many attempts the run takes, caused by the run.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic_ai import Agent, FunctionToolset

from lattice_core.agents import Enforced
from lattice_core.approvals import FakeApprovals, NoCoverage
from lattice_core.capabilities import CallContext, Capability, Registry, RunCaller, Scope
from lattice_core.enforcement import (
    Enforcer,
    FakeAudit,
    FakeCounter,
    FixedCeilings,
    SettingsTaint,
)
from lattice_core.integrations import Defaults
from lattice_core.settings import KNOWN_SETTINGS, SettingsDefaults
from lattice_core.taint import Cause, Clean, Tainted
from reflexr import ExternalAgentActor, RetryPolicy, SourceActor, UserActor
from reflexr.agent import (
    EVENT_TOOLS,
    AgentAction,
    EventContext,
    reaction_caller,
    reaction_taint,
)
from reflexr.agent.tools import event_tools
from reflexr.commands import provider
from reflexr.core import SystemActor
from reflexr.workspace import (
    InMemoryStorage,
    Reaction,
    Reactor,
    Workspace,
    Workspaces,
)
from tests.agent.conftest import Script, call, say
from tests.agent.test_agent_actions import Escalated, triage_rule
from tests.event_types import ServiceError

NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)


class _Never:
    async def needed(self, _capability: Capability, _context: CallContext, /) -> None:
        return None


class World:
    """An enforcer of fakes over reflexr's provider."""

    def __init__(self, workspaces: Workspaces, *, allowed: bool = True) -> None:
        self.audit = FakeAudit()
        self.store = FakeApprovals(holds=lambda subject, _action: True, clock=lambda: NOW)

        async def authorize(_context: CallContext, _action: str) -> bool:
            return allowed

        self.enforcer = Enforcer(
            Registry(provider(workspaces)),
            integrations=Defaults({}),
            authorize=authorize,
            ceilings=FixedCeilings(),
            settings=SettingsDefaults(KNOWN_SETTINGS),
            counter=FakeCounter(),
            taint=SettingsTaint(SettingsDefaults(KNOWN_SETTINGS)),
            approvals=_Never(),
            coverage=NoCoverage(),
            store=self.store,
            audit=self.audit,
            clock=lambda: NOW,
        )

    async def context(self, ctx: Any) -> CallContext:
        reaction: Reaction[Any] = ctx.deps
        return CallContext(
            scope=Scope(
                tenant_id=reaction.workspace.tenant_id,
                workspace_id=reaction.workspace.workspace_id,
            ),
            caller=reaction_caller(reaction),
            taint=reaction_taint(reaction),
            correlation_id=reaction.run.correlation_id,
            surface="reflexr",
        )

    def agent(self, script: Script, *tools: FunctionToolset[Reaction[None]]) -> Any:
        return Agent(
            script.model,
            deps_type=Reaction[None],
            output_type=str,
            toolsets=list(tools),
            capabilities=[
                EventContext(emit=[Escalated]),
                Enforced(
                    self.enforcer, self.context, {**EVENT_TOOLS, "wait": "reflexr.read_events"}
                ),
            ],
            name="triage",
        )


RETRIED = triage_rule.model_copy(
    update={"retry": RetryPolicy(max_attempts=2, backoff=timedelta(milliseconds=1))}
)
ESCALATE = call(
    "emit_event", "call_2", type="app:incident.escalated", fields={"service": "auth", "severity": 8}
)


async def settled(reactor: Reactor[Any], workspace: Workspace) -> None:
    """Settle the reactor until its runs have ended: a retry waits out its backoff."""
    for _ in range(200):
        await reactor.settle()
        if all(r.status in {"succeeded", "failed"} for r in await workspace.runs()):
            return
        await asyncio.sleep(0.005)
    raise AssertionError("the runs did not end")


async def escalations(workspace: Workspace) -> list[Any]:
    return [e for e in await workspace.read() if isinstance(e.event, Escalated)]


async def test_an_emitted_event_is_published_once_with_its_cause_however_many_attempts() -> None:
    workspaces = Workspaces(InMemoryStorage(), rules=[RETRIED])
    world = World(workspaces)

    def down(_messages: Any) -> Any:  # after the first attempt published, before it finished
        raise RuntimeError("the model is down")

    script = Script(ESCALATE, down, ESCALATE, say("Escalated."))
    action = AgentAction(world.agent(script))
    workspace = await workspaces.open("acme", "prod", actor=SourceActor(name="monitor"))
    await workspace.publish(ServiceError(service="auth", severity=8, message="token check"))
    await settled(Reactor(workspaces, actions={"triage": action}), workspace)
    [done] = await workspace.runs(rule="app:triage")
    assert (done.status, done.attempts) == ("succeeded", 2)
    [escalation] = await escalations(workspace)
    assert escalation.event == Escalated(service="auth", severity=8)
    assert escalation.causation is not None
    assert escalation.causation == done.causation
    assert [(e.capability, e.outcome) for e in world.audit.entries] == [
        ("reflexr.publish_event", "called"),
        ("reflexr.publish_event", "called"),
    ]
    assert {e.caller for e in world.audit.entries} == {f"run:{done.id}"}


async def test_a_stale_attempts_emit_through_the_enforcer_adds_nothing_the_retry_does_not() -> None:
    workspaces = Workspaces(InMemoryStorage(), rules=[RETRIED])
    world = World(workspaces)
    held = asyncio.Event()
    release = asyncio.Event()
    tools = FunctionToolset[Reaction[None]]()

    @tools.tool_plain
    async def wait() -> str:
        """Wait."""
        held.set()
        await release.wait()
        return "waited"

    script = Script(call("wait"), ESCALATE, say("Escalated."), ESCALATE, say("Escalated."))
    action = AgentAction(world.agent(script, tools))
    workspace = await workspaces.open("acme", "prod", actor=SourceActor(name="monitor"))
    await workspace.publish(ServiceError(service="auth", severity=8, message="token check"))
    reactor = Reactor(workspaces, actions={"triage": action})
    await reactor.evaluate()
    attempt = asyncio.create_task(reactor.execute())
    await asyncio.wait_for(held.wait(), 5)
    [first] = await workspace.runs(rule="app:triage")
    await workspace.cancel_run(first.id)
    await workspace.retry_run(first.id)  # another attempt begins: the first is stale
    release.set()
    assert await asyncio.wait_for(attempt, 5) == 0, "the stale attempt's outcome is dropped"
    [current] = await workspace.runs(rule="app:triage")
    assert (current.status, current.attempts) == ("pending", 0), "its outcome changed nothing"
    assert len(await escalations(workspace)) == 1, "it published as the run, before it was stale"
    await settled(reactor, workspace)  # the retried run's attempt emits the same event again
    [done] = await workspace.runs(rule="app:triage")
    assert done.status == "succeeded"
    [escalation] = await escalations(workspace)
    assert escalation.causation == done.causation, "published once, with the run as its cause"


# ─── The names ────────────────────────────────────────────────────────────────


async def test_every_tool_of_the_event_toolset_has_a_name_and_each_name_a_tool() -> None:
    tools = event_tools([Escalated], read_limit=50, max_event_chars=2000, max_retries=3)
    assert set(tools.tools) == set(EVENT_TOOLS)
    registry = Registry(provider(Workspaces(InMemoryStorage())))
    here = Scope(tenant_id="acme", workspace_id="prod")
    found = {name: registry.find(here, name) for name in EVENT_TOOLS.values()}
    assert [name for name, capability in found.items() if capability is None] == []
    assert {name: f.capability.tier for name, f in found.items() if f} == {
        "reflexr.read_events": "read",
        "reflexr.publish_event": "write",
    }


# ─── What a firing's calls start with ─────────────────────────────────────────


async def _reaction(actor: Any) -> Reaction[None]:
    workspaces = Workspaces(InMemoryStorage(), rules=[triage_rule])
    workspace = await workspaces.open("acme", "prod", actor=actor)
    await workspace.publish(ServiceError(service="auth", severity=8, message="token check"))
    seen: list[Reaction[None]] = []

    async def act(reaction: Reaction[None]) -> None:
        seen.append(reaction)

    await Reactor(workspaces, actions={"triage": act}).settle()
    [reaction] = seen
    return reaction


async def test_a_firing_calls_as_its_run_under_its_rule_for_no_person() -> None:
    reaction = await _reaction(SourceActor(name="monitor"))
    assert reaction_caller(reaction) == RunCaller(
        id=reaction.run.id, agent="triage", rule="app:triage"
    )


@pytest.mark.parametrize(
    "actor",
    [SourceActor(name="monitor"), ExternalAgentActor(client_id="mcp_1")],
    ids=["a source", "an external agent"],
)
async def test_events_from_a_source_or_an_outside_agent_taint_the_firing(actor: Any) -> None:
    reaction = await _reaction(actor)
    [envelope] = reaction.events
    assert reaction_taint(reaction) == Tainted(causes=(Cause(event=envelope.id, at=envelope.ts),))


@pytest.mark.parametrize(
    "actor",
    [UserActor(id="alice"), SystemActor()],
    ids=["a person", "the application"],
)
async def test_events_from_a_person_or_the_application_leave_a_firing_clean(actor: Any) -> None:
    assert reaction_taint(await _reaction(actor)) == Clean()


async def test_a_recorded_taint_starts_a_firing_tainted_and_is_not_doubled() -> None:
    reaction = await _reaction(UserActor(id="alice"))
    recorded = (Cause(capability="web.fetch", at=NOW),)
    assert reaction_taint(reaction, recorded) == Tainted(causes=recorded)
    tainted = await _reaction(SourceActor(name="monitor"))
    [envelope] = tainted.events
    own = Cause(event=envelope.id, at=envelope.ts)
    assert reaction_taint(tainted, (own,)) == Tainted(causes=(own,))
