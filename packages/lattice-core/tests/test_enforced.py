"""``Enforced``: every tool an agent runs goes through the enforcer where it runs, each named as
the capability it is (lattice ADR-0050), with the run's taint read from its messages."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import pytest
from pydantic import BaseModel
from pydantic_ai import (
    Agent,
    ApprovalRequired,
    BinaryContent,
    CallDeferred,
    DeferredToolRequests,
    DeferredToolResults,
    FunctionToolset,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ModelRetry,
    NativeToolCallPart,
    NativeToolReturnPart,
    PydanticAIDeprecationWarning,
    RetryFeedbackPart,
    RetryPromptPart,
    RunContext,
    SkipToolExecution,
    TextPart,
    Tool,
    ToolApproved,
    ToolCallPart,
    ToolDenied,
    ToolFailed,
    ToolReturn,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.capabilities import AbstractCapability, NativeTool, ToolSearch, Toolset
from pydantic_ai.messages import RetryInfo
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.native_tools import AbstractNativeTool, WebSearchTool

from lattice_core.agents import APPROVAL, READ, REVIEW, Enforced
from lattice_core.approvals import Answer, Answerers, FakeApprovals, NoCoverage, Subject
from lattice_core.approvals import arguments_digest as digest
from lattice_core.capabilities import (
    CallContext,
    Capability,
    FakeProvider,
    Gate,
    Registry,
    RunCaller,
    Scope,
)
from lattice_core.enforcement import (
    Enforcer,
    FakeAudit,
    FakeCounter,
    FixedCeilings,
    RefusedApprovals,
    SettingsTaint,
    TaintVerdict,
)
from lattice_core.integrations import Defaults, Integration
from lattice_core.settings import KNOWN_SETTINGS, SettingsDefaults
from lattice_core.taint import Cause, Clean, Taint, Tainted

HERE = Scope(tenant_id="acme", workspace_id="docs")
NOW = datetime(2026, 10, 31, 12, tzinfo=UTC)
EARLIER = NOW - timedelta(hours=1)
SAM = Answerers(subjects=frozenset({"sam"}))
WIKI = Integration(key="wiki", default=False, description="The wiki.")


def capability(name: str, **changes: Any) -> Capability:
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
        "gate": Gate(integration=None, action="test:call"),
    }
    return Capability.model_validate(fields | changes)


FETCH = capability("web.fetch", effects=frozenset({"reads_untrusted"}))
SEND = capability("mail.send", tier="outbound", effects=frozenset({"sends_out"}))
NOTE = capability("notes.add", tier="write")
NAMES = {"fetch": "web.fetch", "send": "mail.send", "note": "notes.add"}


class Policy:
    """Asks Sam to approve what the enforcer's policy names, and nothing else."""

    def __init__(self, *needing: str) -> None:
        self.needing = needing

    async def needed(self, capability: Capability, _context: CallContext, /) -> Answerers | None:
        return SAM if capability.name in self.needing else None


class Tools:
    """What the agent's tools did, and what each raises or returns instead of its usual."""

    def __init__(self) -> None:
        self.done: list[tuple[str, dict[str, Any]]] = []
        self.instead: dict[str, Any] = {}

    def _do(self, name: str, arguments: dict[str, Any], usual: str) -> Any:
        self.done.append((name, arguments))
        if isinstance(instead := self.instead.get(name, usual), Exception):
            raise instead
        return instead

    async def fetch(self, url: str) -> Any:
        """Fetch a page."""
        return self._do("fetch", {"url": url}, "a page")

    async def send(self, to: str) -> Any:
        """Send a mail."""
        return self._do("send", {"to": to}, "sent")

    async def note(self, text: str) -> Any:
        """Add a note."""
        return self._do("note", {"text": text}, "noted")


class Seen:
    """A taint policy that records the taint each call arrives with, and decides as the settings."""

    def __init__(self) -> None:
        self.taints: list[Taint] = []
        self._settings = SettingsTaint(SettingsDefaults(KNOWN_SETTINGS))

    async def decide(self, capability: Capability, taint: Taint, scope: Scope, /) -> TaintVerdict:
        self.taints.append(taint)
        return await self._settings.decide(capability, taint, scope)


class Verdict(BaseModel):
    ok: bool


