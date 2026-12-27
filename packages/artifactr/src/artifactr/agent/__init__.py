"""artifactr's integration with pydantic-ai.

Give an agent the :class:`ArtifactWorkspace` capability and ``deps_type=Session[...]``, then run
it in threads with a :class:`Runner`::

    agent = Agent(
        "anthropic:claude-sonnet-5-5",
        deps_type=Session[None],
        capabilities=[ArtifactWorkspace(types=[Doc, Plan])],
    )
    runner = Runner(agent, app=None)
    await runner.send(workspace, thread_id, "Draft a launch plan")
"""

from artifactr.agent.capability import ArtifactWorkspace, RunFailure
from artifactr.agent.compaction import cleared
from artifactr.agent.enforced import own_capability, thread_caller, thread_taint
from artifactr.agent.live import (
    ArtifactDraft,
    FanoutChannel,
    LiveChannel,
    NullChannel,
    StepUsed,
    forward_live,
    to_live,
)
from artifactr.agent.liveness import Liveness, ModelStalled, ToolStalled
from artifactr.agent.models import Respond, function_model
from artifactr.agent.naming import NO_NAME, Naming, name_from
from artifactr.agent.results import CommandKey, CommandResults, InMemoryCommandResults
from artifactr.agent.runner import (
    USE_MODEL,
    EndedTurn,
    ModelFor,
    RunHandle,
    Runner,
    Sent,
    TurnContext,
    TurnEvaluator,
    TurnOutcome,
)
from artifactr.agent.session import Session, Trigger, last_seen, load_history
from artifactr.agent.tools import (
    ARTIFACT_ARGUMENT,
    ARTIFACT_TOOLS,
    ASK_USER,
    SEARCH_CAPABILITIES,
    artifact_text,
    artifact_tools,
    describe_outcome,
    follow,
    list_artifacts_text,
    submit,
)
from artifactr.agent.turn_limit import DEFAULT_REQUESTS, TurnLimits, TurnRequestsReached
from lattice_core.models import is_local_model

__all__ = [
    "ARTIFACT_ARGUMENT",
    "ARTIFACT_TOOLS",
    "ASK_USER",
    "DEFAULT_REQUESTS",
    "NO_NAME",
    "SEARCH_CAPABILITIES",
    "USE_MODEL",
    "ArtifactDraft",
    "ArtifactWorkspace",
    "CommandKey",
    "CommandResults",
    "EndedTurn",
    "FanoutChannel",
    "InMemoryCommandResults",
    "LiveChannel",
    "Liveness",
    "ModelFor",
    "ModelStalled",
    "Naming",
    "NullChannel",
    "Respond",
    "RunFailure",
    "RunHandle",
    "Runner",
    "Sent",
    "Session",
    "StepUsed",
    "ToolStalled",
    "Trigger",
    "TurnContext",
    "TurnEvaluator",
    "TurnLimits",
    "TurnOutcome",
    "TurnRequestsReached",
    "artifact_text",
    "artifact_tools",
    "cleared",
    "describe_outcome",
    "follow",
    "forward_live",
    "function_model",
    "is_local_model",
    "last_seen",
    "list_artifacts_text",
    "load_history",
    "name_from",
    "own_capability",
    "submit",
    "thread_caller",
    "thread_taint",
    "to_live",
]
