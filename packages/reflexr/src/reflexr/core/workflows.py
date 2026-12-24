"""Workflows: what a run does, as typed, serializable data.

A workflow is a named, ordered list of steps with a budget and a timeout, in the shape of
lattice RFC-0012. Like a rule it is data, so it can be listed, stored, diffed, checked and
drafted by an agent; its JSON Schema is ``schemas/reflexr.workflows.v1.json``. This is the 0.3.0
contract, whose one step kind is the agent task. Each later kind is a minor version of it
(reflexr ADR-0070).

Data moves between steps by **reference**: a dotted path into the run document, which is a JSON
object holding the run's ``inputs``, the ``trigger`` that started it, its own ``run`` and each
finished step under ``steps``. Fields that take only references hold a path as a plain string
(:data:`Ref`). Fields that take values hold a literal, unless the value is exactly
``{"ref": "<path>"}`` (:class:`RefValue`), so a reference is never mistaken for a literal. Data
never enters a task's instructions: it reaches the agent through ``with`` alone.

:func:`check_workflow` lists everything wrong with a workflow against a :class:`Catalog` of what
exists, so an agent that drafts one gets every problem at once. ``reflexr.core.evaluation.holds``
evaluates a condition over the run document.
"""

from collections.abc import Collection, Iterator
from datetime import timedelta
from typing import Annotated, Final, Literal, Protocol, assert_never

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from reflexr.core.conditions import FIELD_PATH, WhereFilter
from reflexr.core.errors import Problem
from reflexr.core.events import EventName
from reflexr.core.rules import RetryPolicy
from reflexr.core.tagged import tag_required

WORKFLOW_NAME: Final = r"^[a-z][a-z0-9_]*:[a-z0-9][a-z0-9._-]*$"
"""A qualified workflow name, as a rule's: a namespace, a ``:`` and a name, as ``ops:incident``."""

type WorkflowName = Annotated[str, Field(pattern=WORKFLOW_NAME, max_length=100)]
type StepId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
"""A step's id: unique in its workflow, and what ``steps.<id>`` refers to."""

type Ref = Annotated[str, Field(pattern=FIELD_PATH)]
"""A reference: a dotted path into the run document, such as ``steps.triage.output.service``."""

type JsonSchema = dict[str, JsonValue]
"""A JSON Schema, as plain JSON."""

ROOTS: Final = ("inputs", "trigger", "steps", "run")
"""What a reference may start with. ``item``, ``index`` and ``iteration`` belong to the control
steps, which a later version adds."""

_CAPABILITY: Final = r"^[a-z][a-z0-9_-]*(\.[A-Za-z0-9_-]+)+$"


class _Model(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", populate_by_name=True, serialize_by_alias=True
    )


class _Tagged(_Model):
    model_config = ConfigDict(json_schema_extra=tag_required)


# ─── conditions over the run document ────────────────────────────────────────


class AllCondition(_Tagged):
    """Holds if every condition in ``of`` holds."""

    kind: Literal["all"] = "all"
    of: tuple["WorkflowCondition", ...] = Field(min_length=1)


class AnyCondition(_Tagged):
    """Holds if at least one condition in ``of`` holds."""

    kind: Literal["any"] = "any"
    of: tuple["WorkflowCondition", ...] = Field(min_length=1)


class NotCondition(_Tagged):
    """Holds if ``filter`` does not."""

    kind: Literal["not"] = "not"
    filter: "WorkflowCondition"


type WorkflowCondition = Annotated[
    WhereFilter | AllCondition | AnyCondition | NotCondition, Field(discriminator="kind")
]
"""A condition over the run document: a rule's ``where``, ``all``, ``any`` and ``not``, in the
same JSON, evaluated by ``reflexr.core.evaluation.holds``. A rule's ``on`` and ``predicate`` are
not here: only an event filter needs the first, and the second is Python, not data. In a step's
``when``, a ``where``'s ``field`` and ``to_field`` are references."""


class RefValue(_Model):
    """A value that is a reference: exactly ``{"ref": "<path>"}``."""

    ref: Ref