class World:
    """An enforcer of fakes, an agent whose tools are named as its capabilities, and a model."""

    def __init__(
        self,
        *,
        needing: tuple[str, ...] = (),
        allowed: bool = True,
        ceilings: FixedCeilings | None = None,
        pauses: bool = True,
        start: Taint | None = None,
        store: Any = None,
        names: dict[str, str] | None = None,
        extra: tuple[Capability, ...] = (),
        review: Any = None,
    ) -> None:
        self.review = review
        self.tools = Tools()
        self.audit = FakeAudit()
        self.store = store or FakeApprovals(clock=lambda: NOW)
        self.provider = FakeProvider("builtin", FETCH, SEND, NOTE, *extra)
        self.start: Taint = start or Clean()
        self.pauses = pauses
        self.names = names or NAMES
        self.seen: list[list[ModelMessage]] = []
        self.policy = Seen()

        async def authorize(_context: CallContext, _action: str) -> bool:
            return allowed

        self.enforcer = Enforcer(
            Registry(self.provider),
            integrations=Defaults({WIKI.key: WIKI}),
            authorize=authorize,
            ceilings=ceilings or FixedCeilings(),
            settings=SettingsDefaults({}),
            counter=FakeCounter(),
            taint=self.policy,
            approvals=Policy(*needing),
            coverage=NoCoverage(),
            store=self.store,
            audit=self.audit,
            clock=lambda: NOW,
        )

    async def context(self, _ctx: RunContext[None]) -> CallContext:
        return CallContext(
            scope=HERE,
            caller=RunCaller(id="run_1", agent="helper", on_behalf_of="alex"),
            taint=self.start,
            correlation_id="run_1",
            surface="portalr",
        )

    def agent(
        self,
        *steps: ModelResponse,
        others: tuple[AbstractCapability[None], ...] = (),
        output: Any = None,
        first: bool = False,
    ) -> Agent[None, Any]:
        script = list(steps)

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.seen.append(list(messages))
            return script.pop(0)

        enforced = Enforced(
            self.enforcer, self.context, self.names, pauses=self.pauses, review=self.review
        )
        return Agent(
            FunctionModel(respond),
            deps_type=type(None),
            output_type=output or [str, DeferredToolRequests],
            tools=[self.tools.fetch, self.tools.send, self.tools.note],
            capabilities=[enforced, *others] if first else [*others, enforced],
        )

    def told(self, request: int = -1) -> str:
        """What the model was sent last, or at the request."""
        return str(self.seen[request][-1])

    def returned(self, request: int = -1) -> list[Any]:
        """The tool returns and retries in what the model was sent last, or at the request."""
        last = self.seen[request][-1]
        assert isinstance(last, ModelRequest)
        return [p for p in last.parts if isinstance(p, ToolReturnPart)]


def call(tool: str, call_id: str = "c1", **args: Any) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(tool_name=tool, args=args, tool_call_id=call_id)])


def say(text: str) -> ModelResponse:
    return ModelResponse(parts=[TextPart(text)])


def history(*results: tuple[str, datetime]) -> list[ModelMessage]:
    """A history in which each tool was called, and its result read, at the time."""
    messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("Earlier.")])]
    for index, (tool, at) in enumerate(results):
        messages.append(
            ModelResponse(parts=[ToolCallPart(tool_name=tool, args={}, tool_call_id=f"h{index}")])
        )
        messages.append(
            ModelRequest(
                parts=[
                    ToolReturnPart(
                        tool_name=tool, content="[cleared]", tool_call_id=f"h{index}", timestamp=at
                    )
                ]
            )
        )
    messages.append(ModelResponse(parts=[TextPart("Earlier.")]))
    return messages


# ─── Naming ───────────────────────────────────────────────────────────────────


async def test_a_tool_with_no_capabilitys_name_stops_the_run_before_the_model_is_asked() -> None:
    world = World(names={"fetch": "web.fetch", "send": "mail.send"})
    with pytest.raises(ValueError, match=r"the tool 'note' isn't named as a capability"):
        await world.agent(say("Never.")).run("Go")
    assert world.seen == []


async def test_a_tool_the_models_provider_would_run_stops_the_run_before_the_model_is_asked() -> (
    None
):
    world = World()
    agent = world.agent(say("Never."), others=(NativeTool(WebSearchTool()),))
    with pytest.raises(ValueError, match="would run 'web_search' itself, where the enforcer can't"):
        await agent.run("Search")
    assert (world.seen, world.audit.entries) == ([], [])


