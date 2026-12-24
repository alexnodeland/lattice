"""A connected app's call through lattice's enforcer: one person's approval, not two, and the
review of the app's own in it (lattice ADR-0050)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic_ai import Agent, DeferredToolRequests, ModelRetry, RunContext
from pydantic_ai.usage import RunUsage

from artifactr.agent import (
    ARTIFACT_TOOLS,
    ArtifactWorkspace,
    Runner,
    Session,
    thread_caller,
    thread_taint,
)
from artifactr.connect import (
    CALLED,
    CODE_BYTES,
    Connection,
    connected_app_capabilities,
    connected_app_review,
    connected_app_tools,
)
from artifactr.core import Actor, AnswerDeferred, AppEvent, RunPaused
from artifactr.workspace import Access, InMemoryStorage, Workspace, Workspaces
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


@pytest.fixture(autouse=True)
def _token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_TOKEN", "s3cret")


class _Asks:
    """The enforcer's policy: it asks Alice about the tiers it names, or no one."""

    def __init__(self, *tiers: str) -> None:
        self._tiers = tiers

    async def needed(self, capability: Capability, _context: CallContext, /) -> Answerers | None:
        asks = capability.tier in self._tiers
        return Answerers(subjects=frozenset({ALICE.id})) if asks else None


async def _everyone(_tenant: str, _workspace: str | None, _actor: Actor, _access: Access) -> bool:
    return True


