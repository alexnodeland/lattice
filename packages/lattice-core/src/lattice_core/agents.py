"""The agents bridge: capabilities offered to a pydantic-ai agent, each called through the enforcer.

Behind the ``agents`` extra. :func:`toolset` is a pydantic-ai toolset whose tools are the
capabilities the registry offers in a run's scope, rebuilt at each run step, and whose every call
goes through :class:`~lattice_core.enforcement.Enforcer` (lattice RFC-0011)::

    agent = Agent(model, deps_type=Session, toolsets=[toolset(enforcer, context_of, keep_taint)])

- **A tool's name** is the capability's, each ``.`` written ``__``, since model APIs allow only
  letters, digits, ``_`` and ``-``: ``artifactr.edit_text`` is ``artifactr__edit_text``.
- **An approval** pauses the run: a call the enforcer defers raises pydantic-ai's
  ``ApprovalRequired`` with the approval's id in its metadata, under :data:`APPROVAL`. The runner
  resumes it once the approval is answered, with the call approved and that metadata, and the tool
  calls the enforcer again with the id, which it checks.
- **What the agent had read** goes in the same metadata under :data:`READ`, for a call whose taint
  the policy was given: each distinct cause's capability (or event) and when, no content. The
  person asked is told it first, as the approval's own page tells it.
- **A refusal,** and a provider's error, reach the model as pydantic-ai's ``ToolFailed``, with
  the reason; the run goes on.
- **Taint** is the application's to keep between calls: ``context`` builds each call's context,
  its taint included, and ``marked`` is given the taint each call leaves, even one that failed.

:class:`Enforced` is the other way in, for the tools an agent already has (lattice ADR-0050). It
is a capability whose hook surrounds every tool the agent runs, whichever toolset it is from,
and takes each call through the enforcer where it runs, the tool's own work being the enforcer's
``perform``::

    agent = Agent(model, deps_type=Session, capabilities=[Enforced(enforcer, context_of, names)])

- **Each tool is named as a capability,** by ``names``, ``{tool: capability}``. A tool without a
  name stops the run before the model is asked, and so does one the model's provider would run,
  such as its web search, which never reaches the enforcer.
- **Taint is read from the run's messages,** joined with the starting taint ``context`` gives:
  a result from a tool whose capability ``reads_untrusted``, or from a tool it doesn't know or
  the provider ran,
  taints every later call, whether the run is this one, a later turn or a resumed one.
- **A review** (``review=``) is made once the enforcer asks for an approval, so every call its
  checks refuse is refused, and audited, as one without a review. What it returns goes in the
  paused call's metadata under :data:`REVIEW`, beside the approval's id, so that the person asked
  is shown what the application knows of the call. If it raises, such as a retry for arguments it
  can't show, the approval is withdrawn and the model is told.
- **What the tool raises to pydantic-ai reaches it as it was raised:** a retry, a failure, a
  deferral. A deferral isn't audited as a failure. A result of any type reaches the model
  untouched, an image or a ``ToolReturn`` included.
"""

from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from dataclasses import KW_ONLY, dataclass, field
from datetime import datetime
from typing import Any, Final, override

from pydantic import JsonValue, TypeAdapter
from pydantic_ai import (
    ApprovalRequired,
    CallDeferred,
    ModelMessage,
    NativeToolReturnPart,
    RunContext,
    SkipToolExecution,
    Tool,
    ToolCallPart,
    ToolDefinition,
    ToolFailed,
    ToolReturnPart,
)
from pydantic_ai.capabilities import AbstractCapability, CapabilityOrdering
from pydantic_ai.capabilities.abstract import ValidatedToolArgs, WrapToolExecuteHandler
from pydantic_ai.messages import ToolPartKind
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.toolsets import DynamicToolset, FunctionToolset

from lattice_core.capabilities import CallContext, Capability, ToolResult
from lattice_core.enforcement import ApprovalPending, CallFailed, Deferred, Enforcer, Refused
from lattice_core.taint import Cause, Clean, Taint, Tainted