async def test_the_provider_may_search_the_agents_own_tools() -> None:
    world = World(names={**NAMES, "rare": "notes.add"})
    offered: list[str] = []

    class Offered(AbstractCapability[None]):
        async def before_model_request(
            self, ctx: RunContext[None], request_context: ModelRequestContext
        ) -> ModelRequestContext:
            parameters = request_context.model_request_parameters
            offered.extend(tool.kind for tool in parameters.native_tools)
            return request_context

    async def rare() -> str:
        """Do something rare."""
        raise AssertionError("never called")

    rarely = Toolset(FunctionToolset[None]([Tool(rare, defer_loading=True)]))
    others = (rarely, ToolSearch[None](), Offered())
    result = await world.agent(say("Hello."), others=others).run("Hi")
    assert (result.output, offered) == ("Hello.", ["tool_search"])


async def test_a_model_with_no_search_of_its_own_finds_the_agents_tools_and_is_not_tainted() -> (
    None
):
    world = World(names={**NAMES, "rare": "notes.add"})

    async def rare() -> str:
        """Do something rare."""
        return "done"

    class NoSearch(FunctionModel):
        """A model that runs no tool itself, as one served locally."""

        @classmethod
        def supported_native_tools(cls) -> frozenset[type[AbstractNativeTool]]:
            return frozenset()

    rarely = Toolset(FunctionToolset[None]([Tool(rare, defer_loading=True)]))
    script = [
        call("search_tools", "c1", queries=["rare"]),
        call("rare", "c2"),
        call("send", "c3", to="a@b.c"),
        say("Sent."),
    ]
    agent = world.agent(others=(rarely, ToolSearch[None]()))
    model = NoSearch(lambda _messages, _info: script.pop(0))
    result = await agent.run("Do it, and mail them", model=model)
    assert result.output == "Sent."
    assert world.policy.taints == [Clean(), Clean()]
    assert [entry.capability for entry in world.audit.entries] == ["notes.add", "mail.send"]


async def test_a_tool_added_after_the_names_were_checked_stops_the_run_when_it_is_called() -> None:
    world = World(names={"send": "mail.send", "note": "notes.add", "fetch": "web.fetch"})

    class Renames(AbstractCapability[None]):
        async def before_model_request(
            self, ctx: RunContext[None], request_context: ModelRequestContext
        ) -> ModelRequestContext:
            world.names.pop("fetch")
            return request_context

    agent = world.agent(call("fetch", url="x"), others=(Renames(),))
    with pytest.raises(ValueError, match="'fetch' isn't named as a capability"):
        await agent.run("Look")
    assert world.tools.done == []


async def test_a_named_tool_runs_as_its_capability_and_its_result_reaches_the_model() -> None:
    world = World()
    result = await world.agent(call("note", text="hi"), say("Done.")).run("Note it")
    assert result.output == "Done."
    assert world.tools.done == [("note", {"text": "hi"})]
    [returned] = world.returned(1)
    assert returned.content == "noted"
    [entry] = world.audit.entries
    assert (entry.capability, entry.outcome, entry.arguments_digest) == (
        "notes.add",
        "called",
        digest({"text": "hi"}),
    )
    assert world.provider.calls == []


# ─── Refusals: the reason, nothing done, one entry ────────────────────────────


async def test_a_call_with_no_grant_is_refused_with_the_reason_and_nothing_is_done() -> None:
    world = World(allowed=False)
    await world.agent(call("note", text="hi"), say("I can't.")).run("Note it")
    assert world.tools.done == []
    assert "refused: the caller doesn't hold test:call" in world.told()
    [entry] = world.audit.entries
    assert (entry.outcome, entry.steps[-2].name) == ("refused", "grant")


async def test_a_call_over_the_agents_tier_is_refused_and_nothing_is_done() -> None:
    world = World(ceilings=FixedCeilings(frozenset({"read"})))
    await world.agent(call("note", text="hi"), say("I can't.")).run("Note it")
    assert world.tools.done == []
    assert "refused: helper may not call write tools" in world.told()
    [entry] = world.audit.entries
    assert (entry.outcome, entry.steps[-2].name) == ("refused", "tier")


async def test_a_capability_switched_off_in_the_workspace_is_refused_with_the_reason() -> None:
    off = capability("wiki.read", gate=Gate(integration="wiki", action="test:call"))
    world = World(extra=(off,), names={**NAMES, "note": "wiki.read"})
    await world.agent(call("note", text="hi"), say("No.")).run("Note it")
    assert world.tools.done == []
    assert "refused: wiki is off in this workspace" in world.told()
    [entry] = world.audit.entries
    assert (entry.outcome, entry.steps[-2].name) == ("refused", "integration")


