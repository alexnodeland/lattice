"""The agent's own tools, named as capabilities for lattice-core's ``Enforced`` (lattice ADR-0050).

``Enforced`` takes every tool an agent runs through lattice's enforcer where it runs, each named
as a capability by a ``{tool: capability}`` map. Each set of tools here, beside its toolset, has
its map. A tool that is also one of artifactr's provider's capabilities, such as ``edit_text``,
is named as it: one capability, one tier, one gate, called as the thread's agent in its run. A
tool that isn't, such as ``ask_user``, is declared with :func:`own_capability` and offered to the
registry by lattice-core's ``OwnTools``.

:func:`thread_caller` and :func:`thread_taint` build what a thread's call starts with.
"""

from collections.abc import Sequence
from typing import Any

from artifactr.agent.session import Session
from artifactr.core import AgentActor, ExternalAgentActor, acting_for
from lattice_core.capabilities import (
    Capability,
    Effect,
    Gate,
    Reversibility,
    RunCaller,
    Tier,
)
from lattice_core.taint import Cause, Clean, Taint, Tainted

__all__ = ["own_capability", "thread_caller", "thread_taint"]

_ANY: dict[str, Any] = {"type": "object"}
"""The input schema of an agent's own tool, which the model is given by pydantic-ai, not here."""


def own_capability(
    name: str,
    description: str,
    *,
    tier: Tier,
    action: str,
    effects: frozenset[Effect] = frozenset(),
    integration: str | None = None,
    reversibility: Reversibility = "none",
) -> Capability:
    """Declare an agent's own tool as a capability: a built-in, version 1.0.0.

    Args:
        name: The capability's name, such as ``artifactr.ask_user``.
        description: What it does, for the person who approves it.
        tier: Its capability tier.
        action: The grantr action that gates it.
        effects: What a call does that taint reads.
        integration: The integration that gates it, if one does.
        reversibility: Whether a call can be undone.
    """
    return Capability(
        name=name,
        version="1.0.0",
        description=description,
        input_schema=_ANY,
        output_schema=None,
        provider="builtin",
        tier=tier,
        effects=effects,
        reversibility=reversibility,
        gate=Gate(integration=integration, action=action),
    )


def thread_caller(
    session: Session[Any], *, rule: str | None = None, client: str | None = None
) -> RunCaller:
    """Return the caller a thread's agent calls as in its run.

    A turn acts for the person whose message started it. An outside client's actor
    (:class:`~artifactr.core.ExternalAgentActor`) that acts for no one names nobody here: its
    ``client_id`` is whatever the application chose for it, a connection's id or a name the
    client gave itself, and nothing in the actor says that a grantr service principal's key was
    verified for it. Such a turn is checked as the agent, which holds nothing, unless the
    application passes ``client``.

    Args:
        session: The run's session.
        rule: The rule that started the turn, if one did: a turn started by a rule's message
            calls as that rule's, whoever it acts for.
        client: The id of the service principal whose own key started the turn, if one did,
            as the application authenticated it (grantr's ``authenticate`` answers it): never
            an id taken from a request or the actor. The run is then checked and audited as that
            principal, so its grants decide each call. It excludes a person the turn acts for
            and a ``rule``: such a call raises.

    Raises:
        ValueError: If ``client`` comes with a person the turn acts for, or with a ``rule``.
    """
    actor = session.workspace.actor
    behalf = acting_for(actor)
    if isinstance(behalf, ExternalAgentActor):
        behalf = behalf.on_behalf_of
    return RunCaller(
        id=session.run_id,
        agent=actor.name if isinstance(actor, AgentActor) else "assistant",
        on_behalf_of=None if behalf is None else behalf.id,
        rule=rule,
        client=client,
    )


def thread_taint(recorded: Sequence[Cause] = ()) -> Taint:
    """Return the taint a thread's turn starts with: its log's, or clean.

    Nothing trims a thread's history yet, so the model has read all of it and its messages hold
    every cause. Once a compaction takes results out of the messages (lattice RFC-0018) it
    records their causes in the log, and these are what the thread is still tainted by.

    Args:
        recorded: The causes the thread's log records for what the model is no longer sent.
    """
    return Tainted(causes=tuple(recorded)) if recorded else Clean()
