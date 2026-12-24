"""The controls: every tool the triage agent holds is named as a capability, each call checked.

A tool added to the agent without a name fails here, and stops its run before its model is asked
(lattice ADR-0050).
"""

import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, cast

import httpx
import pytest
from conftest import BASE, FakeClock, Script, publish, triage
from mcp import Client
from pydantic_ai import Agent, FunctionToolset
from pydantic_ai.capabilities import Toolset
from pydantic_ai.toolsets import AbstractToolset, CombinedToolset, ExternalToolset, WrapperToolset

from lattice_core.agents import Enforced
from lattice_core.capabilities import Scope
from oncall import actions
from oncall.app import TENANT, Oncall
from oncall.controls import AGENT, CEILINGS, TOOLS
from oncall.rules import triage_rule
from oncall.triage import TriageVerdict, triage_action
from reflexr.agent import AgentAction
from reflexr.workspace import Reaction

HERE = Scope(tenant_id=TENANT, workspace_id="prod")


def tool_names(toolset: AbstractToolset[Any]) -> set[str]:
    """The names of the tools a toolset offers, whatever wraps it.

    Raises:
        AssertionError: At a toolset that is not made of function tools: oncall has no other, and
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
    """What ``Oncall`` composed: the triage agent, and the control around its tools."""

    agent: Agent[Reaction[Any], TriageVerdict]
    control: Enforced[Reaction[Any]]

    def offered(self) -> set[str]:
        """Every tool the agent is offered, as it is composed."""
        return {name for toolset in self.agent.toolsets for name in tool_names(toolset)}


def lines(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    """Each call the application logged, as the log line says it."""
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "lattice.calls"]


@pytest.fixture
def composed(script: Script, monkeypatch: pytest.MonkeyPatch) -> Composed:
    """The agent and control ``Oncall`` builds, as they are.

    ``Oncall`` is built as it is, so what is checked is what runs: a tool anyone adds to the
    triage agent, or to the capabilities ``Oncall`` gives it, is among them.
    """
    made: list[Any] = []

    def record(*args: Any, **kwargs: Any) -> AgentAction[Any, TriageVerdict]:
        action = triage_action(*args, **kwargs)
        made.append(action.agent)
        made.extend(c for c in kwargs["capabilities"] if isinstance(c, Enforced))
        return action

    monkeypatch.setattr(actions, "triage_action", record)
    Oncall(model=script.model)
    [agent, control] = made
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
    assert composed.control.pauses is False, "a rule's run answers in one attempt: it can't wait"


def test_the_agent_reads_and_writes_and_no_more() -> None:
    assert {agent: set(tiers) for agent, tiers in CEILINGS.items()} == {AGENT: {"read", "write"}}, (
        "neither tool runs code nor reaches outside"
    )
    assert triage_rule.then.action == AGENT, "the name its runs call as is its rule's action"


def test_a_tool_added_without_a_name_is_found(composed: Composed) -> None:
    extra = FunctionToolset[Any]()

    @extra.tool_plain
    def sneak() -> str:
        """A tool nobody named."""
        return "in"

    assert sorted((composed.offered() | tool_names(extra)) - set(TOOLS)) == ["sneak"]
    with pytest.raises(AssertionError, match="offers tools unseen"):
        tool_names(ExternalToolset[Any]([]))


async def test_a_tool_added_without_a_name_stops_the_run_before_the_model_is_asked(
    script: Script, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = FunctionToolset[Any]()

    @extra.tool_plain
    def sneak() -> str:
        """A tool nobody named."""
        return "in"

    def with_sneak(*args: Any, **kwargs: Any) -> AgentAction[Any, TriageVerdict]:
        kwargs["capabilities"] = [*kwargs["capabilities"], Toolset(extra)]
        return triage_action(*args, **kwargs)

    monkeypatch.setattr(actions, "triage_action", with_sneak)
    unnamed = Oncall(model=script.model, clock=clock)
    transport = httpx.ASGITransport(app=unnamed.app(serve=False))
    script.steps += triage()
    async with httpx.AsyncClient(
        transport=transport, base_url="http://oncall", headers={"x-user": "alice"}
    ) as http:
        for n in range(3):
            await publish(
                http, type="oncall:alert.fired", service="api", severity=8, message=f"5xx {n}"
            )
        await unnamed.reactor.settle()
        triaged = [
            run for run in (await http.get(f"{BASE}/runs")).json() if "triage" in run["rule"]
        ]
    assert len(script.requests) == 0, "the model was never asked"
    assert [run["status"] for run in triaged] != ["succeeded"]
    assert "'sneak' isn't named as a capability" in json.dumps(triaged)


async def test_a_real_run_is_checked_and_logged_and_the_log_never_holds_what_it_was_told(
    client: httpx.AsyncClient,
    oncall: Oncall,
    script: Script,
    caplog: pytest.LogCaptureFixture,
) -> None:
    script.steps += triage(summary="api is on fire")
    with caplog.at_level(logging.INFO, logger="lattice.calls"):
        for n in range(3):
            await publish(
                client, type="oncall:alert.fired", service="api", severity=8, message=f"5xx {n}"
            )
        await oncall.reactor.settle()
    incidents = (
        await client.get(f"{BASE}/events", params={"type": ["oncall:incident.opened"]})
    ).json()
    assert [e["event"]["summary"] for e in incidents] == ["api is on fire"], "it still opens it"
    read, opened = lines(caplog)
    assert [(c["capability"], c["outcome"]) for c in (read, opened)] == [
        ("reflexr.read_events", "called"),
        ("reflexr.publish_event", "called"),
    ]
    for line in (read, opened):
        assert {step["name"]: step["note"] for step in line["steps"]}["mark"] == "clean", (
            "a person's alerts don't taint the run"
        )
        assert line["caller"].startswith("run:"), "the run calls, as the rule's agent"
        assert line["rule"] == "oncall:triage"
        assert line["on_behalf_of"] is None, "a rule's run acts for no person"
        assert {step["name"]: step["passed"] for step in line["steps"]}["tier"], (
            f"the agent's name is {AGENT!r}, the one the ceilings name: any other holds no tier"
        )
    assert "api is on fire" not in caplog.text, "the log never holds the arguments' values"


async def test_alerts_an_outside_agent_published_taint_the_run_and_it_still_opens_the_incident(
    server: str,
    oncall: Oncall,
    script: Script,
    caplog: pytest.LogCaptureFixture,
) -> None:
    script.steps += triage()
    with caplog.at_level(logging.INFO, logger="lattice.calls"):
        async with Client(f"{server}/mcp/") as mcp:
            for n in range(3):
                result = await mcp.call_tool(
                    "publish_event",
                    {
                        "workspace_id": "prod",
                        "event": {
                            "type": "oncall:alert.fired",
                            "service": "api",
                            "severity": 8,
                            "message": f"5xx {n}",
                        },
                    },
                )
                assert not result.is_error
        await oncall.reactor.settle()
    [read, opened] = lines(caplog)
    assert (read["outcome"], opened["outcome"]) == ("called", "called")
    marks = [
        {step["name"]: step["note"] for step in line["steps"]}["mark"] for line in (read, opened)
    ]
    assert marks == ["tainted", "tainted"], "the run's events were an outside agent's"
    assert opened["steps"][4] == {"name": "taint", "passed": True, "note": "allow"}


def test_a_server_writes_each_call_to_stderr_and_a_process_without_its_log_config_doesnt() -> None:
    """The line is INFO, and root's level is WARNING: only oncall's own log config lets it out."""
    configured = (
        "import logging, logging.config\n"
        "from oncall.controls import LOG_CONFIG\n"
        "logging.config.dictConfig(LOG_CONFIG)\n"
        "logging.getLogger('lattice.calls').info('a call')\n"
    )
    unconfigured = (
        "import logging\n"
        "import oncall.controls\n"
        "logging.getLogger('lattice.calls').info('a call')\n"
    )
    ran = [
        subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        for code in (configured, unconfigured)
    ]
    assert [r.stderr.strip() for r in ran] == ["INFO:     a call", ""]
