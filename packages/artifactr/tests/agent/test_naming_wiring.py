"""What the naming job's request carries, how it ends, and what it keeps apart (ADR-0123).

These are the parts of the job that no outcome shows by itself: a request's limits, its spans and
tokens, its own context, who it asks for, and what closing does to it. Each test fails when its
line of the code is taken out.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any, override

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import SpanContext
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import FinishReason
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.settings import ModelSettings

from artifactr.agent import USE_MODEL, Naming, Session
from artifactr.core import (
    Actor,
    ExternalAgentActor,
    MessagePosted,
    PostMessage,
    RenameThread,
    RunEnded,
    UserActor,
)
from artifactr.workspace import Access, InMemoryStorage, Limits, Workspace, Workspaces
from lattice_core.settings import CHAT_NAME, SettingsDefaults
from tests.agent.conftest import (
    ALICE,
    Gate,
    MakeRunner,
    Script,
    call,
    make_agent,
    say,
    settled,
    started,
)
from tests.agent.test_naming import (
    FIRST_LINE,
    MARKER,
    PATIENCE,
    SAYS,
    Deadline,
    Names,
    Observed,
    Port,
    _chat,
    _renames,
    _say,
)

BOB = UserActor(id="bob", name="Bob")


class Marking(AbstractCapability[Session[Any]]):
    """Adds to the request's body as the gateway does, and records what its session is."""

    def __init__(self) -> None:
        self.summary: list[bool] = []
        self.settings: list[dict[str, Any]] = []

    @override
    async def before_model_request(
        self, ctx: RunContext[Session[Any]], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        self.summary.append(ctx.deps.summary)
        settings: dict[str, Any] = dict(request_context.model_settings or {})
        self.settings.append(dict(settings))
        settings["extra_body"] = {**(settings.get("extra_body") or {}), "marked": True}
        request_context.model_settings = ModelSettings(**settings)
        return request_context


def _named_span(seen: Observed) -> ReadableSpan:
    [span] = [s for s in seen.spans.get_finished_spans() if s.name == "invoke_workflow naming"]
    return span


# ─── the request ──────────────────────────────────────────────────────────────


async def test_the_request_has_the_limits_and_thinking_off_that_the_naming_gives(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    marking = Marking()  # sees the settings as the request is made, before a model drops any
    naming = Naming(model="small", max_tokens=37, capabilities=[marking])
    runner = runners(make_agent(Script(say("Done."))), model_for=names.lookup, naming=naming)
    await _say(runner, ws, thread)
    [settings] = marking.settings
    assert settings["max_tokens"] == 37
    assert settings["temperature"] == 0
    assert settings["thinking"] is False


async def test_what_the_application_adds_to_the_settings_is_sent_and_the_jobs_own_win(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    asked = ModelSettings(extra_body={"reasoning_effort": "none"}, max_tokens=999)
    naming = Naming(model="small", model_settings=asked)
    runner = runners(make_agent(Script(say("Done."))), model_for=names.lookup, naming=naming)
    await _say(runner, ws, thread)
    settings = names.infos[0].model_settings or {}
    assert settings.get("extra_body") == {"reasoning_effort": "none"}
    assert settings.get("max_tokens") == 60, "the job's own limit is not the application's to raise"


async def test_a_model_that_answers_nothing_is_asked_once_and_not_again(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names = Names("")
    runner = runners(
        make_agent(Script(say("Done."))), model_for=names.lookup, naming=Naming(model="small")
    )
    await _say(runner, ws, thread)
    assert len(names.requests) == 1, "no retries: one request"
    assert (await ws.thread(thread.id)).title == FIRST_LINE


async def test_the_capabilities_of_the_naming_are_on_its_request_and_its_session_is_a_summarys(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names, marking = Names("Convert CSV to JSON"), Marking()
    naming = Naming(model="small", capabilities=[marking])
    runner = runners(make_agent(Script(say("Done."))), model_for=names.lookup, naming=naming)
    await _say(runner, ws, thread)
    assert (names.infos[0].model_settings or {}).get("extra_body") == {"marked": True}
    assert marking.summary == [True], "a request with no tools and no run of its own"


@pytest.mark.parametrize("reason", ["length", "content_filter", "error"])
async def test_an_answer_that_did_not_finish_is_never_saved(
    ws: Workspace, runners: MakeRunner, reason: FinishReason, caplog: pytest.LogCaptureFixture
) -> None:
    seen = Observed()
    thread = await _chat(ws)
    names = Names(("Summar", reason))
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    with caplog.at_level(logging.WARNING, logger="artifactr.agent"):
        await _say(runner, ws, thread)
    assert (await ws.thread(thread.id)).title == FIRST_LINE
    assert (await ws.thread(thread.id)).stand_in is True
    assert seen.outcomes() == {"unfinished": 1}
    assert (_named_span(seen).attributes or {})["artifactr.naming.answered"] is False
    assert reason in caplog.text


async def test_an_answer_that_stopped_is_saved_and_one_with_no_reason_is_too(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread, other = await _chat(ws), await _chat(ws, "plan a trip")
    names = Names(("Convert CSV to JSON", "stop"), "Plan a trip")  # the second gave no reason
    runner = runners(
        make_agent(Script(say("Done."), say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
    )
    await _say(runner, ws, thread)
    await _say(runner, ws, other, "plan a trip to Lisbon")
    assert [e.title for _, e in _renames(await ws.read())] == ["Convert CSV to JSON", "Plan a trip"]


# ─── what the job keeps apart ─────────────────────────────────────────────────


async def test_its_tokens_are_counted_once_on_its_span_and_in_its_metric_and_never_the_turns(
    ws: Workspace, runners: MakeRunner
) -> None:
    seen = Observed()
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    await _say(runner, ws, thread)
    assert seen.tokens() == {"input": 11, "output": 3}, "once each, not doubled"
    attributes = _named_span(seen).attributes or {}
    assert attributes["gen_ai.usage.input_tokens"] == 11
    assert attributes["gen_ai.usage.output_tokens"] == 3
    [ended] = [e.event for e in await ws.read() if isinstance(e.event, RunEnded)]
    assert ended.usage is None or ended.usage.input_tokens != 11, "the turn's usage is its own"


async def test_its_span_is_a_trace_of_its_own_linked_to_the_turns_span(
    ws: Workspace, runners: MakeRunner
) -> None:
    seen = Observed()
    thread = await _chat(ws)
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=Names("Convert CSV to JSON").lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    with seen.tracer.get_tracer("test").start_as_current_span("send") as parent:
        await _say(runner, ws, thread)
    span = _named_span(seen)
    assert span.parent is None, "not a child of the turn's trace"
    assert span.context is not None
    assert span.context.trace_id != parent.get_span_context().trace_id
    [link] = span.links
    assert link.context.trace_id in {
        s.context.trace_id for s in seen.spans.get_finished_spans() if s.context is not None
    }
    assert link.context.span_id != span.context.span_id


async def test_a_failure_leaves_its_type_on_the_span_and_never_its_text(
    ws: Workspace, runners: MakeRunner
) -> None:
    seen = Observed()
    thread = await _chat(ws)
    names = Names(RuntimeError("the gateway key 12345 is missing"))
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    await _say(runner, ws, thread)
    span = _named_span(seen)
    assert span.status.description == "RuntimeError"
    assert (span.attributes or {})["error.type"] == "RuntimeError"
    assert span.events == (), "no exception event, whose message is its text"
    assert "12345" not in repr(span.attributes) + repr(span.status)


async def test_the_job_does_not_share_the_turns_context(ws: Workspace, runners: MakeRunner) -> None:
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(say("Done."))), model_for=names.lookup, naming=Naming(model="small")
    )
    MARKER.set("the turn's")
    try:
        await _say(runner, ws, thread)
    finally:
        MARKER.set(None)
    assert names.markers == [None]


# ─── whom it asks for, and whose words it reads ───────────────────────────────


@pytest.mark.parametrize(("sender", "names_it"), [(BOB, True), (ALICE, False)])
async def test_the_model_is_asked_for_the_author_of_the_message(
    runners: MakeRunner, sender: UserActor, names_it: bool
) -> None:
    async def authorize(_t: str, _w: str | None, actor: Actor, access: Access) -> bool:
        if access.action != USE_MODEL:
            return True
        asked = getattr(actor, "on_behalf_of", None)
        return asked is not None and asked.id == "bob"

    workspaces = Workspaces(InMemoryStorage(), authorize=authorize)
    ws = await workspaces.open("t", "w", actor=sender)
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(say("Done."))), model_for=names.lookup, naming=Naming(model="small")
    )
    await _say(runner, ws, thread)
    assert bool(names.requests) is names_it
    assert ((await ws.thread(thread.id)).title == "Convert CSV to JSON") is names_it


async def test_the_words_of_a_connected_app_are_read_as_a_persons(
    runners: MakeRunner,
) -> None:
    workspaces = Workspaces(InMemoryStorage())
    app = ExternalAgentActor(client_id="app", on_behalf_of=ALICE)
    ws = await workspaces.open("t", "w", actor=app)
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(say("Done."))), model_for=names.lookup, naming=Naming(model="small")
    )
    await _say(runner, ws, thread)
    assert names.asked().count("how do I convert a csv to json?") == 1
    assert (await ws.thread(thread.id)).title == "Convert CSV to JSON"


async def test_the_agents_own_words_and_notices_are_never_read(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(say("Use csv.DictReader."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
    )
    await _say(runner, ws, thread)
    log = [e.event for e in await ws.read() if isinstance(e.event, MessagePosted)]
    assert any("DictReader" in m.content for m in log), "the agent answered"
    assert "DictReader" not in names.asked()


# ─── the deadline is the whole job's, and closing stops it ───────────────────


class Stuck(SettingsDefaults):
    """Settings whose read of ``chat:name`` never returns, as a store that waits on a lock."""

    def __init__(self) -> None:
        super().__init__()
        self.waits = asyncio.Event()

    @override
    async def values(
        self, tenant_id: str, workspace_id: str | None, person_id: str | None, keys: Sequence[str]
    ) -> Mapping[str, Any]:
        if CHAT_NAME in keys:
            self.waits.set()
            await asyncio.Event().wait()
        return await super().values(tenant_id, workspace_id, person_id, keys)


async def test_a_job_that_waits_on_storage_is_given_up_at_its_deadline_too(
    runners: MakeRunner, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    deadline, stuck = Deadline(monkeypatch), Stuck()
    ws = await Workspaces(InMemoryStorage(), limits=Limits(stuck)).open("t", "w", actor=ALICE)
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    naming = Naming(model="small", deadline=deadline.length)
    runner = runners(make_agent(Script(say("Done."))), model_for=names.lookup, naming=naming)
    with caplog.at_level(logging.WARNING, logger="artifactr.agent"):
        await started(await runner.send(ws, thread.id, SAYS)).wait()
        await asyncio.wait_for(stuck.waits.wait(), timeout=PATIENCE)
        deadline.falls()
        await asyncio.wait_for(settled(thread.id, runner), timeout=PATIENCE)
    assert "took too long" in caplog.text
    assert names.requests == []


async def test_closing_the_runner_cancels_the_job_that_asks_and_nothing_starts_after_it(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    names.release = asyncio.Event()
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small", deadline=timedelta(minutes=5)),
    )
    await started(await runner.send(ws, thread.id, SAYS)).wait()
    await asyncio.wait_for(names.entered.wait(), timeout=PATIENCE)
    await asyncio.wait_for(runner.aclose(), timeout=PATIENCE)  # not by waiting out the deadline
    assert names.cancelled, "the model's request was cancelled, not left asking"
    names.release.set()
    await asyncio.sleep(0.1)
    assert len(names.requests) == 1
    assert (await ws.thread(thread.id)).title == FIRST_LINE


async def test_a_turn_that_ends_after_the_runner_closed_starts_no_job(
    ws: Workspace, gate: Gate, app_tools: Any, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(call("hold"), say("Done.")), tools=[app_tools]),
        model_for=names.lookup,
        naming=Naming(model="small", after_answer=True),
    )
    gate.entered, gate.release = asyncio.Event(), asyncio.Event()
    handle = started(await runner.send(ws, thread.id, SAYS))
    await asyncio.wait_for(gate.entered.wait(), timeout=PATIENCE)
    await runner.aclose()
    await asyncio.gather(handle.task, return_exceptions=True)
    await asyncio.sleep(0.1)
    assert names.requests == [], "the job after the answer is not started by a closed Runner"


# ─── a message that joins the turn ────────────────────────────────────────────


async def test_a_message_that_joined_the_turn_is_named_from_once_the_turn_ends(
    ws: Workspace,
    gate: Gate,
    app_tools: Any,
    runners: MakeRunner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueue, delivered = RunContext.enqueue, asyncio.Event()

    def deliver(ctx: RunContext[Any], *content: Any, **options: Any) -> str | None:
        queued = enqueue(ctx, *content, **options)
        delivered.set()
        return queued

    monkeypatch.setattr(RunContext, "enqueue", deliver)
    thread = await _chat(ws, "hi")
    names = Names("NONE", "Plan a Lisbon trip")
    runner = runners(
        make_agent(Script(call("hold"), say("Done.")), tools=[app_tools]),
        model_for=names.lookup,
        naming=Naming(model="small"),
    )
    gate.entered, gate.release = asyncio.Event(), asyncio.Event()
    handle = started(await runner.send(ws, thread.id, "hi"))
    await asyncio.wait_for(gate.entered.wait(), timeout=PATIENCE)
    await runner.drain()  # the first job asked, and was given nothing to name it by
    assert (await ws.thread(thread.id)).title == "hi"
    await ws.commit(PostMessage(thread_id=thread.id, content="plan a lisbon trip"))
    await asyncio.wait_for(delivered.wait(), timeout=PATIENCE)  # by the turn's watcher
    gate.release.set()
    await handle.wait()
    await settled(thread.id, runner)
    assert (await ws.thread(thread.id)).title == "Plan a Lisbon trip"
    assert "plan a lisbon trip" in names.asked(1)


async def test_a_turn_no_message_joined_asks_only_once(ws: Workspace, runners: MakeRunner) -> None:
    thread = await _chat(ws)
    names = Names("NONE")
    runner = runners(
        make_agent(Script(say("Done."))), model_for=names.lookup, naming=Naming(model="small")
    )
    await _say(runner, ws, thread)
    assert len(names.requests) == 1


# ─── what each job is counted as ──────────────────────────────────────────────


async def _counted(
    runners: MakeRunner, ws: Workspace, thread_title: str, *texts: str, names: Names | None = None
) -> dict[str, int]:
    seen = Observed()
    thread = await _chat(ws, thread_title)
    runner = runners(
        make_agent(Script(*[say("Done.")] * len(texts))),
        model_for=(names or Names("Convert CSV to JSON")).lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    for text in texts:
        await _say(runner, ws, thread, text)
    return seen.outcomes()


async def test_a_name_saved_is_named_and_a_greeting_is_unnamed(
    ws: Workspace, runners: MakeRunner
) -> None:
    assert await _counted(runners, ws, FIRST_LINE, SAYS) == {"named": 1}
    other = await _chat(ws, "hi")
    assert await _counted(runners, ws, "hi", "hi", names=Names("NONE")) == {"unnamed": 1}
    assert other.id != ""


async def test_a_chat_a_person_named_first_is_counted_kept_and_the_model_is_not_asked(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await ws.create_thread("Mine")
    seen = Observed()
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    await _say(runner, ws, thread)
    assert seen.outcomes() == {}, "named before it began: no job's business, so counted nowhere"
    assert names.requests == []


async def test_a_chat_with_naming_off_is_counted_off_and_one_with_too_many_messages_skipped(
    runners: MakeRunner,
) -> None:
    seen = Observed()
    names = Names("Convert CSV to JSON")
    workspaces = Workspaces(InMemoryStorage(), limits=Limits(Port(off=["alice"])))
    ws = await workspaces.open("t", "w", actor=ALICE)
    thread = await _chat(ws)
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    await _say(runner, ws, thread)
    assert seen.outcomes() == {"off": 1}

    seen = Observed()
    ws = await Workspaces(InMemoryStorage()).open("t", "w", actor=ALICE)
    thread = await _chat(ws)
    for i in range(4):
        await ws.commit(PostMessage(thread_id=thread.id, content=f"message {i}"))
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    await _say(runner, ws, thread)
    assert set(seen.outcomes()) == {"skipped"}
    assert names.requests == []


async def test_a_name_saved_stays_named_when_the_read_after_it_fails(
    ws: Workspace, runners: MakeRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = Observed()
    thread = await _chat(ws)
    saved = {"yes": False}
    commit, read = Workspace.commit, Workspace.thread

    async def committing(self: Workspace, command: Any, **options: Any) -> Any:
        result = await commit(self, command, **options)
        saved["yes"] = saved["yes"] or isinstance(command, RenameThread)
        return result

    async def reading(self: Workspace, thread_id: str) -> Any:
        if saved["yes"]:
            saved["yes"] = False  # once: the turn reads the chat too
            raise RuntimeError("the store went away")
        return await read(self, thread_id)

    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=Names("Convert CSV to JSON").lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    monkeypatch.setattr(Workspace, "commit", committing)
    monkeypatch.setattr(Workspace, "thread", reading)
    await started(await runner.send(ws, thread.id, SAYS)).wait()
    await settled(thread.id, runner)
    monkeypatch.undo()
    assert seen.outcomes() == {"named": 1}
    assert (await ws.thread(thread.id)).title == "Convert CSV to JSON"


# ─── what is logged ───────────────────────────────────────────────────────────


async def test_a_model_that_may_not_be_used_logs_why_and_not_the_notice_of_a_turn(
    runners: MakeRunner, caplog: pytest.LogCaptureFixture
) -> None:
    async def authorize(_t: str, _w: str | None, _actor: Actor, access: Access) -> bool:
        return access.action != USE_MODEL

    ws = await Workspaces(InMemoryStorage(), authorize=authorize).open("t", "w", actor=ALICE)
    thread = await _chat(ws)
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=Names("x").lookup,
        naming=Naming(model="small"),
    )
    with caplog.at_level(logging.WARNING, logger="artifactr.agent"):
        await _say(runner, ws, thread)
    assert "not allowed" in caplog.text
    assert "default model" not in caplog.text, "a turn's notice is about a turn"


# ─── a message that comes while a job asks, a person's rename, a late save ────


async def test_a_message_that_comes_while_the_job_asks_has_it_ask_once_more_when_it_ends(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws, "hi")
    names = Names("NONE", "Plan a Lisbon trip")
    names.release = asyncio.Event()
    runner = runners(
        make_agent(Script(say("Hello."), say("Sure."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
    )
    await started(await runner.send(ws, thread.id, "hi")).wait()
    await asyncio.wait_for(names.entered.wait(), timeout=PATIENCE)  # the first job is asking
    await started(await runner.send(ws, thread.id, "plan a lisbon trip")).wait()
    names.release.set()
    await asyncio.wait_for(settled(thread.id, runner), timeout=PATIENCE)
    assert (await ws.thread(thread.id)).title == "Plan a Lisbon trip"
    assert len(names.requests) == 2
    assert "plan a lisbon trip" in names.asked(1)


async def test_a_person_who_names_the_chat_while_the_job_asks_is_counted_kept(
    ws: Workspace, runners: MakeRunner
) -> None:
    seen = Observed()
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    names.release = asyncio.Event()
    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    await started(await runner.send(ws, thread.id, SAYS)).wait()
    await asyncio.wait_for(names.entered.wait(), timeout=PATIENCE)
    await ws.commit(RenameThread(thread_id=thread.id, title="Mine"))
    names.release.set()
    await asyncio.wait_for(settled(thread.id, runner), timeout=PATIENCE)
    assert (await ws.thread(thread.id)).title == "Mine"
    assert seen.outcomes() == {"kept": 1}


async def test_a_name_saved_just_before_the_deadline_is_counted_named(
    ws: Workspace, runners: MakeRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    deadline = Deadline(monkeypatch)
    seen = Observed()
    thread = await _chat(ws)
    saved: dict[str, bool] = {"yes": False}
    hung = asyncio.Event()
    commit, read = Workspace.commit, Workspace.thread

    async def committing(self: Workspace, command: Any, **options: Any) -> Any:
        result = await commit(self, command, **options)
        saved["yes"] = saved["yes"] or isinstance(command, RenameThread)
        return result

    async def reading(self: Workspace, thread_id: str) -> Any:
        if saved["yes"] and not hung.is_set():
            hung.set()
            await asyncio.Event().wait()  # the job's read after its save never returns
        return await read(self, thread_id)

    runner = runners(
        make_agent(Script(say("Done."))),
        model_for=Names("Convert CSV to JSON").lookup,
        naming=Naming(model="small", deadline=deadline.length),
        **seen.options,
    )
    monkeypatch.setattr(Workspace, "commit", committing)
    monkeypatch.setattr(Workspace, "thread", reading)
    await started(await runner.send(ws, thread.id, SAYS)).wait()
    await asyncio.wait_for(hung.wait(), timeout=PATIENCE)
    deadline.falls()
    await asyncio.wait_for(settled(thread.id, runner), timeout=PATIENCE)
    monkeypatch.undo()
    assert seen.outcomes() == {"named": 1}
    assert (await ws.thread(thread.id)).title == "Convert CSV to JSON"


async def test_a_closed_runner_starts_no_job_and_asks_none_once_more(
    ws: Workspace, runners: MakeRunner
) -> None:
    thread = await _chat(ws)
    names = Names("Convert CSV to JSON")
    runner = runners(
        make_agent(Script(say("Done."))), model_for=names.lookup, naming=Naming(model="small")
    )
    namer = runner._namer
    assert namer is not None
    await runner.aclose()
    namer.start(ws, thread.id, ALICE, SpanContext(0, 0, False))
    assert namer.pending() == [], "a closed namer starts nothing"


async def test_a_hosts_failure_to_set_up_the_naming_model_is_logged_by_its_type_alone(
    ws: Workspace, runners: MakeRunner, caplog: pytest.LogCaptureFixture
) -> None:
    thread = await _chat(ws)

    def broken(_name: str) -> Any:
        raise RuntimeError("no client for key sk-CANARY, asked about my passport")

    runner = runners(
        make_agent(Script(say("Done."))), model_for=broken, naming=Naming(model="small")
    )
    with caplog.at_level(logging.DEBUG, logger="artifactr.agent"):
        await _say(runner, ws, thread)
    [record] = [r for r in caplog.records if "naming model" in r.getMessage()]
    assert record.levelno == logging.WARNING
    assert record.exc_info is None, "no traceback, which holds the text"
    assert "RuntimeError" in record.getMessage()
    assert "CANARY" not in caplog.text
    assert "passport" not in caplog.text
    assert (await ws.thread(thread.id)).title == FIRST_LINE
