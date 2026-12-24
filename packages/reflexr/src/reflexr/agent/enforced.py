"""What a firing's agent calls through lattice's enforcer as (lattice ADR-0050).

:func:`reaction_caller` and :func:`reaction_taint` build, from a
:class:`~reflexr.workspace.Reaction`, the caller and the starting taint of each tool call of
lattice-core's ``Enforced`` capability::

    async def context(ctx: RunContext[Reaction[Deps]]) -> CallContext:
        reaction = ctx.deps
        return CallContext(
            scope=Scope(tenant_id=reaction.workspace.tenant_id, workspace_id=...),
            caller=reaction_caller(reaction),
            taint=reaction_taint(reaction),
            correlation_id=reaction.run.correlation_id,
            surface="reflexr",
        )


    agent = Agent(
        ..., capabilities=[EventContext(emit=[...]), Enforced(enforcer, context, EVENT_TOOLS)]
    )
"""

from collections.abc import Sequence
from typing import Any

from lattice_core.capabilities import RunCaller
from lattice_core.taint import Cause, Clean, Taint, Tainted
from reflexr.core import ExternalAgentActor, SourceActor
from reflexr.workspace import Reaction


def reaction_caller(reaction: Reaction[Any]) -> RunCaller:
    """Return the caller of a firing's tool calls: its run, as its rule's agent.

    The run's id is the caller's, the action's name its agent, and the rule that fired the
    call's ``rule``, which the audit names. A rule's run acts for no person.
    """
    return RunCaller(id=reaction.run.id, agent=reaction.rule.then.action, rule=reaction.rule.name)


def reaction_taint(reaction: Reaction[Any], recorded: Sequence[Cause] = ()) -> Taint:
    """Return the taint a firing starts with: what its events carry, and what is recorded.

    A matched event published by a source or an external agent is untrusted words that anyone
    behind them may have written; one published by a person, an agent of the application or the
    application itself is not. Each such event is a cause, in the order they matched, at the
    time it was appended. ``recorded`` are causes carried from before, such as a run's the log
    remembers: a firing is the run of a rule, which a retry or a resumed graph begins again.
    """
    causes = (
        *recorded,
        *(
            Cause(event=envelope.id, at=envelope.ts)
            for envelope in reaction.events
            if isinstance(envelope.actor, SourceActor | ExternalAgentActor)
        ),
    )
    return Tainted(causes=tuple(dict.fromkeys(causes))) if causes else Clean()