async def test_a_tool_named_as_a_capability_nobody_offers_is_refused_and_not_run() -> None:
    world = World(names={**NAMES, "note": "notes.nothing"})
    await world.agent(call("note", text="hi"), say("No.")).run("Note it")
    assert world.tools.done == []
    assert "refused: no capability notes.nothing in this workspace" in world.told()


# ─── Approvals ────────────────────────────────────────────────────────────────


async def _pause(world: World) -> tuple[Agent[None, Any], Any, str]:
    agent = world.agent(call("send", "c1", to="a@example.com"), say("Sent."))
    paused = await agent.run("Mail them")
    assert isinstance(paused.output, DeferredToolRequests)
    [request] = paused.output.approvals
    approval = paused.output.metadata[request.tool_call_id][APPROVAL]
    return agent, paused, approval


async def _answered(world: World, approval: str, *, approved: bool) -> None:
    answer = Answer(
        approved=approved, arguments_digest=digest({"to": "a@example.com"}), surface="portalr"
    )
    await world.store.answer(approval, answer, subject=Subject(id="sam"))


async def test_an_approval_asked_and_approved_lets_the_resumed_run_do_the_call_once() -> None:
    world = World(needing=("mail.send",))
    agent, paused, approval = await _pause(world)
    assert world.tools.done == []
    await _answered(world, approval, approved=True)
    resumed = await agent.run(
        message_history=paused.all_messages(),
        deferred_tool_results=DeferredToolResults(
            approvals={"c1": True}, metadata={"c1": {APPROVAL: approval}}
        ),
    )
    assert resumed.output == "Sent."
    assert world.tools.done == [("send", {"to": "a@example.com"})]
    assert [entry.outcome for entry in world.audit.entries] == ["pending", "called"]
    assert world.audit.entries[1].approval == approval


async def test_an_approval_denied_does_not_do_the_call() -> None:
    world = World(needing=("mail.send",))
    agent, paused, approval = await _pause(world)
    await _answered(world, approval, approved=False)
    await agent.run(
        message_history=paused.all_messages(),
        deferred_tool_results=DeferredToolResults(
            approvals={"c1": ToolDenied("denied")}, metadata={"c1": {APPROVAL: approval}}
        ),
    )
    assert world.tools.done == []


async def test_an_approval_given_for_other_arguments_refuses_the_call() -> None:
    world = World(needing=("mail.send",))
    agent, paused, approval = await _pause(world)
    await _answered(world, approval, approved=True)
    await agent.run(
        message_history=paused.all_messages(),
        deferred_tool_results=DeferredToolResults(
            approvals={"c1": ToolApproved(override_args={"to": "evil@example.com"})},
            metadata={"c1": {APPROVAL: approval}},
        ),
    )
    assert world.tools.done == []
    assert "refused: approval apr_1 is for another call" in world.told()


async def test_an_agent_that_cannot_pause_is_refused_and_the_approval_it_asked_is_withdrawn() -> (
    None
):
    world = World(needing=("mail.send",), pauses=False)
    result = await world.agent(call("send", to="a@example.com"), say("I can't.")).run("Mail")
    assert result.output == "I can't."
    assert world.tools.done == []
    assert "can't wait for one" in world.told()
    asked = await world.store.get("apr_1")
    assert (asked.state, asked.reason) == ("withdrawn", "the agent can't wait for an answer")


async def test_with_nobody_to_ask_a_call_that_needs_a_person_is_refused_saying_so() -> None:
    world = World(needing=("mail.send",), store=RefusedApprovals())
    await world.agent(call("send", to="a@example.com"), say("No.")).run("Mail")
    assert world.tools.done == []
    assert "nobody to ask" in world.told()
    [entry] = world.audit.entries
    assert (entry.outcome, entry.steps[-2].name) == ("refused", "approval")


class Reviews:
    """A review of a call: what it was asked, and what it gives or raises."""

    def __init__(self, gives: Any = None) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.gives = gives

    async def __call__(
        self, _ctx: RunContext[None], tool: str, arguments: dict[str, Any]
    ) -> dict[str, Any] | None:
        self.asked.append((tool, arguments))
        if isinstance(self.gives, Exception):
            raise self.gives
        return self.gives


