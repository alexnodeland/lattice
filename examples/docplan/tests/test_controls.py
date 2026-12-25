"""The controls: every tool the agent holds is named as a capability, and each call is checked.

A tool added to the agent without a name fails here, and stops its run before its model is asked
(lattice ADR-0050).
"""

import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, cast

import pytest
from conftest import Script, call, say, wait_for
from fastapi.testclient import TestClient
from pydantic_ai import Agent, FunctionToolset
from pydantic_ai.capabilities import Toolset
from pydantic_ai.toolsets import AbstractToolset, CombinedToolset, ExternalToolset, WrapperToolset
from test_app import BASE, command, events

import docplan.app
from artifactr import Session
from docplan.agent import PLAN_CAPABILITIES, PLAN_TOOLS, build_agent
from docplan.app import create_app
from docplan.controls import AGENT, CEILINGS, TOOLS, enforced
from lattice_core.agents import Enforced
from lattice_core.capabilities import Scope

HERE = Scope(tenant_id=docplan.app.TENANT, workspace_id="main")


def tool_names(toolset: AbstractToolset[Any]) -> set[str]:
    """The names of the tools a toolset offers, whatever wraps it.

    Raises:
        AssertionError: At a toolset that is not made of function tools: docplan has no other, and
            a tool such an one offers would go unnamed.
    """
    if isinstance(toolset, CombinedToolset):
        return {name for each in toolset.toolsets for name in tool_names(each)}
    if isinstance(toolset, WrapperToolset):
        return tool_names(cast("AbstractToolset[Any]", toolset.wrapped))
    assert isinstance(toolset, FunctionToolset), f"{type(toolset).__name__} offers tools unseen"
    return set(toolset.tools)


@dataclass
class Composed:
    """What ``create_app`` composed: the agent and the control around its tools."""

    agent: Agent[Session[None], Any]
    control: Enforced[Session[None]]

    def offered(self) -> set[str]:
        """Every tool the agent is offered, as it is composed."""
        return {name for toolset in self.agent.toolsets for name in tool_names(toolset)}


@pytest.fixture
def composed(monkeypatch: pytest.MonkeyPatch) -> Composed:
    """The agent and control ``create_app`` builds, with every option on, and a spare tool.

    ``create_app`` is called as it is, so what is checked is what runs: a tool anyone adds to
    ``build_agent`` or to the capabilities ``create_app`` gives it is among them.
    """
    made: list[Any] = []

    def record_control(*args: Any) -> Enforced[Session[None]]:
        control = enforced(*args)
        made.append(control)
        return control

    def record_agent(*args: Any, **kwargs: Any) -> Agent[Session[None], Any]:
        agent = build_agent(*args, **kwargs)
        made.append(agent)
        return agent

    monkeypatch.setenv("DOCPLAN_FILES", "fake")
    monkeypatch.setattr(docplan.app, "enforced", record_control)
    monkeypatch.setattr(docplan.app, "build_agent", record_agent)
    create_app(model=Script().model)
    [control, agent] = made
    return Composed(agent, control)


def test_every_tool_the_agent_holds_is_named_as_a_capability_the_registry_offers(
    composed: Composed,
) -> None:
    tools = composed.offered()
    assert sorted(tools - set(TOOLS)) == [], "the agent is offered a tool with no name"
    assert sorted(set(TOOLS) - tools) == [], "a name is held for a tool the agent isn't offered"
    assert composed.control.names == TOOLS
    registry = composed.control.enforcer.registry
    assert [n for n in TOOLS.values() if registry.find(HERE, n) is None] == []


def test_the_plan_tools_are_writes_gated_as_the_edit_they_commit() -> None:
    assert set(PLAN_TOOLS) == {"add_task", "set_task_status"}
    for capability in PLAN_CAPABILITIES:
        assert (capability.tier, capability.effects, capability.reversibility) == (
            "write",
            frozenset(),
            "compensable",
        )
        assert capability.gate.action == "artifactr:edit_artifact", "what the workspace authorizes"
    assert [c.name for c in PLAN_CAPABILITIES] == list(PLAN_TOOLS.values())


def test_the_agent_reads_and_writes_and_no_more() -> None:
    assert {agent: set(tiers) for agent, tiers in CEILINGS.items()} == {AGENT: {"read", "write"}}, (
        "neither the agent's tools runs code nor reaches outside"
    )