__all__ = [
    "APPROVAL",
    "READ",
    "REVIEW",
    "ContextOf",
    "Enforced",
    "Marked",
    "ReviewOf",
    "tool_name",
    "toolset",
]

APPROVAL: Final = "approval"
"""The key of the approval's id in a deferred call's metadata, given back when it resumes."""

READ: Final = "read"
"""The key of what the agent had read, in a deferred call's metadata, beside the approval's id: for
each distinct cause of the taint the policy was given for the call, the capability's name or the
event's id, and when, and nothing of the content. Absent where the caller was clean."""

type ContextOf[D] = Callable[[RunContext[D]], Awaitable[CallContext]]
"""Builds a call's context from the run's: its scope, its caller, its taint, where it came from."""

type Marked[D] = Callable[[RunContext[D], Taint], Awaitable[None]]
"""Keeps the taint a call left, for the run's next calls and the runs it starts."""


REVIEW: Final = "review"
"""The key of a review in a deferred call's metadata, beside the approval's id: what the person
asked is shown about the call, as the application gave it."""

type ReviewOf[D] = Callable[
    [RunContext[D], str, dict[str, Any]], Awaitable[Mapping[str, Any] | None]
]
"""Reviews a call that needs an approval: given the run's context, the tool's name and its
arguments, it returns what the person asked is shown beside them, or ``None``. It may raise
pydantic-ai's ``ModelRetry`` or ``ToolFailed``, which reach the model, and nobody is asked."""


def _read(pending: ApprovalPending) -> dict[str, object]:
    """What an approval's metadata says the agent had read: nothing, for a clean caller."""
    if not pending.read:
        return {}
    return {READ: [cause.model_dump(mode="json", exclude_none=True) for cause in pending.read]}


def tool_name(capability: str) -> str:
    """Return the tool's name for a capability's: each ``.`` written ``__``."""
    return capability.replace(".", "__")


def toolset[D](enforcer: Enforcer, context: ContextOf[D], marked: Marked[D]) -> DynamicToolset[D]:
    """Return a toolset of the capabilities offered in each run's scope, each through the enforcer.

    Args:
        enforcer: The enforcement path, whose registry offers the capabilities.
        context: Builds each call's context from the run's.
        marked: Keeps the taint each call leaves.

    Raises:
        ValueError: At a run step, if two capabilities offered in its scope have one tool name.
    """

    async def build(ctx: RunContext[D]) -> FunctionToolset[D]:
        scope = (await context(ctx)).scope
        tools: dict[str, Tool[D]] = {}
        for capability in enforcer.registry.capabilities(scope):
            name = tool_name(capability.name)
            if name in tools:
                raise ValueError(f"two capabilities are the tool {name} here")
            tools[name] = _tool(enforcer, capability, context, marked)
        return FunctionToolset(list(tools.values()))

    return DynamicToolset(build)


def _tool[D](
    enforcer: Enforcer, capability: Capability, context: ContextOf[D], marked: Marked[D]
) -> Tool[D]:
    async def call(ctx: RunContext[D], **arguments: Any) -> JsonValue:
        metadata: dict[str, object] = dict(ctx.tool_call_metadata or {})
        given = metadata.get(APPROVAL) if ctx.tool_call_approved else None
        approval = given if isinstance(given, str) else None
        try:
            called = await enforcer.call(
                capability.name, arguments, await context(ctx), approval=approval
            )
        except ApprovalPending as pending:
            raise ApprovalRequired(
                metadata={APPROVAL: pending.approval, **_read(pending)}
            ) from None
        except Refused as refused:
            raise ToolFailed(f"refused: {refused}") from None
        except CallFailed as failed:
            await marked(ctx, failed.taint)
            raise ToolFailed(str(failed)) from failed.error
        await marked(ctx, called.taint)
        return called.result.output

    return Tool.from_schema(
        call,
        name=tool_name(capability.name),
        description=capability.description,
        json_schema=capability.input_schema,
        takes_ctx=True,
    )