def value_refs(value: JsonValue) -> Iterator[str]:
    """Yield each reference in a field that takes values, in order.

    A reference is an object whose one key is ``ref``, holding a path. Any other string is a
    string, ``"steps.fix.output.change_request"`` included. An object whose one key is
    ``literal`` is passed as what it holds, and nothing inside it is a reference, so a value that
    is itself ``{"ref": ...}`` can be given.
    """
    if isinstance(value, dict):
        if value.keys() == {"literal"}:
            return
        path = value.get("ref")
        if len(value) == 1 and isinstance(path, str):
            yield path
            return
        for inner in value.values():
            yield from value_refs(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from value_refs(inner)


# ─── the spec ────────────────────────────────────────────────────────────────


class Budget(_Model):
    """What a run, or a step, may spend. A field left None is not limited."""

    tokens: int | None = Field(default=None, ge=1)
    cost_cents: int | None = Field(default=None, ge=1)
    seconds: int | None = Field(default=None, ge=1)
    steps: int | None = Field(default=None, ge=1)
    """Step attempts, across loops and maps."""


class Allowance(_Model):
    """An outbound capability an agent task may call, which narrows its toolset to this.

    A capability the task doesn't declare isn't offered to it, so the allowances are the only
    actions the step can take.
    """

    capability: str = Field(pattern=_CAPABILITY)
    """The capability's name, such as ``relayr.mark_ready``."""

    target: WorkflowCondition | None = None
    """A condition the call's arguments must meet, or None for any arguments. Its fields are
    paths into the arguments, not references."""

    max_calls: int | None = Field(default=None, ge=1)
    """How many calls the step may make, or None for no limit beyond the run's."""


class _Step(_Tagged):
    id: StepId
    title: str | None = None
    """The words of the run's checklist."""

    when: WorkflowCondition | None = None
    """The step is skipped unless this holds."""

    timeout: timedelta | None = None
    retry: RetryPolicy | None = None
    budget: Budget | None = None


class AgentTaskStep(_Step):
    """An agent works on a task and answers with typed output.

    The step's output is ``output``'s object, at ``steps.<id>.output``.
    """

    kind: Literal["agent_task"] = "agent_task"
    agent: str = Field(min_length=1, max_length=100)
    """The agent's handle."""

    task: str = Field(min_length=1)
    """The instructions, literal text from the workflow's author. Nothing is interpolated into
    it."""

    with_: dict[str, Ref] = Field(default_factory=dict, alias="with")
    """The data the agent gets: each name, and the reference whose value it is given. It reaches
    the agent as a typed data part of the prompt, apart from the instructions, with its taint."""

    may: tuple[Allowance, ...] = ()
    """The outbound capabilities the agent may call in this step."""

    output: JsonSchema = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
        }
    )
    """An object schema the agent's answer must satisfy."""


type Step = AgentTaskStep
"""A workflow's step, a union on ``kind`` as more kinds arrive. Only ``agent_task`` so far."""


class Workflow(_Model):
    """A named, ordered list of steps, with what it may spend and how long it may take."""

    name: WorkflowName
    title: str = Field(min_length=1)
    description: str
    inputs: JsonSchema
    """An object schema: what a run is started with, and the form that asks for it."""

    outputs: dict[str, Ref] = Field(default_factory=dict)
    """The run's named outputs, each a reference."""

    steps: tuple[Step, ...] = Field(min_length=1)
    emits: tuple[EventName, ...] = ()
    """The event types the workflow's ``emit`` steps may publish."""

    budget: Budget
    timeout: timedelta = Field(gt=timedelta(0))
    """The whole run, waits included."""

    retry: RetryPolicy = RetryPolicy()
    """How a failed step attempt is retried."""


# ─── static checks ───────────────────────────────────────────────────────────


class Catalog(Protocol):
    """What exists, for :func:`check_workflow` to check a workflow against.

    The workspace layer answers it from the registry of capabilities, the agents the application
    provides and the settings, for the scope the workflow is saved in. It reads no state of its
    own, so a check is a pure function.
    """

    def has_agent(self, handle: str) -> bool:
        """Whether an agent has this handle."""
        ...

    def agent_capabilities(self, handle: str) -> Collection[str]:
        """The names of the capabilities the agent is given: what a ``may`` may name."""
        ...

    def capabilities(self) -> Collection[str]:
        """The names of every capability registered."""
        ...

    def enabled(self, capability: str) -> bool:
        """Whether a registered capability is switched on in the workflow's scope."""
        ...

    def cap(self) -> Budget:
        """The most a run may be budgeted, by the settings: None for a field they don't cap."""
        ...