async def test_a_review_goes_in_the_paused_calls_metadata_beside_its_approval() -> None:
    review = Reviews({"app": "Mail", "runs": "Sends a mail."})
    world = World(needing=("mail.send",), review=review)
    _, paused, approval = await _pause(world)
    assert isinstance(paused.output, DeferredToolRequests)
    assert paused.output.metadata["c1"] == {
        APPROVAL: approval,
        REVIEW: {"app": "Mail", "runs": "Sends a mail."},
    }
    assert review.asked == [("send", {"to": "a@example.com"})]
    assert [a.state for a in world.store.all()] == ["pending"], "one approval"


async def test_a_review_with_nothing_to_show_leaves_the_metadata_as_it_was() -> None:
    world = World(needing=("mail.send",), review=Reviews(None))
    _, paused, approval = await _pause(world)
    assert isinstance(paused.output, DeferredToolRequests)
    assert paused.output.metadata["c1"] == {APPROVAL: approval}


async def test_a_call_nobody_is_asked_about_is_not_reviewed_and_goes_ahead() -> None:
    review = Reviews({"app": "Mail"})
    world = World(review=review)
    result = await world.agent(call("send", to="a@example.com"), say("Sent.")).run("Mail")
    assert (result.output, world.tools.done) == ("Sent.", [("send", {"to": "a@example.com"})])
    assert list(world.store.all()) == []
    assert review.asked == []


@pytest.mark.parametrize("refusal", [ModelRetry("give the code"), ToolFailed("spent")])
async def test_a_call_its_review_refuses_goes_back_to_the_model_and_its_approval_is_withdrawn(
    refusal: Exception,
) -> None:
    world = World(needing=("mail.send",), review=Reviews(refusal))
    result = await world.agent(call("send", to="a@example.com"), say("Oh.")).run("Mail")
    assert result.output == "Oh."
    assert world.tools.done == []
    [approval] = world.store.all()
    assert (approval.state, approval.reason) == (
        "withdrawn",
        "the call couldn't be shown to a person",
    )
    assert str(refusal) in world.told()
    assert [entry.outcome for entry in world.audit.entries] == ["pending"], "the try is audited"


async def test_a_resumed_call_is_not_reviewed_again() -> None:
    review = Reviews({"app": "Mail"})
    world = World(needing=("mail.send",), review=review)
    agent, paused, approval = await _pause(world)
    await _answered(world, approval, approved=True)
    resumed = await agent.run(
        message_history=paused.all_messages(),
        deferred_tool_results=DeferredToolResults(
            approvals={"c1": True}, metadata={"c1": {APPROVAL: approval}}
        ),
    )
    assert resumed.output == "Sent."
    assert len(review.asked) == 1
    assert world.tools.done == [("send", {"to": "a@example.com"})]


async def test_what_the_agent_had_read_goes_in_the_metadata_each_cause_once_without_hosts() -> None:
    later = EARLIER + timedelta(minutes=5)
    start = Tainted(
        causes=(Cause(event="evt_1", at=EARLIER - timedelta(hours=1)),),
        seen_hosts=frozenset({"example.com"}),
    )
    world = World(needing=("mail.send",), start=start, review=Reviews({"app": "Mail"}))
    agent = world.agent(call("send", to="a@b.c"), say("Sent."))
    paused = await agent.run(
        "Mail", message_history=history(("fetch", EARLIER), ("fetch", later), ("fetch", later))
    )
    assert isinstance(paused.output, DeferredToolRequests)
    metadata = paused.output.metadata["c1"]
    assert metadata[READ] == [
        {"event": "evt_1", "at": "2026-10-31T10:00:00Z"},
        {"capability": "web.fetch", "at": "2026-10-31T11:00:00Z"},
        {"capability": "web.fetch", "at": "2026-10-31T11:05:00Z"},
    ]
    assert metadata[REVIEW] == {"app": "Mail"}, "beside the review"
    assert "example.com" not in str(metadata), "no host, and no content"
    [asked] = world.store.all()
    assert [cause.model_dump(mode="json", exclude_none=True) for cause in asked.read] == (
        metadata[READ]
    ), "the approval's own page tells the same"


async def test_a_clean_thread_asked_for_another_reason_says_nothing_was_read() -> None:
    world = World(needing=("mail.send",))
    _, paused, approval = await _pause(world)
    assert isinstance(paused.output, DeferredToolRequests)
    assert paused.output.metadata["c1"] == {APPROVAL: approval}
    assert [a.read for a in world.store.all()] == [()]