_JSON: Final[TypeAdapter[dict[str, Any]]] = TypeAdapter(dict[str, Any])

_TOOL_SEARCH: Final = "tool_search"
"""The one tool a provider may run: it finds the agent's own tools, and reads nothing else."""

_SEARCHED: Final[ToolPartKind] = "tool-search"
"""How pydantic-ai marks a search of the agent's own tools, run by the provider or here."""


def _read_in(messages: Iterable[ModelMessage]) -> Iterator[tuple[str, datetime]]:
    """Each tool the messages hold a result of, a failure or a retry included, and when it came.

    A retry is a result whose outcome says so. pydantic-ai's older part for one is still counted,
    where an application passes it on: it turns those into results only as it loads them.
    """
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolReturnPart | NativeToolReturnPart):
                if part.tool_kind != _SEARCHED:
                    yield part.tool_name, part.timestamp
            elif part.part_kind == "retry-prompt" and part.tool_name:
                yield part.tool_name, part.timestamp


def _unnamed(tool: str) -> ValueError:
    return ValueError(
        f"the tool {tool!r} isn't named as a capability: add {{{tool!r}: '<package>.<tool>'}} "
        "to the names given to Enforced, and a capability of that name to the registry"
    )


@dataclass
class Enforced[D](AbstractCapability[D]):
    """Takes every tool an agent runs through the enforcer, where it runs (lattice ADR-0050).

    It is innermost, so the hooks around it, such as artifactr's, see its pauses and refusals.
    Each call is checked, and audited, as the capability its tool is named as; what the tool
    does, it does as ``perform``. A tool's own errors, retries and deferrals reach pydantic-ai
    as they were raised.

    Args:
        enforcer: The enforcement path, whose registry offers the capabilities the tools are.
        context: Builds each call's context from the run's. Its taint is the run's starting
            taint, to which the results in the run's messages are joined.
        names: The capability each tool is, by the tool's name.
        review: Reviews each call the enforcer asks an approval for: what it returns goes in the
            paused call's metadata, under :data:`REVIEW`, beside the approval's id, for the
            person to see. If it raises, the approval is withdrawn, and a retry or a failure goes
            back to the model.
        pauses: Whether the agent can wait for a person's approval. Where it can't, a call that
            needs one is refused, the approval it asked is withdrawn, and the model is told.
    """

    enforcer: Enforcer
    context: ContextOf[D]
    names: Mapping[str, str]
    _: KW_ONLY
    pauses: bool = True
    review: ReviewOf[D] | None = None
    _outputs: set[str] = field(default_factory=set[str], init=False, repr=False)

    @override
    def get_ordering(self) -> CapabilityOrdering:
        """Return the innermost position: the hooks around it see what it decides."""
        return CapabilityOrdering(position="innermost")

    @override
    async def prepare_tools(
        self, ctx: RunContext[D], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        """Stop the run, before the model is asked, at a tool with no capability's name.

        Raises:
            ValueError: If a tool the agent offers isn't in ``names``.
        """
        for tool in tool_defs:
            if tool.name not in self.names:
                raise _unnamed(tool.name)
        return tool_defs

    @override
    async def prepare_output_tools(
        self, ctx: RunContext[D], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        """Note the agent's output tools, whose results in its messages read nothing."""
        self._outputs.update(tool.name for tool in tool_defs)
        return tool_defs

    @override
    async def before_model_request(
        self, ctx: RunContext[D], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Stop the run, before the model is asked, at a tool its provider would run.

        Such a call is made and answered inside the provider's own response: there is nothing
        to check, to ask approval of or to audit.

        Raises:
            ValueError: If the agent offers one, other than the search of its own tools.
        """
        for tool in request_context.model_request_parameters.native_tools:
            if tool.kind != _TOOL_SEARCH:
                raise ValueError(
                    f"the model's provider would run {tool.kind!r} itself, where the enforcer "
                    "can't check it: give the agent a tool of its own that does this, named as "
                    "a capability"
                )
        return request_context

    @override
    async def wrap_tool_execute(
        self,
        ctx: RunContext[D],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        handler: WrapToolExecuteHandler,
    ) -> Any:
        """Call the tool's capability through the enforcer, with the tool as its ``perform``.

        pydantic-ai's own search of the agent's tools, which it adds for a model with none, runs
        as it is: it finds tools, each of which is checked when it is called.

        Raises:
            ValueError: If the tool isn't in ``names``: one added after they were checked.
        """
        if tool_def.tool_kind == _SEARCHED:
            return await handler(args)
        if (name := self.names.get(call.tool_name)) is None:
            raise _unnamed(call.tool_name)
        built = await self.context(ctx)
        context = built.model_copy(update={"taint": self._taint(ctx, built)})
        metadata: dict[str, object] = dict(ctx.tool_call_metadata or {})
        given = metadata.get(APPROVAL) if ctx.tool_call_approved else None
        approval = given if isinstance(given, str) else None
        arguments = _JSON.dump_python(args, mode="json")
        returned: Any = None

        async def perform() -> ToolResult:
            nonlocal returned
            try:
                returned = await handler(args)
            except (CallDeferred, ApprovalRequired, SkipToolExecution) as deferral:
                raise Deferred(deferral) from None
            return ToolResult()

        try:
            await self.enforcer.call(
                name,
                arguments,
                context,
                approval=approval,
                perform=perform,
            )
        except ApprovalPending as pending:
            if self.pauses:
                shown = await self._reviewed(ctx, call.tool_name, arguments, pending.approval)
                raise ApprovalRequired(
                    metadata={APPROVAL: pending.approval, **_read(pending), **shown}
                ) from None
            await self.enforcer.withdraw(pending.approval, "the agent can't wait for an answer")
            raise ToolFailed(
                "refused: this call needs a person's approval, and this agent can't wait for one"
            ) from None
        except Refused as refused:
            raise ToolFailed(f"refused: {refused}") from None
        except Deferred as deferred:
            raise deferred.error from None
        except CallFailed as failed:
            raise failed.error from None
        return returned

    async def _reviewed(
        self, ctx: RunContext[D], tool: str, arguments: dict[str, Any], approval: str
    ) -> dict[str, Any]:
        """What the person asked is shown of a call, or its approval withdrawn if nothing can be."""
        if self.review is None:
            return {}
        try:
            shown = await self.review(ctx, tool, arguments)
        except Exception:
            await self.enforcer.withdraw(approval, "the call couldn't be shown to a person")
            raise
        return {} if shown is None else {REVIEW: dict(shown)}

    def _taint(self, ctx: RunContext[D], context: CallContext) -> Taint:
        """The starting taint, and the results the run's messages hold from tools that read.

        A result counts by its tool's name, whatever its content now is: one cleared to save room
        still taints. A tool no capability is named for, and that isn't an output tool, taints,
        and so does one the model's provider ran, in a turn before this agent had an enforcer.
        """
        start = context.taint
        causes = list(start.causes) if isinstance(start, Tainted) else []
        read = _read_in(ctx.messages)
        causes.extend(cause for tool, at in read if (cause := self._cause(context, tool, at)))
        distinct = list(dict.fromkeys(causes))
        if not distinct:
            return Clean()
        hosts = start.seen_hosts if isinstance(start, Tainted) else frozenset[str]()
        return Tainted(causes=tuple(distinct), seen_hosts=hosts)

    def _cause(self, context: CallContext, tool: str, at: datetime) -> Cause | None:
        """What reading a tool's result caused, if it taints."""
        if tool in self._outputs:
            return None
        if (capability := self.names.get(tool)) is None:
            return Cause(capability=tool, at=at)
        found = self.enforcer.registry.find(context.scope, capability)
        if found is None or "reads_untrusted" in found.capability.effects:
            return Cause(capability=capability, at=at)
        return None
