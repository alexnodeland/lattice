"""The agent: artifactr's capability, plus tools for working with plans."""

import os
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic_ai import Agent, DeferredToolRequests, FunctionToolset, ModelRetry, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.models import Model

from artifactr import ArtifactWorkspace, Session
from artifactr.agent import describe_outcome, own_capability
from artifactr.litellm import LiteLLMGateway, litellm_model
from docplan.artifacts import Doc, Plan, Status
from lattice_core.capabilities import Capability

DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"

INSTRUCTIONS = """\
You help a small team write a document, then turn it into a plan of work.

- Draft and revise the document (a `doc`) with the team. Keep edits small.
- When the document is settled, create a `plan` that implements it and add its tasks.
- Plans are reviewed: your plan changes become proposals the team accepts or rejects.
- Ask the team when something important is unclear; do not guess.
"""

plan_tools = FunctionToolset[Session[None]]()

ADD_TASK = own_capability(
    "docplan.add_task",
    "Add a task to a plan. A plan's changes are proposals, which change nothing until a person "
    "accepts them.",
    tier="write",
    action="artifactr:edit_artifact",
    reversibility="compensable",
)
SET_TASK_STATUS = own_capability(
    "docplan.set_task_status",
    "Move a task of a plan to todo, doing or done. A plan's changes are proposals, which change "
    "nothing until a person accepts them.",
    tier="write",
    action="artifactr:edit_artifact",
    reversibility="compensable",
)
PLAN_TOOLS: Mapping[str, str] = {
    "add_task": ADD_TASK.name,
    "set_task_status": SET_TASK_STATUS.name,
}
"""Each of the plan tools below, named as the capability it is (lattice ADR-0050).

Both commit an edit of a plan, as ``artifactr.edit_text`` does of a document: a ``write`` the
workspace authorizes as ``artifactr:edit_artifact``, whatever it then becomes. A plan is a
``propose`` kind, so the edit is a proposal a person accepts or rejects; it is ``compensable``,
not ``undoable``, because whether an agent's edit applies directly is the workspace's policy
(``direct_writes``), which an operator may change.

Whoever adds a tool above or below adds it here, and its capability to :data:`PLAN_CAPABILITIES`;
a tool with no name stops the agent's run before its model is asked.
"""
PLAN_CAPABILITIES: tuple[Capability, ...] = (ADD_TASK, SET_TASK_STATUS)
"""The plan tools' capabilities, which no library's provider offers: the agent runs them where
it runs them, and :mod:`docplan.controls` offers them to the registry so that they are checked."""


@plan_tools.tool
async def add_task(
    ctx: RunContext[Session[None]], plan_id: str, title: str, owner: str | None = None
) -> str:
    """Add a task to a plan.

    Args:
        plan_id: The plan to add to.
        title: What needs doing.
        owner: Who should do it, if known.
    """
    plan = await ctx.deps.workspace.get(Plan, plan_id)
    edit = plan.edit(lambda p: p.add_task(title, owner), thread_id=ctx.deps.thread_id)
    return describe_outcome(await ctx.deps.workspace.commit(edit))


@plan_tools.tool
async def set_task_status(
    ctx: RunContext[Session[None]], plan_id: str, task_id: str, status: Status
) -> str:
    """Move a task of a plan to todo, doing or done.

    Args:
        plan_id: The plan the task belongs to.
        task_id: The task, as shown in the plan.
        status: The new status.
    """
    plan = await ctx.deps.workspace.get(Plan, plan_id)
    if task_id not in plan.data.tasks:
        raise ModelRetry(f"{plan_id} has no task {task_id}; the plan lists its task ids.")
    edit = plan.edit(lambda p: p.set_status(task_id, status), thread_id=ctx.deps.thread_id)
    return describe_outcome(await ctx.deps.workspace.commit(edit))


def build_agent(
    model: Model | str | None = None,
    *,
    capabilities: Sequence[AbstractCapability[Session[None]]] = (),
) -> Agent[Session[None], Any]:
    """Build the docplan agent.

    With ``DOCPLAN_LITELLM_URL`` set, the agent calls that LiteLLM proxy's model group
    ``DOCPLAN_LITELLM_MODEL`` (``claude-sonnet`` by default) with the key
    ``DOCPLAN_LITELLM_KEY``, and every request carries docplan's tenant, thread and trace.

    Args:
        model: A pydantic-ai model or model name. Defaults to the LiteLLM proxy, when one is
            configured; otherwise to the ``DOCPLAN_MODEL`` environment variable, then to a
            current Claude model.
        capabilities: More capabilities, such as pydantic-ai's instrumentation.
    """
    extra: list[AbstractCapability[Session[None]]] = list(capabilities)
    if model is None and (proxy := os.environ.get("DOCPLAN_LITELLM_URL")):
        group = os.environ.get("DOCPLAN_LITELLM_MODEL", "claude-sonnet")
        model = litellm_model(group, api_base=proxy, api_key=os.environ.get("DOCPLAN_LITELLM_KEY"))
        extra.append(LiteLLMGateway(tags=["docplan"]))
    return Agent(
        model or os.environ.get("DOCPLAN_MODEL", DEFAULT_MODEL),
        deps_type=Session[None],
        instructions=INSTRUCTIONS,
        output_type=[str, DeferredToolRequests],
        toolsets=[plan_tools],
        capabilities=[ArtifactWorkspace(types=[Doc, Plan], ask=True), *extra],
        defer_model_check=True,
    )
