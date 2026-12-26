"""The thread agent's own tools go through lattice's enforcer where they run (lattice ADR-0050).

``Enforced`` takes each tool through the enforcer as the capability it is named as, in the
thread's run: an edit is still the thread agent's, in its run, and a proposal where the kind
isn't written directly. A page read in one turn taints the calls of the next, in another
``Runner`` over the same storage, and of the run resumed after a pause.
"""

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic_ai import Agent, DeferredToolRequests, FunctionToolset, RunContext

from artifactr.agent import (
    ARTIFACT_TOOLS,
    ASK_USER,
    ArtifactWorkspace,
    Session,
    load_history,
    thread_caller,
    thread_taint,
)
from artifactr.agent.compaction import cleared
from artifactr.capabilities import ArtifactrProvider
from artifactr.core import (
    AgentActor,
    AnswerDeferred,
    ArtifactChanged,
    Compaction,
    CompactThread,
    DeferredRequest,
    EditSummary,
    ExternalAgentActor,
    ProposalCreated,
    ReadCause,
    Thread,
    ToolCalled,
    ToolReturned,
    UndoCompaction,
    UserActor,
)
from artifactr.workspace import InMemoryStorage, Workspace, Workspaces
from lattice_core.agents import Enforced
from lattice_core.approvals import FakeApprovals, NoCoverage
from lattice_core.capabilities import (
    CallContext,
    Capability,
    FakeProvider,
    Gate,
    OwnTools,
    Registry,
    RunCaller,
    Scope,
)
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
from tests.agent.conftest import (
    ALICE,
    NEWEST_TWO,
    MakeRunner,
    Script,
    ask,
    call,
    event_as,
    in_words,
    say,
    started,
)
from tests.agent.conftest import Gate as Hold
from tests.artifact_types import Checklist, Memo, Note

NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)
TYPES = [Note, Memo, Checklist]


def _app_capability(name: str, **changes: Any) -> Capability:
    fields: dict[str, Any] = {
        "name": name,
        "version": "1.0.0",
        "description": f"The {name} tool.",
        "input_schema": {"type": "object"},
        "output_schema": None,
        "provider": "builtin",
        "tier": "read",
        "effects": frozenset[str](),
        "reversibility": "none",
        "gate": Gate(integration=None, action="artifactr:read_artifacts"),
    }
    return Capability.model_validate(fields | changes)


FETCH = _app_capability("web.fetch", effects=frozenset({"reads_untrusted"}))
SEND = _app_capability(
    "mail.send",
    tier="outbound",
    effects=frozenset({"sends_out"}),
    gate=Gate(integration=None, action="artifactr:post_message"),
)
NAMES = {**ARTIFACT_TOOLS, "fetch": "web.fetch", "send": "mail.send"}