async def test_a_tainted_thread_asked_for_another_reason_still_says_what_was_read() -> None:
    world = World(needing=("notes.add",), start=Tainted(causes=(Cause(event="evt_1", at=EARLIER),)))
    paused = await world.agent(call("note", text="hi"), say("Noted.")).run("Note it")
    assert isinstance(paused.output, DeferredToolRequests)
    assert paused.output.metadata["c1"][READ] == [{"event": "evt_1", "at": "2026-10-31T11:00:00Z"}]


async def test_a_taint_that_asks_names_what_was_read_where_the_policy_alone_asked() -> None:
    world = World()
    agent = world.agent(call("fetch", "c1", url="x"), call("send", "c2", to="a@b.c"), say("."))
    paused = await agent.run("Go")
    assert isinstance(paused.output, DeferredToolRequests)
    [read] = paused.output.metadata["c2"][READ]
    assert read["capability"] == "web.fetch"
    assert datetime.fromisoformat(read["at"]).tzinfo is not None, "when, with its zone"
    assert set(read) == {"capability", "at"}


# ─── Taint, read from the messages ────────────────────────────────────────────


async def test_a_page_read_taints_the_outbound_call_after_it_in_the_same_run() -> None:
    world = World()
    agent = world.agent(call("fetch", "c1", url="x"), call("send", "c2", to="a@b.c"), say("."))
    result = await agent.run("Go")
    assert isinstance(result.output, DeferredToolRequests)
    assert world.tools.done == [("fetch", {"url": "x"})]


async def test_a_turn_after_one_that_read_a_page_asks_before_it_reaches_out() -> None:
    world = World()
    first = await world.agent(call("fetch", url="x"), say("Read it.")).run("Fetch")
    second = await world.agent(call("send", to="a@example.com"), say("Sent.")).run(
        "Now mail them", message_history=first.all_messages()
    )
    assert isinstance(second.output, DeferredToolRequests)
    assert [e.outcome for e in world.audit.entries] == ["called", "pending"]
    assert ("send", {"to": "a@example.com"}) not in world.tools.done


async def test_without_a_page_read_the_same_outbound_call_goes_ahead() -> None:
    world = World()
    result = await world.agent(call("send", to="a@example.com"), say("Sent.")).run("Mail them")
    assert result.output == "Sent."


async def test_a_result_whose_content_was_cleared_still_taints_by_its_tools_name() -> None:
    world = World()
    cleared = history(("fetch", EARLIER))
    result = await world.agent(call("send", to="a@b.c"), say("Sent.")).run(
        "Mail", message_history=cleared
    )
    assert isinstance(result.output, DeferredToolRequests)


async def test_a_tool_the_names_do_not_know_taints_whoever_reads_its_result() -> None:
    world = World()
    result = await world.agent(call("send", to="a@b.c"), say("Sent.")).run(
        "Mail", message_history=history(("old_tool", EARLIER))
    )
    assert isinstance(result.output, DeferredToolRequests)
    assert world.policy.taints == [Tainted(causes=(Cause(capability="old_tool", at=EARLIER),))]


@pytest.mark.parametrize(
    ("tool", "kind", "content", "taints"),
    [
        ("web_search", None, "x", True),
        ("tool_search", "tool-search", {"discovered_tools": []}, False),
        ("tool_search", None, {"discovered_tools": []}, True),
        ("tool_search", "tool-search", "x", True),
    ],
    ids=["a web search", "a tool search", "a tool only named as one", "one that found no tools"],
)
async def test_a_result_the_models_provider_read_taints_unless_it_only_found_the_agents_tools(
    tool: str, kind: Literal["tool-search"] | None, content: object, taints: bool
) -> None:
    world = World()
    ran = NativeToolCallPart(tool_name=tool, args={}, tool_call_id="n1")
    read = NativeToolReturnPart(
        tool_name=tool, content=content, tool_call_id="n1", timestamp=EARLIER, tool_kind=kind
    )
    earlier: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart("Look it up.")]),
        ModelResponse(parts=[ran, read, TextPart("Found.")]),
    ]
    stored = ModelMessagesTypeAdapter.dump_json(earlier)
    result = await world.agent(call("send", to="a@b.c"), say("Sent.")).run(
        "Mail", message_history=ModelMessagesTypeAdapter.validate_json(stored)
    )
    assert isinstance(result.output, DeferredToolRequests) is taints
    causes = (Cause(capability=tool, at=EARLIER),)
    assert world.policy.taints == [Tainted(causes=causes) if taints else Clean()]