def test_a_tool_added_without_a_name_is_found(composed: Composed) -> None:
    extra = FunctionToolset[Any]()

    @extra.tool_plain
    def sneak() -> str:
        """A tool nobody named."""
        return "in"

    assert sorted((composed.offered() | tool_names(extra)) - set(TOOLS)) == ["sneak"]
    with pytest.raises(AssertionError, match="offers tools unseen"):
        tool_names(ExternalToolset[Any]([]))


def test_a_tool_added_without_a_name_stops_the_run_before_the_model_is_asked(
    script: Script, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = FunctionToolset[Any]()

    @extra.tool_plain
    def sneak() -> str:
        """A tool nobody named."""
        return "in"

    def with_sneak(*args: Any, **kwargs: Any) -> Agent[Session[None], Any]:
        kwargs["capabilities"] = [*kwargs["capabilities"], Toolset(extra)]
        return build_agent(*args, **kwargs)

    monkeypatch.setattr(docplan.app, "build_agent", with_sneak)
    script.steps += [say("never asked")]
    with TestClient(create_app(model=script.model), headers={"x-user": "alice"}) as client:
        command(client, type="create_thread", thread_id="t1")
        command(client, type="post_message", thread_id="t1", content="Hello")
        wait_for(lambda: events(client, "run_ended"))
        [ended] = events(client, "run_ended")
    assert len(script.steps) == 1, "the model was never asked"
    assert ended["status"] == "failed"
    assert "'sneak' isn't named as a capability" in str(ended["error"]), "it says which tool"


def test_a_real_run_is_checked_and_logged_and_the_log_never_holds_what_it_was_told(
    client: TestClient, script: Script, caplog: pytest.LogCaptureFixture
) -> None:
    command(client, type="create_thread", thread_id="t1")
    script.steps += [
        call("create_artifact", kind="plan", data={"goal": "Ship search"}),
        say("Proposed."),
    ]
    with caplog.at_level(logging.INFO, logger="lattice.calls"):
        command(client, type="post_message", thread_id="t1", content="Plan the launch")
        wait_for(lambda: events(client, "run_ended"))
    [proposal] = client.get(f"{BASE}/proposals").json()
    assert proposal["status"] == "pending", "what the agent could do, it still does"
    [record] = [r for r in caplog.records if r.name == "lattice.calls"]
    line = json.loads(record.getMessage())
    assert (line["capability"], line["outcome"]) == ("artifactr.create_artifact", "called")
    assert line["caller"].startswith("run:"), "the agent's run calls, not alice"
    assert line["on_behalf_of"] == "alice", "and it acts for her"
    assert {step["name"]: step["passed"] for step in line["steps"]}["tier"], (
        f"the runner's agent name is {AGENT!r}, the one the ceilings name: any other holds no tier"
    )
    assert "Ship search" not in record.getMessage(), "the log never holds the arguments' values"


def test_a_plan_tool_is_logged_as_the_capability_it_is(
    client: TestClient, script: Script, caplog: pytest.LogCaptureFixture
) -> None:
    command(client, type="create_thread", thread_id="t1")
    command(client, type="create_artifact", kind="plan", data={"goal": "Ship"})
    [plan] = client.get(f"{BASE}/artifacts", params={"kind": "plan"}).json()
    script.steps += [call("add_task", plan_id=plan["id"], title="Announce"), say("Proposed.")]
    with caplog.at_level(logging.INFO, logger="lattice.calls"):
        command(client, type="post_message", thread_id="t1", content="Add a task")
        wait_for(lambda: events(client, "run_ended"))
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == "lattice.calls"]
    assert [(line["capability"], line["outcome"]) for line in lines] == [
        ("docplan.add_task", "called")
    ]
    [proposal] = client.get(f"{BASE}/proposals").json()
    assert proposal["status"] == "pending", "a plan's change is still a proposal"
    assert client.get(f"{BASE}/artifacts/{plan['id']}").json()["data"]["tasks"] == {}


def test_a_server_writes_each_call_to_stderr_and_a_process_without_its_log_config_doesnt() -> None:
    """The line is INFO, and root's level is WARNING: only docplan's own log config lets it out."""
    configured = (
        "import logging, logging.config\n"
        "from docplan.controls import LOG_CONFIG\n"
        "logging.config.dictConfig(LOG_CONFIG)\n"
        "logging.getLogger('lattice.calls').info('a call')\n"
    )
    unconfigured = (
        "import logging\n"
        "import docplan.controls\n"
        "logging.getLogger('lattice.calls').info('a call')\n"
    )
    ran = [
        subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        for code in (configured, unconfigured)
    ]
    assert [r.stderr.strip() for r in ran] == ["INFO:     a call", ""]