def check_workflow(workflow: Workflow, catalog: Catalog) -> list[Problem]:
    """Return every problem with a workflow that its schema can't express, in order.

    Each problem's ``type`` is its code, and its ``loc`` the path to the field. The codes are
    ``duplicate_step``; ``unknown_ref`` (a reference that starts with no root, or names a step
    that doesn't exist, or a part of one a step doesn't have); ``forward_ref`` (a step that is
    not before the reference); ``unknown_agent``; ``unknown_capability``; ``not_enabled`` (the
    capability is switched off, or isn't the agent's to call); and ``over_cap``.
    """
    problems: list[Problem] = []
    order = {step.id: at for at, step in enumerate(workflow.steps)}
    seen: set[str] = set()
    for at, step in enumerate(workflow.steps):
        where = ("steps", at)
        if step.id in seen:
            problems.append(
                Problem(f"step {step.id!r} is declared twice", "duplicate_step", (*where, "id"))
            )
        seen.add(step.id)
        problems.extend(_step_problems(step, at, order, catalog))
    for name, ref in workflow.outputs.items():
        problems.extend(_ref_problems(ref, len(workflow.steps), order, ("outputs", name)))
    problems.extend(_budget_problems(workflow.budget, catalog.cap(), ("budget",)))
    return list(dict.fromkeys(problems))


def _step_problems(step: Step, at: int, order: dict[str, int], catalog: Catalog) -> list[Problem]:
    where: tuple[str | int, ...] = ("steps", at)
    problems: list[Problem] = []
    for name, ref in step.with_.items():
        problems.extend(_ref_problems(ref, at, order, (*where, "with", name)))
    if step.when is not None:
        problems.extend(_condition_problems(step.when, at, order, (*where, "when")))
    if step.budget is not None:
        problems.extend(_budget_problems(step.budget, catalog.cap(), (*where, "budget")))
    if not catalog.has_agent(step.agent):
        problems.append(Problem(f"no agent {step.agent!r}", "unknown_agent", (*where, "agent")))
        given: Collection[str] = ()
    else:
        given = catalog.agent_capabilities(step.agent)
    known = catalog.capabilities()
    for index, allowance in enumerate(step.may):
        loc = (*where, "may", index, "capability")
        name = allowance.capability
        if name not in known:
            problems.append(Problem(f"no capability {name!r}", "unknown_capability", loc))
        elif not catalog.enabled(name):
            problems.append(Problem(f"{name} is not enabled", "not_enabled", loc))
        elif catalog.has_agent(step.agent) and name not in given:
            problems.append(
                Problem(
                    f"{name} is not one of agent {step.agent!r}'s capabilities", "not_enabled", loc
                )
            )
    return problems


def _condition_problems(
    condition: WorkflowCondition, at: int, order: dict[str, int], loc: tuple[str | int, ...]
) -> list[Problem]:
    match condition:
        case WhereFilter(field=field, to_field=to_field):
            paths = [("field", field)] + ([("to_field", to_field)] if to_field else [])
            return [
                problem
                for key, path in paths
                for problem in _ref_problems(path, at, order, (*loc, key))
            ]
        case AllCondition(of=of) | AnyCondition(of=of):
            return [
                problem
                for index, inner in enumerate(of)
                for problem in _condition_problems(inner, at, order, (*loc, "of", index))
            ]
        case NotCondition(filter=inner):
            return _condition_problems(inner, at, order, (*loc, "filter"))
        case _:
            assert_never(condition)


def _ref_problems(
    ref: str, at: int, order: dict[str, int], loc: tuple[str | int, ...]
) -> list[Problem]:
    """Problems with a reference made by the step at position ``at`` (the last, for outputs)."""
    root, *rest = ref.split(".")
    if root not in ROOTS:
        return [Problem(f"{ref!r} starts with no root of the run document", "unknown_ref", loc)]
    if root != "steps":
        return []
    if not rest or rest[0] not in order:
        return [Problem(f"{ref!r} names no step", "unknown_ref", loc)]
    if len(rest) < 2 or rest[1] not in ("output", "status"):
        return [Problem(f"{ref!r} is neither a step's output nor its status", "unknown_ref", loc)]
    if order[rest[0]] >= at:
        return [Problem(f"{ref!r} is not a step before this one", "forward_ref", loc)]
    return []


def _budget_problems(budget: Budget, cap: Budget, loc: tuple[str | int, ...]) -> list[Problem]:
    problems: list[Problem] = []
    for name in Budget.model_fields:
        asked: int | None = getattr(budget, name)
        most: int | None = getattr(cap, name)
        if asked is not None and most is not None and asked > most:
            where = (*loc, name)
            message = f"{'.'.join(map(str, where))} must be at most {most}"
            problems.append(Problem(message, "over_cap", where))
    return problems