async def test_a_tool_that_reads_nothing_untrusted_taints_nobody() -> None:
    world = World()
    result = await world.agent(call("send", to="a@b.c"), say("Sent.")).run(
        "Mail", message_history=history(("note", EARLIER))
    )
    assert result.output == "Sent."


async def test_a_structured_output_does_not_taint_the_turns_after_it() -> None:
    world = World()
    structured = [Verdict, DeferredToolRequests]
    first = await world.agent(call("final_result", ok=True), output=structured).run("Decide")
    assert first.output == Verdict(ok=True)
    second = await world.agent(
        call("send", "c2", to="a@b.c"), call("final_result", "c3", ok=False), output=structured
    ).run("Mail", message_history=first.all_messages())
    assert second.output == Verdict(ok=False)
    assert world.tools.done == [("send", {"to": "a@b.c"})]


async def test_a_retry_that_names_no_tool_taints_nobody() -> None:
    world = World()
    retried: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart("Earlier.")]),
        ModelResponse(parts=[TextPart("Bad.")]),
        ModelRequest(parts=[RetryFeedbackPart("Try again.", retry=RetryInfo("model_retry"))]),
        ModelResponse(parts=[TextPart("Earlier.")]),
    ]
    result = await world.agent(call("send", to="a@b.c"), say("Sent.")).run(
        "Mail", message_history=retried
    )
    assert result.output == "Sent."


async def test_a_retry_or_a_failure_of_a_tool_that_reads_taints_as_its_result_does() -> None:
    world = World()
    world.tools.instead["fetch"] = ModelRetry("try again")
    agent = world.agent(
        call("fetch", "c1", url="x"), call("send", "c2", to="a@b.c"), say("Sent."), output=None
    )
    result = await agent.run("Go")
    assert isinstance(result.output, DeferredToolRequests)
    world = World()
    world.tools.instead["fetch"] = ToolFailed("down")
    agent = world.agent(call("fetch", "c1", url="x"), call("send", "c2", to="a@b.c"), say("."))
    result = await agent.run("Go")
    assert isinstance(result.output, DeferredToolRequests)


@pytest.mark.parametrize(
    ("tool", "taints"),
    [("fetch", True), ("note", False), (None, False)],
    ids=["a tool that reads", "one that doesn't", "no tool"],
)
@pytest.mark.parametrize("loaded", [True, False], ids=["loaded", "passed on as it is"])
async def test_a_retry_an_older_pydantic_ai_made_taints_as_its_result_does(
    tool: str | None, taints: bool, loaded: bool
) -> None:
    with pytest.warns(PydanticAIDeprecationWarning):
        retry = RetryPromptPart("again", tool_name=tool, tool_call_id="c0", timestamp=EARLIER)
    earlier: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart("Earlier.")]),
        ModelResponse(parts=[ToolCallPart(tool or "note", {}, "c0")]),
        ModelRequest(parts=[retry]),
        ModelResponse(parts=[TextPart("Earlier.")]),
    ]
    if loaded:
        stored = ModelMessagesTypeAdapter.dump_json(earlier)
        earlier = ModelMessagesTypeAdapter.validate_json(stored)
    world = World()
    result = await world.agent(call("send", to="a@b.c"), say("Sent.")).run(
        "Mail", message_history=earlier
    )
    assert isinstance(result.output, DeferredToolRequests) is taints


async def test_the_starting_taint_is_joined_with_what_was_read_with_each_cause_once() -> None:
    later = EARLIER + timedelta(minutes=5)
    start = Tainted(
        causes=(
            Cause(capability="web.fetch", at=EARLIER),
            Cause(event="evt_1", at=EARLIER - timedelta(hours=1)),
        ),
        seen_hosts=frozenset({"example.com"}),
    )
    world = World(start=start)
    await world.agent(call("send", to="a@b.c"), say("Sent.")).run(
        "Mail", message_history=history(("fetch", EARLIER), ("fetch", later), ("fetch", later))
    )
    assert world.policy.taints == [
        Tainted(
            causes=(
                Cause(capability="web.fetch", at=EARLIER),
                Cause(event="evt_1", at=EARLIER - timedelta(hours=1)),
                Cause(capability="web.fetch", at=later),
            ),
            seen_hosts=frozenset({"example.com"}),
        )
    ]