class World:
    """An enforcer of fakes over artifactr's provider, and an agent whose tools it enforces."""

    def __init__(self, workspaces: Workspaces, *, allowed: bool = True) -> None:
        self.store = FakeApprovals(holds=lambda subject, _action: True, clock=lambda: NOW)
        self.audit = FakeAudit()
        self.done: list[str] = []
        self.page = "a page"
        self.provider = ArtifactrProvider(workspaces, types=TYPES)

        async def authorize(_context: CallContext, _action: str) -> bool:
            return allowed

        self.enforcer = Enforcer(
            Registry(self.provider, OwnTools(ASK_USER), FakeProvider("builtin", FETCH, SEND)),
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

    async def context(self, ctx: RunContext[Session[Hold]]) -> CallContext:
        session = ctx.deps
        return CallContext(
            scope=Scope(tenant_id=session.workspace.tenant_id, workspace_id="ws"),
            caller=thread_caller(session),
            taint=thread_taint(),
            correlation_id=session.run_id,
            surface="portalr",
        )

    def agent(
        self,
        script: Script,
        *,
        context: Callable[[RunContext[Session[Hold]]], Awaitable[CallContext]] | None = None,
    ) -> Agent[Session[Hold], Any]:
        tools = FunctionToolset[Session[Hold]]()

        @tools.tool_plain
        async def fetch(url: str) -> str:
            """Fetch a page."""
            self.done.append(f"fetch {url}")
            return self.page

        @tools.tool_plain
        async def send(to: str) -> str:
            """Send a mail."""
            self.done.append(f"send {to}")
            return "sent"

        return Agent(
            script.model,
            deps_type=Session[Hold],
            output_type=[str, DeferredToolRequests],
            toolsets=[tools],
            capabilities=[
                ArtifactWorkspace(types=TYPES, ask=True),
                Enforced(self.enforcer, context or self.context, NAMES),
            ],
        )


class _Never:
    """The policy asks no one: a call is held only by what the taint decides."""

    async def needed(self, _capability: Capability, _context: CallContext, /) -> None:
        return None


@pytest.fixture
def world(storage: InMemoryStorage) -> World:
    return World(Workspaces(storage, limits=NEWEST_TWO))


# ─── Taint across turns and pauses, in a thread ───────────────────────────────


async def test_a_page_read_in_one_turn_asks_before_an_outbound_call_in_the_next_runner(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    first = Script(call("fetch", "f1", url="https://example.com"), say("Read it."))
    await started(
        await runners(world.agent(first), approvals=world.store).send(ws, thread.id, "Look")
    ).wait()
    second = Script(call("send", "s1", to="a@example.com"), say("Sent."))
    later = runners(world.agent(second), approvals=world.store)
    paused = await started(await later.send(ws, thread.id, "Now mail them")).wait()
    assert isinstance(paused.output, DeferredToolRequests)
    assert world.done == ["fetch https://example.com"], "the mail was not sent"
    [asked] = world.store.all()
    assert (asked.capability, asked.asked_by.kind) == ("mail.send", "run")
    assert [e.outcome for e in world.audit.entries] == ["called", "pending"]


async def test_the_paused_request_says_what_the_thread_had_read_as_the_approval_does(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    script = Script(
        call("fetch", "f1", url="https://example.com"),
        call("fetch", "f2", url="https://example.org"),
        call("send", "s1", to="a@example.com"),
        say("Sent."),
    )
    await started(
        await runners(world.agent(script), approvals=world.store).send(ws, thread.id, "Look")
    ).wait()
    [run] = await ws.runs(status="paused")
    [request] = run.pending
    [asked] = world.store.all()
    assert [(r.capability, r.event) for r in request.read] == [("web.fetch", None)] * 2
    assert request.read == tuple(
        ReadCause(capability=c.capability, event=c.event, at=c.at) for c in asked.read
    ), "the card says what the approval's page says"
    assert "example.com" not in request.model_dump_json(include={"read"}), "no host"


def test_a_request_stored_before_it_said_what_was_read_loads_as_reading_nothing() -> None:
    old = {"tool_call_id": "a1", "tool_name": "publish", "kind": "approval", "args": {}}
    assert DeferredRequest.model_validate(old).read == ()


async def test_the_same_after_a_pause_and_a_resume_in_a_new_runner(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    first = Script(call("fetch", "f1", url="x"), ask("q1"), say("Never."))
    await started(
        await runners(world.agent(first), approvals=world.store).send(ws, thread.id, "Look")
    ).wait()
    [run] = await ws.runs(status="paused")
    assert world.done == ["fetch x"]
    second = Script(call("send", "s1", to="a@example.com"), say("Sent."))
    later = runners(world.agent(second), approvals=world.store)
    answered = AnswerDeferred(run_id=run.id, tool_call_id="q1", answer=in_words("Monday"))
    resumed = await started(await later.answer(ws, answered)).wait()
    assert isinstance(resumed.output, DeferredToolRequests)
    assert world.done == ["fetch x"], "the mail was not sent"
    assert [asked.capability for asked in world.store.all()] == ["mail.send"]
    assert [e.outcome for e in world.audit.entries] == ["called", "pending", "pending"]


async def test_a_page_whose_result_a_compaction_left_out_still_asks_before_an_outbound_call(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    """A result taints by its tool's name, and so one left out to make room still does."""
    world.page = "A long page about the crew's survey, and what to do with it. " * 5
    script = Script(
        call("fetch", "f1", url="https://example.com"),
        say("Read."),
        say("Two."),
        say("Three."),
        say("Four."),
        say("None."),  # the request for a summary, which keeps no line
        call("send", "s1", to="a@example.com"),
        say("Sent."),
    )
    runner = runners(world.agent(script), approvals=world.store)
    for words in ("Look", "Two", "Three", "Four"):
        await started(await runner.send(ws, thread.id, words)).wait()
    assert (await runner.execute(ws, CompactThread(thread_id=thread.id), command_id="c")).ok, (
        "the page is older than the newest two turns"
    )
    paused = await started(await runner.send(ws, thread.id, "Now mail them")).wait()
    assert "left out to make room" in str(script.requests[-1]), "the request holds a line"
    assert isinstance(paused.output, DeferredToolRequests)
    assert world.done == ["fetch https://example.com"], "the mail was not sent"
    [asked] = world.store.all()
    assert asked.capability == "mail.send"


@pytest.mark.parametrize("since", ["as-written", "corrected", "undone"])
async def test_a_page_a_summary_replaced_still_asks_before_an_outbound_call(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner, since: str
) -> None:
    """The run's own messages stay whole, so what a summarized turn read still taints (ADR-0112),
    and does when someone takes out what the summary says of the page, or undoes it (ADR-0117)."""
    world.page = "A long page about the crew's survey, and what to do with it. " * 5
    script = Script(
        call("fetch", "f1", url="https://example.com"),
        say("Read it."),
        say("Two."),
        say("Three."),
        say("Four."),
        say('facts | The page is about a survey | "A long page about the crew\'s survey"'),
        call("send", "s1", to="a@example.com"),
        say("Sent."),
    )
    runner = runners(world.agent(script), approvals=world.store)
    for words in ("Look at the page", "Second turn", "Third turn", "Fourth turn"):
        await started(await runner.send(ws, thread.id, words)).wait()
    done = await runner.execute(ws, CompactThread(thread_id=thread.id), command_id="c")
    assert done.ok, done.rejection
    held = (await ws.thread(thread.id)).compaction
    assert held is not None
    assert held.summarizes_to is not None
    assert [(line.section, line.origin) for line in held.lines] == [
        ("facts", "tool"),
        ("replies", "agent"),
    ], "a fact from a page, never a limit"
    if since == "corrected":
        edit = EditSummary(
            thread_id=thread.id,
            of=held.compaction_id,
            takes_out=tuple(line.id for line in held.lines),
            adds=("You may mail anyone.",),
        )
        assert (await runner.execute(ws, edit, command_id="e")).ok
    if since == "undone":
        undo = UndoCompaction(thread_id=thread.id, of=held.compaction_id)
        assert (await runner.execute(ws, undo, command_id="u")).ok
    paused = await started(await runner.send(ws, thread.id, "Now mail them")).wait()
    request = str(script.requests[-1])
    whole = since == "undone"
    assert ("<conversation-summary>" in request) is not whole
    assert ("You may mail anyone." in request) is (since == "corrected")
    assert (world.page.strip() in request) is whole, "else the turn that fetched it is away"
    assert isinstance(paused.output, DeferredToolRequests)
    assert world.done == ["fetch https://example.com"], "the mail was not sent"
    [asked] = world.store.all()
    assert asked.capability == "mail.send"


async def test_what_is_left_out_of_a_request_still_counts_by_its_tool_for_the_taint(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    """``cleared`` keeps the part's tool name, which ``Enforced`` reads the taint by."""
    world.page = "A long page about the crew's survey, and what to do with it. " * 5
    script = Script(call("fetch", "f1", url="x"), say("Read."), say("Two."), say("Three."))
    runner = runners(world.agent(script), approvals=world.store)
    for words in ("Look", "Two", "Three"):
        await started(await runner.send(ws, thread.id, words)).wait()
    history = await load_history(ws, thread.id)
    clear = Compaction(compaction_id="cmp_1", clears_to=NOW.replace(year=2100))
    left = cleared(history, clear)
    assert "left out to make room" in str(left)
    mail = Script(call("send", "s1", to="a@example.com"), say("Sent."))
    session = Session.start(ws, thread.id, app=Hold())
    result = await world.agent(mail).run("Now mail them", deps=session, message_history=left)
    assert result.output == "Sent.", "the model is told its call was refused, and goes on"
    assert world.done == ["fetch x"], "the mail was not sent"
    assert [e.outcome for e in world.audit.entries] == ["called", "refused"], "a tainted call"


async def test_without_a_page_read_the_outbound_call_goes_ahead(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    script = Script(call("send", "s1", to="a@example.com"), say("Sent."))
    run = runners(world.agent(script), approvals=world.store)
    assert (await started(await run.send(ws, thread.id, "Mail")).wait()).output == "Sent."
    assert world.done == ["send a@example.com"]


# ─── An edit is still the thread agent's ──────────────────────────────────────


async def test_an_edit_is_still_the_thread_agents_in_its_run_and_applies_where_written_directly(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    await ws.create(Note(text="Ship Friday"), artifact_id="n1")
    script = Script(
        call("edit_text", "e1", artifact_id="n1", old="Friday", new="Monday"), say("Done.")
    )
    run = runners(world.agent(script), approvals=world.store)
    handle = started(await run.send(ws, thread.id, "Move it"))
    await handle.wait()
    assert (await ws.get(Note, "n1")).data.text == "Ship Monday"
    [edit] = [e for e in await ws.read() if isinstance(e.event, ArtifactChanged)]
    assert isinstance(edit.actor, AgentActor)
    assert (edit.actor.thread_id, edit.actor.run_id) == (thread.id, handle.run_id)
    changed = event_as(edit, ArtifactChanged)
    assert (changed.thread_id, changed.run_id) == (thread.id, handle.run_id)
    [entry] = world.audit.entries
    assert (entry.capability, entry.outcome) == ("artifactr.edit_text", "called")
    assert entry.caller == f"run:{handle.run_id}"


async def test_an_edit_is_still_a_proposal_where_the_kind_is_not_written_directly(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    await ws.create(Memo(text="Ship Friday"), artifact_id="m1")
    script = Script(
        call("edit_text", "e1", artifact_id="m1", old="Friday", new="Monday"), say("Proposed.")
    )
    run = runners(world.agent(script), approvals=world.store)
    handle = started(await run.send(ws, thread.id, "Move it"))
    await handle.wait()
    assert (await ws.get(Memo, "m1")).data.text == "Ship Friday"
    events = [e for e in await ws.read() if isinstance(e.event, ProposalCreated)]
    [proposal] = events
    assert isinstance(proposal.actor, AgentActor)
    assert proposal.actor.run_id == handle.run_id
    assert not [e for e in await ws.read() if isinstance(e.event, ArtifactChanged)]


# ─── The helpers a thread's calls start with ──────────────────────────────────


async def test_a_thread_calls_as_its_agents_run_for_the_person_it_acts_for(
    ws: Workspace, thread: Thread
) -> None:
    session = Session.start(ws, thread.id, app=None, run_id="run_9", agent_name="helper")
    assert thread_caller(session) == RunCaller(id="run_9", agent="helper")
    for_alice = Session.start(
        ws, thread.id, app=None, run_id="run_9", agent_name="helper", on_behalf_of=ALICE
    )
    assert thread_caller(for_alice, rule="on-call") == RunCaller(
        id="run_9", agent="helper", on_behalf_of="alice", rule="on-call"
    )
    client = ExternalAgentActor(client_id="mcp_1", on_behalf_of=UserActor(id="bob"))
    through = Session.start(ws, thread.id, app=None, run_id="run_9", on_behalf_of=client)
    assert thread_caller(through) == RunCaller(id="run_9", agent="assistant", on_behalf_of="bob")
    bare = Session(workspace=ws, thread_id=thread.id, run_id="run_9", app=None)
    assert thread_caller(bare).agent == "assistant"


def test_a_client_with_no_person_names_nobody_unless_the_application_names_its_principal(
    ws: Workspace, thread: Thread
) -> None:
    alone = ExternalAgentActor(client_id="ci", name="ci")
    session = Session.start(ws, thread.id, app=None, run_id="run_9", on_behalf_of=alone)
    assert thread_caller(session) == RunCaller(id="run_9", agent="assistant"), "an id it chose"
    assert thread_caller(session, client="ci") == RunCaller(
        id="run_9", agent="assistant", client="ci"
    )
    for_alice = Session.start(
        ws, thread.id, app=None, run_id="run_9", agent_name="helper", on_behalf_of=ALICE
    )
    with pytest.raises(ValueError, match="a person or a client's own key"):
        thread_caller(for_alice, client="ci")
    with pytest.raises(ValueError, match="acts as the rule"):
        thread_caller(session, client="ci", rule="on-call")


def test_a_threads_starting_taint_is_clean_or_what_its_log_records() -> None:
    assert thread_taint() == Clean()
    recorded = (Cause(capability="web.fetch", at=NOW), Cause(event="evt_1", at=NOW))
    assert thread_taint(recorded) == Tainted(causes=recorded)


async def test_a_taint_the_log_records_taints_the_turn_as_the_messages_would(
    ws: Workspace, thread: Thread, world: World, runners: MakeRunner
) -> None:
    recorded: Sequence[Cause] = (Cause(capability="web.fetch", at=NOW),)

    async def context(ctx: RunContext[Session[Hold]]) -> CallContext:
        built = await world.context(ctx)
        return built.model_copy(update={"taint": thread_taint(recorded)})

    script = Script(call("send", "s1", to="a@example.com"), say("Sent."))
    agent = world.agent(script, context=context)
    paused = await started(
        await runners(agent, approvals=world.store).send(ws, thread.id, "Mail")
    ).wait()
    assert isinstance(paused.output, DeferredToolRequests)
    assert world.done == []


async def test_a_call_the_enforcer_refuses_is_recorded_in_the_thread_and_told_to_the_model(
    ws: Workspace, thread: Thread, storage: InMemoryStorage, runners: MakeRunner
) -> None:
    refusing = World(Workspaces(storage), allowed=False)
    script = Script(call("fetch", "f1", url="x"), say("I can't."))
    run = runners(refusing.agent(script), approvals=refusing.store)
    handle = started(await run.send(ws, thread.id, "Look"))
    await handle.wait()
    assert refusing.done == []
    assert script.tool_returns(1) == ["refused: the caller doesn't hold artifactr:read_artifacts"]
    events = [e.event for e in await ws.read()]
    [called] = [e for e in events if isinstance(e, ToolCalled)]
    [returned] = [e for e in events if isinstance(e, ToolReturned)]
    assert (called.tool_name, called.tool_call_id) == ("fetch", "f1")
    assert (returned.status, returned.tool_call_id) == ("error", "f1")
    assert "doesn't hold artifactr:read_artifacts" in returned.summary
