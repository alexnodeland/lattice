"""The chat agent drafts rules: a tool that checks a draft, previews it, and proposes it."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Annotated, Any, Final, override

from pydantic import BeforeValidator
from pydantic_ai import FunctionToolset, ModelRetry, RunContext
from pydantic_ai.capabilities import AbstractCapability

import artifactr
import artifactr.core as a
import reflexr
import reflexr.workspace
from artifactr.agent import Session, describe_outcome, own_capability, submit
from lattice_core.capabilities import Capability
from reflexr import Event, Rule
from reflexr.core import StoredRules
from relayr.rules.drafts import RuleDraft, check_draft
from relayr.rules.preview import preview

INSTRUCTIONS = (
    "When a person asks for something to happen whenever something else does, draft a rule "
    "with `draft_rule`. It checks the rule and proposes it; it goes live once a person accepts "
    "it. To change a rule, draft it again with its artifact's id."
)


DRAFT_RULE_TOOLS: Final = {"draft_rule": "relayr.draft_rule"}
"""The capability of the tool `RuleDrafting` gives, for lattice-core's ``Enforced``."""

DRAFT_RULE: Final[Capability] = own_capability(
    "relayr.draft_rule",
    "Check a rule, preview it on the workspace's log, and propose it for a person to accept.",
    tier="write",
    action="artifactr:propose_change",
    effects=frozenset({"reads_private"}),
    reversibility="undoable",
)
"""The capability :data:`DRAFT_RULE_TOOLS` names, for ``OwnTools``.

A write only as a proposal that does nothing until a person accepts it, which reads the log as
the person the turn acts for."""


@dataclass
class RuleDrafting(AbstractCapability[Session[Any]]):
    """Give the chat agent `draft_rule`, which checks a rule, previews it, and proposes it.

    The preview reads reflexr's log as the person the turn acts for, so it counts only what they
    may read.

    Args:
        automation: reflexr's workspaces, whose log the preview replays, and whose stored rules'
            configuration a draft is checked against.
        events: The event types those workspaces accept, by name.
        window: How far back the preview looks.
        retries: How many times the model may call `draft_rule` again after a refusal, its
            arguments' or the draft's, in a run: a rule is a large schema to fill, and the
            refusal says what to change.

    Raises:
        ValueError: If ``automation`` has no stored rules.
    """

    automation: reflexr.workspace.Workspaces
    events: Mapping[str, type[Event]]
    window: timedelta = timedelta(days=7)
    retries: int = 3
    _stored_rules: StoredRules = field(init=False, repr=False)
    _toolset: FunctionToolset[Session[Any]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.automation.stored_rules is None:
            raise ValueError("the reflexr workspaces have no stored rules to draft")
        self._stored_rules = self.automation.stored_rules
        self._toolset = self._tools()

    @override
    def get_toolset(self) -> FunctionToolset[Session[Any]]:
        """Return `draft_rule`."""
        return self._toolset

    @override
    def get_instructions(self) -> str:
        """Return when to draft a rule."""
        return INSTRUCTIONS

    def _tools(self) -> FunctionToolset[Session[Any]]:
        toolset = FunctionToolset[Session[Any]](max_retries=self.retries)

        # The tool annotates its context as RunContext[...] literally: pydantic-ai detects
        # context-taking tools by that annotation.
        @toolset.tool
        async def draft_rule(
            ctx: RunContext[Session[Any]],
            rule: Annotated[Rule, BeforeValidator(_decoded)],
            rationale: str,
            artifact_id: str | None = None,
        ) -> str:
            """Propose a rule, or a change to one, for a person to accept.

            Args:
                rule: The rule, in one of the namespaces stored rules may use.
                rationale: Why, in the person's words.
                artifact_id: The `rule` artifact to change, if this changes a drafted rule.
            """
            problems = check_draft(rule, events=self.events, stored_rules=self._stored_rules)
            if problems:
                raise ModelRetry("The rule can't be installed: " + "; ".join(problems))
            person = _person(ctx.deps.on_behalf_of)
            workspace = ctx.deps.workspace
            change = await _change(workspace, rule, artifact_id, ctx.deps.thread_id)
            fired = await self._preview(workspace, rule, person)
            outcome = await submit(
                workspace, change, propose=True, rationale=f"{rationale}\n\n{fired}"
            )
            return describe_outcome(outcome)

        return toolset

    async def _preview(
        self, workspace: artifactr.Workspace, rule: Rule, person: reflexr.UserActor
    ) -> str:
        """What the preview found, for the proposal's rationale."""
        replayed = await self.automation.open(
            workspace.tenant_id, workspace.workspace_id, actor=person
        )
        since = self.automation.clock() - self.window
        previewed = await preview(replayed, rule, since=since)
        times = "1 time" if previewed.firings == 1 else f"{previewed.firings} times"
        seen = "" if previewed.complete else ", among the newest events"
        return f"It would have fired {times} since {since:%Y-%m-%d}{seen}."


def _decoded(rule: object) -> object:
    """A rule as the object it encodes, where a model sent it as a string of JSON.

    Some models, GLM among them, send a nested object as a string. The schema they are shown
    stays an object's.
    """
    if isinstance(rule, str):
        try:
            return json.loads(rule)
        except (json.JSONDecodeError, RecursionError):
            return rule  # refused as what it is: not an object
    return rule


def _person(acting_for: a.UserActor | a.ExternalAgentActor | None) -> reflexr.UserActor:
    """The person a turn acts for, as reflexr names them, directly or through their client."""
    if isinstance(acting_for, a.ExternalAgentActor):
        acting_for = acting_for.on_behalf_of
    if acting_for is None:
        raise ModelRetry("Only a person can ask for a rule; this turn acts for no one.")
    return reflexr.UserActor(id=acting_for.id, name=acting_for.name)


async def _change(
    workspace: artifactr.Workspace,
    rule: Rule,
    artifact_id: str | None,
    thread_id: a.ThreadId,
) -> a.CreateArtifact | a.EditArtifact:
    """A new `rule` artifact, or an edit of the one named."""
    if artifact_id is None:
        return a.create_artifact(RuleDraft(rule=rule), thread_id=thread_id)
    try:
        current = await workspace.get(RuleDraft, artifact_id)
    except a.NotFound as missing:
        raise ModelRetry(str(missing)) from missing
    if current.data.rule.name != rule.name:
        raise ModelRetry(
            f"A rule's name can't change: keep {current.data.rule.name}, or draft a new rule."
        )
    return current.edit(_with(rule), thread_id=thread_id)


def _with(rule: Rule) -> Callable[[RuleDraft], None]:
    def change(draft: RuleDraft) -> None:
        draft.rule = rule

    return change