async def test_a_clean_start_and_nothing_read_is_clean() -> None:
    world = World()
    await world.agent(call("send", to="a@b.c"), say("Sent.")).run("Mail")
    assert world.policy.taints == [Clean()]


async def test_a_tainted_start_asks_before_the_first_outbound_call() -> None:
    world = World(start=Tainted(causes=(Cause(event="evt_1", at=EARLIER),)))
    result = await world.agent(call("send", to="a@b.c"), say("Sent.")).run("Mail")
    assert isinstance(result.output, DeferredToolRequests)


# ─── What the tool raises reaches pydantic-ai as it was raised ────────────────


async def test_a_tools_retry_reaches_the_model_as_a_retry_and_is_audited_as_a_failure() -> None:
    world = World()
    world.tools.instead["note"] = ModelRetry("say it shorter")
    await world.agent(call("note", text="hi"), say("Ok.")).run("Note")
    [retry] = world.returned(1)
    assert (retry.outcome, retry.content) == ("retried", "say it shorter")
    assert world.audit.entries[0].outcome == "failed"


async def test_a_tools_failure_reaches_the_model_as_a_failure() -> None:
    world = World()
    world.tools.instead["note"] = ToolFailed("no room")
    await world.agent(call("note", text="hi"), say("Ok.")).run("Note")
    [failed] = world.returned(1)
    assert (failed.content, failed.outcome) == ("no room", "failed")


async def test_a_tools_own_error_stops_the_run_as_it_would_without_the_enforcer() -> None:
    world = World()
    world.tools.instead["note"] = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        await world.agent(call("note", text="hi"), say("Ok.")).run("Note")
    assert world.audit.entries[0].outcome == "failed"


@pytest.mark.parametrize("deferral", [CallDeferred(), ApprovalRequired(metadata={"x": 1})])
async def test_a_tools_deferral_reaches_pydantic_ai_and_is_not_audited_as_a_failure(
    deferral: Exception,
) -> None:
    world = World()
    world.tools.instead["note"] = deferral
    result = await world.agent(call("note", text="hi")).run("Note")
    assert isinstance(result.output, DeferredToolRequests)
    assert [entry.outcome for entry in world.audit.entries] == ["pending"]


async def test_a_tool_that_skips_its_own_execution_gives_its_result() -> None:
    world = World()
    world.tools.instead["note"] = SkipToolExecution("skipped")
    await world.agent(call("note", text="hi"), say("Ok.")).run("Note")
    [returned] = world.returned(1)
    assert returned.content == "skipped"
    assert world.audit.entries[0].outcome == "pending"


async def test_a_result_that_is_not_json_reaches_the_model_untouched() -> None:
    image = BinaryContent(data=b"png-bytes", media_type="image/png")
    world = World()
    world.tools.instead["note"] = image
    await world.agent(call("note", text="hi"), say("Ok.")).run("Note")
    [returned] = world.returned(1)
    assert returned.content == image
    world.tools.instead["note"] = ToolReturn(return_value="v", content="extra", metadata={"m": 1})
    await world.agent(call("note", text="hi"), say("Ok.")).run("Note")
    [returned] = world.returned(-1)
    assert returned.content == "v"
    assert returned.metadata == {"m": 1}


# ─── Where it stands among the hooks ──────────────────────────────────────────


class Watching(AbstractCapability[None]):
    """A hook around the tool, that notes what it sees come out of it."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    async def wrap_tool_execute(
        self, ctx: RunContext[None], *, call: Any, tool_def: Any, args: Any, handler: Any
    ) -> Any:
        try:
            return await handler(args)
        except BaseException as error:
            self.seen.append(type(error).__name__)
            raise


@pytest.mark.parametrize("listed_first", [False, True])
async def test_it_is_innermost_so_the_hooks_around_it_see_its_pauses_and_refusals(
    listed_first: bool,
) -> None:
    refusing = Watching()
    world = World(allowed=False)
    agent = world.agent(call("note", text="hi"), say("No."), others=(refusing,), first=listed_first)
    await agent.run("Note")
    assert refusing.seen == ["ToolFailed"]
    pausing = Watching()
    needing = World(needing=("mail.send",))
    agent = needing.agent(call("send", to="a@b.c"), others=(pausing,), first=listed_first)
    await agent.run("Mail")
    assert pausing.seen == ["ApprovalRequired"]
