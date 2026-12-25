"""The controls: every tool the triage agent runs goes through one enforcer (lattice ADR-0050).

The agent keeps its own tools, ``read_events`` and ``emit_event``, which know their run. What is
added is a check around each call, where the tool runs. reflexr names them as the capabilities
they are, ``EVENT_TOOLS``. Before a call runs, the enforcer checks that the capability's
integration is on, that the agent's tier is within its ceiling and that no one has to approve it
first. A tainted run, one a source's or an outside agent's event started, is checked by the
settings' taint rules too.

oncall has no access control, as the demo's authentication is only a name (:mod:`oncall.app`):
everyone is allowed, each integration and setting is its default, and a call that needs a
person's approval is refused, there being nobody to ask; the agent answers in one attempt and
couldn't wait for one. Each call is one line of the ``lattice.calls`` log, never the values of its
arguments. An application with real access control gives ``Enforcer`` grantr's answers in place
of these; the template's ``controls.py`` shows how.

A tool added to the agent without a name stops its run before the model is asked, and
``tests/test_controls.py`` fails.
"""

from typing import Any, Final

from pydantic_ai import RunContext
from uvicorn.config import LOGGING_CONFIG

from lattice_core.agents import Enforced
from lattice_core.approvals import NoCoverage, SettingsPolicy
from lattice_core.capabilities import CallContext, Registry, Scope, Tier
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
from oncall.services import OncallDeps
from reflexr.agent import EVENT_TOOLS, reaction_caller, reaction_taint
from reflexr.commands import ReflexrProvider
from reflexr.workspace import Reaction, Workspaces

AGENT: Final = "triage"
"""The agent's name: the action of its rule (:mod:`oncall.rules`), which its runs call as."""

TOOLS: Final = EVENT_TOOLS
"""Each tool the agent holds, as the capability it is: reflexr's own."""

CEILINGS: Final[dict[str, tuple[Tier, ...]]] = {AGENT: ("read", "write")}
"""The tiers each agent may call, by name: the agent reads the log and publishes an event, and
neither runs code nor reaches outside. An agent this doesn't name holds none."""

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


async def firing_context(ctx: RunContext[Reaction[OncallDeps]]) -> CallContext:
    """Return what a call of the agent's tool carries: its rule's run, and its events' taint."""
    reaction = ctx.deps
    return CallContext(
        scope=Scope(
            tenant_id=reaction.workspace.tenant_id, workspace_id=reaction.workspace.workspace_id
        ),
        caller=reaction_caller(reaction),
        taint=reaction_taint(reaction),
        correlation_id=reaction.run.correlation_id,
        surface="reflexr",
    )


def enforced(workspaces: Workspaces) -> Enforced[Reaction[OncallDeps]]:
    """Return what takes the agent's tools through the enforcer, to give it as a capability.

    Args:
        workspaces: oncall's workspaces, which reflexr's capabilities' calls open.
    """
    settings = SettingsDefaults(KNOWN_SETTINGS)
    enforcer = Enforcer(
        Registry(ReflexrProvider(workspaces)),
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
    return Enforced(enforcer, firing_context, TOOLS, pauses=False)
