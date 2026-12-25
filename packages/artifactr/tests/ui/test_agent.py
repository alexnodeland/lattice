"""The agent's tools, run by artifactr's Runner on a scripted model, on every storage."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic_ai import (
    Agent,
    CallDeferred,
    DeferredToolRequests,
    FunctionToolset,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    ToolReturnPart,
)

import artifactr.agent.runner as runner_module
from artifactr.agent import ArtifactWorkspace, Runner, Session
from artifactr.core import (
    AnswerDeferred,
    Applied,
    CreateArtifact,
    EditArtifact,
    InvalidState,
    JsonPatch,
    NotEnabled,
    NotFound,
    RunPaused,
    Thread,
    ToolCalled,
    ToolReturned,
    ValidationFailed,
)
from artifactr.ui import AGENT_TYPES, ASK_FORM, UI_TYPES, App, Dashboard, Form, ui_checks
from artifactr.ui.agent import ui_tools
from artifactr.ui.integrations import DASHBOARDS, FORMS, MINI_APPS
from artifactr.ui.schema import MAX_SCHEMA_BYTES, FormSchema, json_size
from artifactr.workspace import Storage, Workspace, Workspaces
from tests.agent.conftest import ask, in_words
from tests.artifact_types import Note
from tests.ui.model import Script, call, say
from tests.ui.people import ALICE, BOB, agent
from tests.ui.refusals import locs
from tests.ui.toggles import Toggles

SCHEMA = {
    "type": "object",
    "properties": {
        "day": {"type": "string", "format": "date", "title": "Which day"},
        "people": {"type": "integer", "minimum": 1},
    },
    "required": ["day"],
}


@pytest.fixture
async def ws(workspaces: Workspaces) -> Workspace:
    return await workspaces.open("tenant_a", "ws_1", actor=ALICE)


@pytest.fixture
async def thread(ws: Workspace) -> Thread:
    return await ws.create_thread("Lunch")


@pytest.fixture
async def runners(_no_task_left: None) -> AsyncIterator[list[Runner[None]]]:
    """The runners a test makes, each let finish handing its threads over, then closed.

    A run that ends hands its thread over in the background, querying the storage as it does.
    Cancelled mid-query, as `_no_task_left` would cancel it, a PostgreSQL connection is left
    checked out in its transaction: the engine's disposal can't close it, its socket is
    collected unclosed, and dropping the test's schema waits on its locks. So the hand-overs
    end first, and these are closed before `_no_task_left` (which they request) and before the
    storage they use.
    """
    made: list[Runner[None]] = []
    yield made
    for runner in made:
        await runner.drain()
        await runner.aclose()


def _runner(
    runners: list[Runner[None]],
    script: Script,
    toolset: FunctionToolset[Session[Any]] | None = None,
) -> Runner[None]:
    agent = Agent(
        script.model,
        deps_type=Session[None],
        output_type=[str, DeferredToolRequests],
        toolsets=[toolset or ui_tools()],
        capabilities=[ArtifactWorkspace(types=AGENT_TYPES, ask=True)],
    )
    runner = Runner(agent, app=None)
    runners.append(runner)
    return runner


async def _paused(runner: Runner[None], ws: Workspace, thread: Thread) -> str:
    sent = await runner.send(ws, thread.id, "When shall we have lunch?")
    assert sent.run is not None
    assert isinstance((await sent.run.wait()).output, DeferredToolRequests)
    # The ended run hands its thread over in the background, holding the thread as it plans:
    # an answer sent meanwhile finds the thread busy, and the hand-over, not the answer, resumes.
    await runner.drain()
    return sent.run.run_id


# ─── ask_form ─────────────────────────────────────────────────────────────────


async def test_a_form_pauses_the_run_until_its_values_are_sent(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    script = Script(call("ask_form", "f1", title="Lunch", schema=SCHEMA), say("Friday it is."))
    runner = _runner(runners, script)
    run_id = await _paused(runner, ws, thread)
    [request] = (await ws.run(run_id)).pending
    assert (request.tool_name, request.kind) == ("ask_form", "question")
    values = {"day": "2026-10-23", "people": 4}
    resumed = (
        await runner.answer(ws, AnswerDeferred(run_id=run_id, tool_call_id="f1", answer=values))
    ).run
    assert resumed is not None
    assert (await resumed.wait()).output == "Friday it is."
    [returned] = [p for p in script.last_parts(1) if isinstance(p, ToolReturnPart)]
    assert returned.content == values


async def test_values_that_do_not_fit_are_refused_and_the_run_stays_paused(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    runner = _runner(runners, Script(call("ask_form", "f1", title="Lunch", schema=SCHEMA)))
    run_id = await _paused(runner, ws, thread)
    answer = AnswerDeferred(run_id=run_id, tool_call_id="f1", answer={"day": "Friday", "x": 1})
    with pytest.raises(ValidationFailed) as refused:
        await runner.answer(ws, answer)
    assert locs(refused.value) == [["day"], ["x"]]
    with pytest.raises(ValidationFailed):
        await ws.commit(answer.model_copy(update={"answer": "Friday"}))
    run = await ws.run(run_id)
    assert (run.status, run.answers) == ("paused", {})


async def test_a_second_answer_is_refused_as_answered(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    script = Script(call("ask_form", "f1", title="Lunch", schema=SCHEMA), say("Noted."))
    runner = _runner(runners, script)
    run_id = await _paused(runner, ws, thread)
    first = AnswerDeferred(run_id=run_id, tool_call_id="f1", answer={"day": "2026-10-23"})
    resumed = (await runner.answer(ws, first)).run
    assert resumed is not None
    await resumed.wait()
    with pytest.raises(InvalidState):
        await ws.as_actor(BOB).commit(first.model_copy(update={"answer": {"day": "2026-10-24"}}))
    with pytest.raises(InvalidState):
        await ws.as_actor(BOB).commit(first.model_copy(update={"answer": {"day": "not a day"}}))


async def test_an_answer_to_another_tool_or_to_no_request_is_left_to_artifactr(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    script = Script(ask("q1", "Who is coming?"), say("Thanks."))
    runner = _runner(runners, script)
    run_id = await _paused(runner, ws, thread)
    with pytest.raises(NotFound):
        await ws.commit(AnswerDeferred(run_id=run_id, tool_call_id="nope", answer=in_words("Bob")))
    resumed = (
        await runner.answer(
            ws, AnswerDeferred(run_id=run_id, tool_call_id="q1", answer=in_words("Bob"))
        )
    ).run
    assert resumed is not None
    assert (await resumed.wait()).output == "Thanks."


async def test_a_refused_schema_goes_back_to_the_model_before_anything_pauses(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    bad = {"properties": {"secret": {"type": "string", "format": "password", "pattern": "x"}}}
    again = call("ask_form", "f1", title="Log in", schema=bad, ui={"order": ["nope"]})
    script = Script(again, again, again, say("I won't ask for that."))
    runner = _runner(runners, script)
    sent = await runner.send(ws, thread.id, "Ask me for my password")
    assert sent.run is not None
    assert (await sent.run.wait()).output == "I won't ask for that."
    for told in (1, 2, 3):  # and its third refusal in a row doesn't fail the run
        [retry] = [p for p in script.last_parts(told) if isinstance(p, RetryPromptPart)]
        assert "pattern is not in the form subset" in str(retry.content)
    assert [e.event for e in await ws.read() if isinstance(e.event, RunPaused)] == []


async def test_a_32_kb_schema_survives_the_pause_storage_and_resume_unchanged(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    schema = _largest_schema()
    args = {"title": "Everything", "schema": schema, "ui": None}
    script = Script(call("ask_form", "big", **args), say("Got it."))
    runner = _runner(runners, script)
    run_id = await _paused(runner, ws, thread)
    [request] = (await ws.run(run_id)).pending
    assert request.args == args
    [paused] = [e.event for e in await ws.read() if isinstance(e.event, RunPaused)]
    assert paused.requests[0].args == args
    answer = AnswerDeferred(run_id=run_id, tool_call_id="big", answer={"p0": "a"})
    resumed = (await runner.answer(ws, answer)).run
    assert resumed is not None
    await resumed.wait()
    [asked] = [c for c in script.calls(1) if c.tool_name == "ask_form"]
    assert asked.args_as_dict() == args, "the resumed history holds the call as it was made"


def _largest_schema() -> dict[str, Any]:
    """A schema just under the limit as it is stored: 50 properties, with long descriptions."""
    properties = {f"p{i}": {"type": "string", "description": ""} for i in range(50)}
    schema = {
        "type": "object",
        "properties": properties,
        "required": [],
        "additionalProperties": False,
    }
    room = MAX_SCHEMA_BYTES - json_size({"title": "Everything", "schema": schema}) - 1
    for i, prop in enumerate(properties.values()):
        prop["description"] = "é" * (room // 100) + "x" * (room // 50 - 2 * (room // 100))
        if i == 0:
            prop["description"] += "x" * (room % 50)
    stored = FormSchema.model_validate(schema).model_dump(mode="json")
    assert stored == schema
    assert MAX_SCHEMA_BYTES - 100 < json_size(schema) < MAX_SCHEMA_BYTES
    return schema


async def test_a_chat_message_leaves_a_form_open_and_reaches_the_resumed_turn(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    script = Script(call("ask_form", "f1", title="Lunch", schema=SCHEMA), say("Friday, with Bob."))
    runner = _runner(runners, script)
    run_id = await _paused(runner, ws, thread)
    assert (await runner.send(ws, thread.id, "Bob is coming too")).run is None
    assert await runner.recover(ws) == [], "nothing is taken while the form is open"
    run = await ws.run(run_id)
    assert (run.status, run.answers) == ("paused", {})
    answer = AnswerDeferred(run_id=run_id, tool_call_id="f1", answer={"day": "2026-10-23"})
    resumed = (await runner.answer(ws, answer)).run
    assert resumed is not None
    assert (await resumed.wait()).output == "Friday, with Bob."
    texts = [str(part.content) for part in script.last_parts(1)]
    assert any("Bob is coming too" in text for text in texts)
    assert {"day": "2026-10-23"} in [
        part.content for part in script.last_parts(1) if isinstance(part, ToolReturnPart)
    ]


async def test_a_form_asked_past_the_subset_is_refused_as_such(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    unchecked = FunctionToolset[Session[Any]]()

    @unchecked.tool_plain
    async def ask_form(title: str) -> str:
        """A tool of the same name that asks without checking."""
        raise CallDeferred

    runner = _runner(runners, Script(call("ask_form", "f1", title="Lunch")), unchecked)
    run_id = await _paused(runner, ws, thread)
    answer = AnswerDeferred(run_id=run_id, tool_call_id="f1", answer={})
    with pytest.raises(ValidationFailed, match="not one the subset holds") as refused:
        await ws.commit(answer)
    assert locs(refused.value) == [["schema"]]


# ─── forms that take submissions, and dashboards ──────────────────────────────


async def test_create_form_makes_a_form_in_the_thread(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    script = Script(
        call("create_form", "c1", title="Lunch", schema={"anyOf": []}),
        call("create_form", "c2", title="Lunch", schema=SCHEMA, submissions="per_person"),
        say("Posted."),
    )
    runner = _runner(runners, script)
    sent = await runner.send(ws, thread.id, "Make a lunch poll")
    assert sent.run is not None
    await sent.run.wait()
    [retry] = [p for p in script.last_parts(1) if isinstance(p, RetryPromptPart)]
    assert "anyOf is not in the form subset" in str(retry.content)
    [form] = await ws.artifacts(Form)
    assert (form.data.submissions, form.data.form_schema) == (
        "per_person",
        FormSchema.model_validate(SCHEMA),
    )


async def test_a_dashboard_is_shown_and_updated_as_new_versions(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    stat = {"type": "stat", "label": "Open", "value": 3}

    def update(messages: list[ModelMessage]) -> ModelResponse:
        [shown] = [
            part.content
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart) and part.tool_name == "show_dashboard"
        ]
        dashboard_id = str(shown).split()[1]  # "Done: <id> is now at version 1."
        return call("update_dashboard", "d3", id=dashboard_id, panels=[{**stat, "value": 4}])

    script = Script(
        call("show_dashboard", "d1", title="Ops", panels=[{"type": "nope"}]),
        call("show_dashboard", "d2", title="Ops", panels=[stat]),
        update,
        say("Updated."),
    )
    runner = _runner(runners, script)
    sent = await runner.send(ws, thread.id, "Show me the open incidents")
    assert sent.run is not None
    await sent.run.wait()
    [retry] = [p for p in script.last_parts(1) if isinstance(p, RetryPromptPart)]
    assert "panels" in str(retry.content)
    [dashboard] = await ws.artifacts(Dashboard)
    assert dashboard.version == 2
    assert dashboard.data.panels[0].model_dump()["value"] == 4


async def test_every_tools_description_together_stays_small(
    ws: Workspace, thread: Thread, runners: list[Runner[None]]
) -> None:
    """Every request carries them, and a small model on a home computer reads about 50 tokens a
    second, so a tool's schema described twice is a minute of waiting (ADR-0078's amendment)."""
    script = Script(call("create_form", title="Lunch", schema=SCHEMA), say("Asked."))
    capabilities = [ArtifactWorkspace(types=[Note], ask=True)]
    agent = Agent(
        script.model,
        deps_type=Session[None],
        output_type=[str, DeferredToolRequests],
        toolsets=[ui_tools()],
        capabilities=capabilities,
    )
    runner = Runner(agent, app=None)
    runners.append(runner)
    sent = await runner.send(ws, thread.id, "When shall we have lunch?")
    assert sent.run is not None
    assert (await sent.run.wait()).output == "Asked."
    assert [form.kind for form in await ws.artifacts()] == ["form"], "made without being a type"
    sizes = {
        tool.name: len(tool.description or "") + len(json.dumps(tool.parameters_json_schema))
        for tool in script.offered[0]
    }
    assert "create_artifact" in sizes
    assert sum(sizes.values()) <= 12_000, sizes


async def test_the_toolset_offers_what_it_is_asked_for() -> None:
    forms, dashboards = {"ask_form", "create_form"}, {"show_dashboard", "update_dashboard"}
    apps = {"create_app", "read_app", "update_app"}
    assert set(ui_tools().tools) == forms | dashboards | apps
    assert set(ui_tools(forms=False, apps=False).tools) == dashboards
    assert set(ui_tools(dashboards=False, apps=False).tools) == forms
    assert set(ui_tools(forms=False, dashboards=False).tools) == apps


# ─── mini apps ────────────────────────────────────────────────────────────────

DICE = "<button onclick=\"parent.postMessage({jsonrpc: '2.0', method: 'x'}, '*')\">Roll</button>"


async def test_an_app_is_made_and_updated_with_its_state_kept(
    ws: Workspace, runners: list[Runner[None]]
) -> None:
    made = Script(
        call("create_app", "a1", title="Dice", summary="Rolls a die", html='<img src="d.png">'),
        call("create_app", "a2", title="Dice", summary="Rolls a die", html=DICE),
        say("Made."),
    )
    await _run(runners, ws, made)
    [retry] = [p for p in made.last_parts(1) if isinstance(p, RetryPromptPart)]
    assert "can load nothing" in str(retry.content)
    assert "<img src>: d.png" in str(retry.content)
    [app] = await ws.artifacts(App)
    played = JsonPatch(ops=({"op": "replace", "path": "/state", "value": {"rolled": 6}},))
    await ws.commit(EditArtifact(artifact_id=app.id, base_version=1, patch=played))
    updated = Script(
        call("update_app", "a3", id=app.id, html="<img src=//x>"),
        call("update_app", "a4", id=app.id, html=DICE + "<p>Two dice</p>"),
        call("update_app", "a5", id=app.id, html="", summary="None", title="Two dice"),
        say("Updated."),
    )
    await _run(runners, ws, updated)
    [retry] = [p for p in updated.last_parts(1) if isinstance(p, RetryPromptPart)]
    assert "<img src>: //x" in str(retry.content)
    [app] = await ws.artifacts(App)
    assert (app.version, app.data.title, app.data.summary, app.data.html) == (
        4,
        "Two dice",
        "None",
        "",
    )
    assert app.data.state == {"rolled": 6}, "a person's state outlives the agent's changes"
    third = (await ws.revisions(app.id))[2].data
    assert (third["html"], third["title"], third["summary"]) == (
        DICE + "<p>Two dice</p>",
        "Dice",
        "Rolls a die",
    )


async def test_read_artifact_shows_an_app_without_its_html_and_read_app_shows_it(
    ws: Workspace, runners: list[Runner[None]]
) -> None:
    maker = await ws.create_thread("Made here")
    app = App(title="Dice", summary="Rolls a die", html=DICE).to_json()
    made = await ws.as_actor(agent(maker.id)).commit(CreateArtifact(kind=App.kind, data=app))
    assert isinstance(made, Applied)
    script = Script(
        call("read_artifact", "r1", artifact_id=made.artifact_id),
        call("read_app", "r2", id=made.artifact_id),
        say("Read."),
    )
    thread = await _run(runners, ws, script)
    [shown] = [p for p in script.last_parts(1) if isinstance(p, ToolReturnPart)]
    assert shown.content == (
        f"{made.artifact_id} (app, v1)\n\nDice\n\nRolls a die\n\nIts state: {{}}\n\n"
        "Its HTML isn't shown here: read it with read_app to change it."
    )
    [html] = [p for p in script.last_parts(2) if isinstance(p, ToolReturnPart)]
    assert html.content == f"{made.artifact_id} (app, v1)\n\n{DICE}"
    assert (await ws.thread(thread)).focus == (made.artifact_id,), "read, so followed"


async def test_a_call_that_names_an_app_by_its_id_is_recorded_as_about_it(
    ws: Workspace, runners: list[Runner[None]]
) -> None:
    made = call("create_app", "a1", title="Dice", summary="Rolls a die", html=DICE)
    await _run(runners, ws, Script(made, say("Made.")))
    [app] = await ws.artifacts(App)
    await _run(runners, ws, Script(call("read_app", "a2", id=app.id), say("Read.")))
    calls = [e.event for e in await ws.read() if isinstance(e.event, ToolCalled | ToolReturned)]
    assert [c.artifact_id for c in calls if c.tool_name == "read_app"] == [app.id] * 2


def test_an_apps_tool_text_names_its_state_but_never_its_html() -> None:
    app = App(title="Dice", summary="Rolls a die", html=DICE, state={"rolled": 6, "by": "al"})
    assert app.render_for_tool() == (
        'Dice\n\nRolls a die\n\nIts state: {"by": "al", "rolled": 6}\n\n'
        "Its HTML isn't shown here: read it with read_app to change it."
    )
    shown = json.loads(app.render_for_agent())
    assert shown["html"] == DICE, "its instructions, which no guardrail reads, keep it"


async def _run(runners: list[Runner[None]], ws: Workspace, script: Script) -> str:
    """Run a script in a thread of its own, with every integration on, and return the thread's
    id."""
    thread = await ws.create_thread("Apps")
    sent = await _runner(runners, script, ui_tools(integrations=Toggles())).send(
        ws, thread.id, "Make me a dice roller"
    )
    assert sent.run is not None
    await sent.run.wait()
    return thread.id


async def test_apps_are_offered_only_while_mini_apps_are_on(
    ws: Workspace, runners: list[Runner[None]]
) -> None:
    toggles = Toggles(off={"ws_1": {MINI_APPS}})
    script = Script(say("No apps here."), say("Apps now."), say("And by default, none."))
    asked = _runner(runners, script, ui_tools(integrations=toggles))
    for runner in (asked, asked, _runner(runners, script)):
        thread = await ws.create_thread("Apps")
        sent = await runner.send(ws, thread.id, "Make an app")
        assert sent.run is not None
        await sent.run.wait()
        toggles.off.clear()
    apps = {"create_app", "read_app", "update_app"}
    assert [apps <= set(tools) for tools in script.tools] == [False, True, False]
    assert not any("read_app" in tools for tools in (script.tools[0], script.tools[2]))


async def test_a_feature_switched_off_offers_no_tools_and_takes_no_answer(
    storage: Storage, runners: list[Runner[None]]
) -> None:
    toggles = Toggles()
    off = toggles.off.setdefault("ws_1", set())
    workspaces = Workspaces(storage, types=UI_TYPES, checks=ui_checks(integrations=toggles))
    ws = await workspaces.open("tenant_a", "ws_1", actor=ALICE)
    thread = await ws.create_thread("Lunch")
    script = Script(call("ask_form", "f1", title="Lunch", schema=SCHEMA), say("Later."))
    runner = _runner(runners, script, ui_tools(integrations=toggles))
    run_id = await _paused(runner, ws, thread)
    forms, dashboards = {"ask_form", "create_form"}, {"show_dashboard", "update_dashboard"}
    assert forms | dashboards <= set(script.tools[0])
    assert {(t, w) for t, w, _ in toggles.asked} == {("tenant_a", "ws_1")}
    off.add(FORMS)
    answer = AnswerDeferred(run_id=run_id, tool_call_id="f1", answer={"day": "2026-10-23"})
    with pytest.raises(NotEnabled, match="ui:forms is not available in this workspace") as refused:
        await runner.answer(ws, answer)
    assert refused.value.details() == {"integration": "ui:forms"}
    off.symmetric_difference_update({FORMS, DASHBOARDS})
    resumed = (await runner.answer(ws, answer)).run
    assert resumed is not None
    await resumed.wait()
    assert forms <= set(script.tools[1])
    assert dashboards.isdisjoint(script.tools[1]), "a feature that is off is not offered"


def test_the_runner_leaves_open_the_tool_the_forms_ask_with() -> None:
    """The runner names the tool by its own constant, since artifactr.ui is above it."""
    assert runner_module._FORM == ASK_FORM


def test_a_forms_answers_are_people_s_words_a_compaction_never_leaves_out() -> None:
    from artifactr.agent.compaction import PEOPLES_WORDS
    from artifactr.ui import ASK_FORM

    assert ASK_FORM in PEOPLES_WORDS
