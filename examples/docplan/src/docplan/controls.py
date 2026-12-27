"""The controls: every tool the agent runs goes through one enforcer (lattice ADR-0050).

The agent keeps its own tools, which know their thread. What is added is a check around each
call, where the tool runs. Each tool is named as the capability it is: artifactr's tools by its
``ARTIFACT_TOOLS`` (``ask_user`` by ``ASK_USER``) and docplan's plan tools by
:data:`docplan.agent.PLAN_TOOLS`. Before a call runs, the enforcer checks that the capability's
integration is on, that the person the agent acts for may call it, that its tier is within the
agent's ceiling and that no one has to approve it first.

docplan has no access control, as the demo's authentication is only a name (:mod:`docplan.app`):
everyone is allowed, each integration and setting is its default, and a call that needs a person's
approval is refused, there being nobody to ask. Each call is one line of the ``lattice.calls``
log, never the values of its arguments. An application with real access control gives
``Enforcer`` grantr's answers in place of these; the template's ``controls.py`` shows how.

A tool added to the agent without a name stops its run before the model is asked, and
``tests/test_controls.py`` fails.
"""

from collections.abc import Sequence
from typing import Any, Final

from pydantic_ai import RunContext
from uvicorn.config import LOGGING_CONFIG

from artifactr import Session
from artifactr.agent import (
    ARTIFACT_TOOLS,
    ASK_USER,
    SEARCH_CAPABILITIES,
    thread_caller,
    thread_taint,
)
from artifactr.capabilities import ArtifactrProvider
from artifactr.core import Artifact
from artifactr.workspace import Workspaces
from docplan.agent import PLAN_CAPABILITIES, PLAN_TOOLS
from lattice_core.agents import Enforced
from lattice_core.approvals import NoCoverage, SettingsPolicy
from lattice_core.capabilities import CallContext, OwnTools, Registry, Scope, Tier
from lattice_core.enforcement import (
    AgentCeilings,
    Enforcer,
    LoggedCalls,
    NoLimits,
    RefusedApprovals,
    SettingsTaint,
)
from lattice_core.integrations import Defaults
from lattice_core.settings import KNOWN_SETTINGS, SettingsDefaults

AGENT: Final = "docplan"
"""The agent's name: what the runner is given (``agent_name``), and what its runs call as."""

TOOLS: Final = {**ARTIFACT_TOOLS, **PLAN_TOOLS}
"""Each tool the agent holds, as the capability it is."""

CEILINGS: Final[dict[str, tuple[Tier, ...]]] = {AGENT: ("read", "write")}
"""The tiers each agent may call, by name: the agent reads and writes, and neither runs code nor
reaches outside. An agent this doesn't name holds none."""

LOG_CONFIG: Final[dict[str, Any]] = {
    **LOGGING_CONFIG,
    "loggers": {
        **LOGGING_CONFIG["loggers"],
        "lattice.calls": {"handlers": ["default"], "level": "INFO"},
    },
}
"""uvicorn's logging, with each call's line let through and written to stderr.

The line is INFO, and root's level is WARNING: a record is dropped at its logger's effective level
before any handler sees it. The logger also propagates to root's handlers, which is where the
application's logs are exported when telemetry is on. A library doesn't configure logging itself:
the application does.
"""


async def _everyone(_context: CallContext, _action: str, /) -> bool:
    """Allow every call: with no access control there is nobody to ask."""
    return True


async def thread_context(ctx: RunContext[Session[None]]) -> CallContext:
    """Return what a call of the agent's tool carries: its thread's run, as the agent."""
    session = ctx.deps
    workspace = session.workspace
    return CallContext(
        scope=Scope(tenant_id=workspace.tenant_id, workspace_id=workspace.workspace_id),
        caller=thread_caller(session),
        taint=thread_taint(),
        correlation_id=session.run_id,
        surface="artifactr",
    )


def enforced(workspaces: Workspaces, types: Sequence[type[Artifact]]) -> Enforced[Session[None]]:
    """Return what takes the agent's tools through the enforcer, to give it as a capability.

    Args:
        workspaces: docplan's workspaces, which artifactr's capabilities' calls open.
        types: The artifact types docplan keeps.
    """
    settings = SettingsDefaults(KNOWN_SETTINGS)
    enforcer = Enforcer(
        Registry(
            ArtifactrProvider(workspaces, types=types),
            OwnTools(ASK_USER, *SEARCH_CAPABILITIES, *PLAN_CAPABILITIES),
        ),
        integrations=Defaults(),
        authorize=_everyone,
        ceilings=AgentCeilings(CEILINGS),
        settings=settings,
        counter=NoLimits(),
        taint=SettingsTaint(settings),
        approvals=SettingsPolicy(settings),
        coverage=NoCoverage(),
        store=RefusedApprovals(),
        audit=LoggedCalls(),
    )
    return Enforced(enforcer, thread_context, TOOLS)