class _World:
    """A workspace, an enforcer asking about some tiers, and a runner for an agent behind it."""

    def __init__(self, *tiers: str, connection: Connection | None = None) -> None:
        self.tiers = tiers
        self.granted = True
        self.connection = connection or connected(allow=("execute_code",), secrets=("FAKE_TOKEN",))
        self.switch = Switch({FAKE.key, FAKE.code_key})
        self.store, self.audit = FakeApprovals(clock=lambda: NOW), FakeAudit()

    async def send(self, script: Script, *, used: int = 0) -> tuple[Runner[Any], Workspace, Any]:
        """Start a run of the script's model, with `used` tries at the app already in the hour."""
        ws = await Workspaces(InMemoryStorage(), authorize=_everyone).open(
            "acme", "ws", actor=ALICE
        )
        for _ in range(used):
            await ws.record(AppEvent(name=CALLED, data={"app": "fake", "tool": "execute_code"}))
        thread = await ws.create_thread("Bracket")
        names, capabilities = connected_app_capabilities(FAKE)

        async def authorize(_context: CallContext, _action: str) -> bool:
            return self.granted

        enforcer = Enforcer(
            Registry(OwnTools(*capabilities)),
            integrations=self.switch,
            authorize=authorize,
            ceilings=FixedCeilings(),
            settings=SettingsDefaults(KNOWN_SETTINGS),
            counter=FakeCounter(),
            taint=SettingsTaint(SettingsDefaults(KNOWN_SETTINGS)),
            approvals=_Asks(*self.tiers),
            coverage=NoCoverage(),
            store=self.store,
            audit=self.audit,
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

        agent = Agent[Session[Any], Any](
            script.model,
            deps_type=Session[Any],
            output_type=[str, DeferredToolRequests],
            toolsets=[connected_app_tools(self.connection, integrations=self.switch)],
            capabilities=[
                ArtifactWorkspace(types=[Note]),
                Enforced(
                    enforcer,
                    context,
                    {**ARTIFACT_TOOLS, **names},
                    review=connected_app_review(self.connection, integrations=self.switch),
                ),
            ],
        )
        runner = Runner(agent, app=None, approvals=self.store)
        return runner, ws, started(await runner.send(ws, thread.id, "Make a box"))

    async def pause(self, script: Script, *, used: int = 0) -> tuple[Runner[Any], Workspace, str]:
        """Run until the agent waits for a person, and return the run's id."""
        runner, ws, handle = await self.send(script, used=used)
        assert isinstance((await handle.wait()).output, DeferredToolRequests)
        return runner, ws, handle.run_id

    @staticmethod
    async def approve(runner: Runner[Any], ws: Workspace, run_id: str, call_id: str) -> Any:
        """Approve a call, and return what the resumed run ended with."""
        approved = AnswerDeferred(run_id=run_id, tool_call_id=call_id, approved=True)
        return (await started(await runner.answer(ws, approved)).wait()).output


@pytest.mark.parametrize("enforcer_asks", [True, False])
async def test_code_runs_once_on_one_approval_whichever_of_the_two_asks_it(
    enforcer_asks: bool,
) -> None:
    risky = CODE + "import os\nos.system('ls')\n"
    world = _World(*(("run_code",) if enforcer_asks else ()))
    script = Script(call("fake_execute_code", "c1", code=risky), say("Done."))
    runner, ws, run_id = await world.pause(script, used=2)
    [request] = (await ws.run(run_id)).pending
    assert request.args == {"code": risky}, "the person is shown the code, whoever asks"
    assert request.review["code"] == risky
    assert request.review["findings"] == ["line 3: imports os"], "and what the scan found"
    assert "with your own privileges" in str(request.review["runs"]), "and what it runs as"
    assert request.review["hour"] == (
        "2 of the 30 tries at calls to Fake this workspace may make an hour are used."
    )
    [paused] = [e.event for e in await ws.read() if isinstance(e.event, RunPaused)]
    assert paused.requests[0].review == request.review, "the log holds what was asked"
    assert len(list(world.store.all())) == int(enforcer_asks), "one approval, from whoever asks"
    assert await world.approve(runner, ws, run_id, "c1") == "Done.", "no second approval"
    assert f"ran {len(risky)} characters" in "\n".join(script.answers())
    assert [entry.outcome for entry in world.audit.entries] == ["pending", "called"]
    assert len(list(world.store.all())) == int(enforcer_asks)


@pytest.mark.parametrize(
    ("args", "told"),
    [
        ({}, "give the code to run as 'code'"),
        ({"code": "x" * (CODE_BYTES + 1)}, f"longer than {CODE_BYTES} bytes"),
    ],
)
async def test_arguments_the_review_refuses_go_back_to_the_model_and_nobody_is_left_asked(
    args: dict[str, Any], told: str
) -> None:
    world = _World("run_code")
    script = Script(call("fake_execute_code", "c1", **args), say("Retrying."))
    _, _, handle = await world.send(script)
    assert (await handle.wait()).output == "Retrying."
    assert [approval.state for approval in world.store.all()] == ["withdrawn"]
    assert [entry.outcome for entry in world.audit.entries] == ["pending"]
    assert told in "\n".join(str(m) for m in script.requests[-1])


async def test_a_call_the_enforcer_refuses_is_audited_whatever_its_review_would_say() -> None:
    world = _World("run_code")
    world.granted = False
    script = Script(call("fake_execute_code", "c1"), say("I can't."))
    _, _, handle = await world.send(script)
    assert (await handle.wait()).output == "I can't."
    assert [entry.outcome for entry in world.audit.entries] == ["refused"]
    assert list(world.store.all()) == []


async def test_a_spent_hour_is_refused_to_the_model_and_nobody_is_left_asked() -> None:
    connection = connected(allow=("execute_code",), secrets=("FAKE_TOKEN",), per_hour=1)
    world = _World("run_code", connection=connection)
    script = Script(call("fake_execute_code", "c1", code=CODE), say("Later."))
    _, _, handle = await world.send(script, used=1)
    assert (await handle.wait()).output == "Later."
    assert [approval.state for approval in world.store.all()] == ["withdrawn"]
    assert "has used its 1 tries" in "\n".join(str(m) for m in script.requests[-1])


async def test_an_edit_the_enforcer_asks_about_is_asked_once_and_shows_its_review() -> None:
    world = _World("write")
    script = Script(call("fake_delete_object", "d1", name="Box"), say("Done."))
    runner, ws, run_id = await world.pause(script)
    [request] = (await ws.run(run_id)).pending
    assert request.review["risk"] == "edit"
    assert "can't be undone from here" in str(request.review["runs"])
    assert len(list(world.store.all())) == 1
    assert await world.approve(runner, ws, run_id, "d1") == "Done.", "the toolset doesn't ask again"
    assert "deleted Box" in "\n".join(script.answers())
    assert len(list(world.store.all())) == 1


async def test_an_edit_the_app_wouldnt_ask_about_is_asked_by_the_enforcer_with_no_review() -> None:
    world = _World("write")
    script = Script(call("fake_create_object", "c1", name="Box"), say("Done."))
    runner, ws, run_id = await world.pause(script)
    [request] = (await ws.run(run_id)).pending
    assert request.review == {}
    assert await world.approve(runner, ws, run_id, "c1") == "Done."
    assert "made Box" in "\n".join(script.answers())
    assert len(list(world.store.all())) == 1


async def test_an_edit_that_deletes_is_asked_by_the_app_when_the_enforcer_doesnt() -> None:
    world = _World()
    script = Script(call("fake_delete_object", "d1", name="Box"), say("Done."))
    runner, ws, run_id = await world.pause(script)
    [request] = (await ws.run(run_id)).pending
    assert request.review["risk"] == "edit"
    assert list(world.store.all()) == []
    assert await world.approve(runner, ws, run_id, "d1") == "Done."
    assert "deleted Box" in "\n".join(script.answers())


async def test_the_review_has_nothing_to_say_of_a_call_the_app_doesnt_ask_about() -> None:
    world = _World()
    ws = await Workspaces(InMemoryStorage(), authorize=_everyone).open("acme", "ws", actor=ALICE)
    thread = await ws.create_thread("Bracket")
    session = Session.start(ws, thread.id, app=None, on_behalf_of=ALICE)
    ctx = RunContext(deps=session, model=Script(say(".")).model, usage=RunUsage())
    review = connected_app_review(world.connection, integrations=world.switch)
    for name in (
        "fake_get_objects",  # a read
        "fake_create_object",  # an edit the entry doesn't ask about
        "fake_execute_code_headless",  # a host tool: never offered
        "fake_unvetted",  # a tool no entry names
        "other_get_objects",  # another app's
        "artifactr__edit_text",  # not an app's at all
    ):
        assert await review(ctx, name, {"name": "Box"}) is None, name
    with pytest.raises(ModelRetry, match="plain names"):
        await review(ctx, "fake_create_object", {"properties": {"_x": 1}})
