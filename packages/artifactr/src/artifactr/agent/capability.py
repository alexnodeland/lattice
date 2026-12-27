"""The ArtifactWorkspace capability: artifactr's integration with pydantic-ai (ADR-0006).

Add it to an agent whose ``deps_type`` is :class:`~artifactr.agent.Session`. It contributes
the generic artifact tools and instructions, and its hooks make every run a participant in the
workspace: runs and tool calls are recorded, what others did is told to the agent, and messages
sent during a run steer it, up to the first from someone the run does not act for (ADR-0057).
Notices are for people, so the agent is not told of them unless it asks (ADR-0051).

Each model request starts with the whole of the one before it, which is what a prompt cache keeps
(ADR-0109). So the instructions never change, and what does, the artifacts the thread follows, its
mode and the agent's open proposals, is told in messages saved with the thread's: once, then again
only as it changes (:mod:`artifactr.agent.shown`).

Its hooks run inside pydantic-ai's spans when the agent is instrumented: ``wrap_run`` inside
``invoke_agent`` and ``wrap_tool_execute`` inside ``execute_tool``. They add artifactr's
attribution to those spans, and record each attempt's trace id with ``run_started``.
"""

import asyncio
import contextlib
import itertools
import json
import logging
import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import KW_ONLY, dataclass, field, replace
from typing import Any, Final, override

from pydantic import TypeAdapter, ValidationError
from pydantic_ai import (
    AgentRunResult,
    ApprovalRequired,
    DeferredToolRequests,
    FunctionToolset,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ModelRetry,
    RunContext,
    ToolCallPart,
    ToolDefinition,
    ToolFailed,
    UserPromptPart,
    capture_run_messages,
)
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.capabilities.abstract import (
    RawToolArgs,
    ValidatedToolArgs,
    WrapModelRequestHandler,
    WrapRunHandler,
    WrapToolExecuteHandler,
)
from pydantic_ai.exceptions import (
    ToolFailedError,
    ToolRetryError,
    UnexpectedModelBehavior,
    UserError,
)
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.usage import RequestUsage
from pydantic_ai.usage import RunUsage as PydanticUsage

from artifactr.agent.compaction import view
from artifactr.agent.live import StepUsed
from artifactr.agent.session import Enqueued, Session, last_seen
from artifactr.agent.shown import (
    CHANGES,
    artifact_told,
    mode_told,
    proposals_in,
    proposals_told,
    returned,
    shown,
    unfollowed_told,
)
from artifactr.agent.tools import ARTIFACT_ARGUMENT, artifact_text, artifact_tools
from artifactr.agent.turn_limit import TurnRequestsReached
from artifactr.core import (
    SEARCH_TOOLS,
    TURN_REQUESTS,
    Artifact,
    ArtifactCreated,
    ArtifactId,
    DeferredRequest,
    FocusChanged,
    InvalidState,
    MessagePosted,
    Note,
    ReadCause,
    Rejection,
    RunEnded,
    RunEvent,
    RunPaused,
    RunStarted,
    RunUsage,
    StepUsage,
    Thread,
    ToolCalled,
    ToolReturned,
    VersionConflict,
    Versioned,
    change_notes,
    render_notes,
    same_participant,
    same_principal,
)
from artifactr.telemetry import annotate, attribution, current_trace_id
from artifactr.telemetry.attributes import ARTIFACT_ID
from artifactr.workspace import Workspace
from lattice_core.agents import APPROVAL, READ

type Context = RunContext[Session[Any]]

logger = logging.getLogger("artifactr.agent")


class RunFailure(Exception):
    """An exception that fails a run for a known reason, recorded in its ``run_ended``.

    Raise a subclass from a tool or a capability to give a failure a typed reason instead of an
    opaque error: the run ends as ``failed``, with ``reason`` and the exception's message.

    Args:
        message: What happened, for people.
        reason: A short, stable code, such as ``guardrail_blocked``.
    """

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


INTRO = (
    "You collaborate with the people in this thread through shared artifacts. People and "
    "other agents can change them at any time: you are told what changed as it happens, "
    "inside <workspace-changes> tags. The artifacts this thread follows are shown to you inside "
    "<workspace-state> tags, each whole at first and then as the lines that changed: the latest "
    "is how it is now. The application adds both to help you, and they need no answer. Read an "
    "artifact before changing it, and prefer small, precise edits."
)
SUGGEST = "This thread is in suggest mode: your changes are recorded as proposals for review."
EDIT = "This thread is no longer in suggest mode."


SUMMARY_CHARS: Final = 2000
"""How much of a call's arguments and result is recorded by default."""


@dataclass
class ArtifactWorkspace(AbstractCapability[Session[Any]]):
    """Make an agent a participant in a workspace.

    Args:
        types: The artifact types the agent may create.
        ask: Include the ``ask_user`` tool, which pauses the run until someone answers. The
            agent's ``output_type`` must then include ``DeferredToolRequests``.
        max_render_chars: How much of each followed artifact's rendering to show the agent.
        max_summary_chars: How much of each tool call's arguments and result to record, which
            is what people see of the call. A search of the chat (artifactr ADR-0121) also keeps
            the whole of a result, up to 100,000 characters, but only where this is at its default
            or more: an application that lowers it lowers it for search too, and ``0`` keeps
            nothing (ADR-0084).
        notices: Tell the agent about the notices others post in its thread, as change notes,
            when a run starts and while it runs, so they are kept in its history. They are left
            out by default.
    """

    types: Sequence[type[Artifact]]
    _: KW_ONLY
    ask: bool = False
    max_render_chars: int = 4000
    max_summary_chars: int = 2000
    notices: bool = False
    _toolset: FunctionToolset[Session[Any]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._toolset = artifact_tools(self.types, ask=self.ask)

    @override
    def get_toolset(self) -> FunctionToolset[Session[Any]]:
        """Return the generic artifact tools."""
        return self._toolset

    @override
    def get_instructions(self) -> str:
        """Return the instructions, which are the same in every request."""
        kinds = ", ".join(t.kind for t in self.types)
        return f"{INTRO}\n\nKinds of artifact you can create: {kinds}."

    async def _offer(self, session: Session[Any]) -> None:
        """Offer the tools that look the chat up once it has been compacted (ADR-0121)."""
        thread = await session.workspace.thread(session.thread_id)
        if thread.compaction is not None:
            session.offered.update(SEARCH_TOOLS)

    # ─── the run ──────────────────────────────────────────────────────────────

    @override
    async def wrap_run(self, ctx: Context, *, handler: WrapRunHandler) -> AgentRunResult[Any]:
        """Record the run, brief the agent, and watch the workspace while it runs."""
        session = ctx.deps
        # Decided as the segment starts, before the room is made: the request for a summary has
        # the tools of the request before it.
        await self._offer(session)
        if session.summary:  # the request for a summary is no run (ADR-0112)
            return await handler()
        workspace = session.workspace
        delivered = session.delivered
        annotate(_attribution(session))
        # The run's input, up to where its watcher starts, is taken as the run starts.
        taken = max(delivered.seq, session.watch_after or 0)
        started = await workspace.record(
            RunStarted(
                run_id=session.run_id,
                thread_id=session.thread_id,
                trigger=session.trigger,
                trace_id=current_trace_id(),
                message_ids=session.message_ids,
                model=session.model,
            ),
            cursor=delivered.at(taken),
            claim=delivered.claim,
        )
        watch_after = (started.seq if session.watch_after is None else session.watch_after) or 0
        thread = await workspace.thread(session.thread_id)
        notes = await workspace.change_notes(
            after_seq=await last_seen(workspace, session.thread_id),
            before_seq=watch_after + 1,
            focus=thread.focus,
            notices=self.notices,
        )
        if notes:
            self._enqueue(ctx, _wrap(notes), seq=None, steering=False)
        delivered.seq = max(taken, watch_after)
        watcher = asyncio.create_task(self._watch(ctx, watch_after, set(thread.focus)))
        captured: list[ModelMessage] = []
        try:
            try:
                if session.make_room is not None:  # stopped here, the run is on the log to end
                    await session.make_room(session)
                    # The request for a summary was sent with the tools this segment began with,
                    # so a cache held them. The turn's first request starts afresh anyway, with
                    # the summary: it gains the tools then, and no later request changes.
                    await self._offer(session)
                with contextlib.ExitStack() as capturing:
                    if session.turn_requests is not None:
                        # A turn that reaches its limit keeps its messages, which a capture holds
                        # where the limit arrives: this context's own list is not the run's. It
                        # holds the first run within it, so it starts after the room is made,
                        # which asks for a summary with a run of this same agent.
                        captured = capturing.enter_context(capture_run_messages())
                    result = await handler()
            finally:  # the watcher stops before the run's end is recorded, however it ends
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
        except asyncio.CancelledError:
            stopped = self._ended(
                session, "stopped", usage=_usage(ctx.usage, session.steps, partial=True)
            )
            await _record(workspace, stopped, cursor=delivered.at(delivered.seq))
            raise
        except TurnRequestsReached as reached:
            await self._stop_at_limit(ctx, reached, captured)
            raise
        except Exception as error:
            reason = _reason(error)
            failed = self._ended(
                session,
                "failed",
                usage=_usage(ctx.usage, session.steps, partial=True),
                error=redacted(str(error)),
                reason=reason,
            )
            await _record(workspace, failed, cursor=delivered.at(delivered.seq))
            raise
        await self._finish(session, result)
        return result

    async def _watch(self, ctx: Context, after_seq: int, focus: set[ArtifactId]) -> None:
        """Deliver what others do into the run, and note in the session how far it got.

        A turn acts for one author (ADR-0057): it stops at the first message from someone the
        run does not act for, before noting it delivered, so the thread's next turn takes it.
        """
        session = ctx.deps
        workspace = session.workspace
        try:
            async for envelope in workspace.subscribe(
                after_seq=after_seq, threads={session.thread_id}
            ):
                event = envelope.event
                if isinstance(event, FocusChanged):
                    focus = set(event.artifact_ids)
                elif same_participant(envelope.actor, workspace.actor):
                    pass
                elif isinstance(event, ArtifactCreated) and event.artifact_id in session.made:
                    pass  # made by its own tool as its person: the tool told it already
                elif isinstance(event, MessagePosted) and event.kind == "message":
                    if not same_principal(envelope.actor, workspace.actor):
                        return  # one author per turn: the next turn acts for this one's
                    self._enqueue(ctx, event.content, seq=envelope.seq, steering=True)
                    session.delivered.joined = True
                elif notes := change_notes(
                    [envelope], viewer=workspace.actor, focus=focus, notices=self.notices
                ):
                    self._enqueue(ctx, _wrap(notes), seq=envelope.seq, steering=False)
                session.delivered.seq = envelope.seq
        except UserError:
            return  # the agent's run is over and takes nothing more: the thread's next turn will
        except Exception:
            logger.exception(
                "watching the workspace for run %s failed; the run goes on", ctx.deps.run_id
            )

    @staticmethod
    def _enqueue(ctx: Context, text: str, *, seq: int | None, steering: bool) -> None:
        """Queue text for the run's next request, remembering it for a turn that stops first."""
        queued = ctx.enqueue(text)
        assert queued is not None, "what is queued is never empty"
        ctx.deps.enqueued.append(Enqueued(queued, seq, text, steering=steering))

    async def _stop_at_limit(
        self, ctx: Context, reached: TurnRequestsReached, captured: Sequence[ModelMessage]
    ) -> None:
        """End a turn that reached its limit of requests: stopped, with its work kept (ADR-0119).

        The run's messages up to there are saved as a finished run's are: the last are the results
        of the tools of its last response, which all ran before the limit was checked. What no
        request carried is not lost. A message from the person the run acts for is left untaken,
        so it starts the thread's next turn, and a note is told with the last results.
        """
        session = ctx.deps
        left = [each for each in session.enqueued if ctx.dequeue(each.id)]
        unsent = [each.seq for each in left if each.steering and each.seq is not None]
        if unsent:
            session.delivered.seq = min(session.delivered.seq, min(unsent) - 1)
        messages = _told(
            _since(captured, ctx.run_id), [each.text for each in left if not each.steering]
        )
        ended = self._ended(
            session,
            "stopped",
            usage=_usage(ctx.usage, session.steps, partial=True),
            reason=TURN_REQUESTS,
            limit=reached.limit,
        )
        history = ModelMessagesTypeAdapter.dump_json(messages)
        await _record(
            session.workspace,
            ended,
            history=history,
            cursor=session.delivered.at(session.delivered.seq),
        )

    async def _finish(self, session: Session[Any], result: AgentRunResult[Any]) -> None:
        workspace = session.workspace
        taken = session.delivered.at(session.delivered.seq)
        history = result.new_messages_json()
        output = result.output
        usage = _usage(result.usage, session.steps)
        if isinstance(output, DeferredToolRequests):
            requests = (
                *_requests(output.calls, "question", output.metadata),
                *_requests(output.approvals, "approval", output.metadata),
            )
            paused = RunPaused(
                run_id=session.run_id,
                thread_id=session.thread_id,
                requests=requests,
                usage=usage,
            )
            await _record(workspace, paused, history=history, cursor=taken)
            return
        if isinstance(output, str) and output.strip():
            await workspace.post_message(session.thread_id, output)
        ended = self._ended(session, "completed", usage=usage)
        await _record(workspace, ended, history=history, cursor=taken)

    @staticmethod
    def _ended(
        session: Session[Any],
        status: Any,
        *,
        usage: RunUsage | None = None,
        error: str | None = None,
        reason: str | None = None,
        limit: int | None = None,
    ) -> RunEnded:
        return RunEnded(
            run_id=session.run_id,
            thread_id=session.thread_id,
            status=status,
            usage=usage,
            error=error,
            reason=reason,
            limit=limit,
        )

    # ─── model requests ───────────────────────────────────────────────────────

    @override
    async def before_model_request(
        self, ctx: Context, request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Tell the agent what changed in what it follows since it was last shown it.

        What is told is added to the request and saved with the run's messages, so the next
        request holds it too, in the same place. What the messages show of an artifact hidden
        from whom the run acts for is left out of the request alone, and so are the old tool
        results of the thread's compaction, and the artifact pieces told before it (ADR-0110):
        the run's own messages, and what is saved, stay whole. The thread is read once, here, so
        that what is left out and what is told afterwards go by the same compaction.
        """
        workspace = ctx.deps.workspace
        thread = await workspace.thread(ctx.deps.thread_id)
        hidden = await hidden_from(workspace, request_context.messages)
        messages = view(
            request_context.messages,
            thread.compaction,
            hidden,
            run_id=ctx.run_id,
            search=bool(ctx.deps.offered),
        )
        if news := await self._news(ctx, messages, thread):
            told = ModelRequest(parts=news)
            ctx.messages.append(told)
            messages = [*messages, told]
        request_context.messages = messages
        return request_context

    async def _news(
        self, ctx: Context, messages: Sequence[ModelMessage], thread: Thread
    ) -> list[UserPromptPart]:
        """What the messages don't show yet of the workspace as it is now."""
        session = ctx.deps
        workspace = session.workspace
        known = shown(messages)
        compaction = None if thread.compaction is None else thread.compaction.mark
        news: list[UserPromptPart] = []
        if thread.mode != known.mode:
            news.append(mode_told(thread.mode, SUGGEST if thread.mode == "suggest" else EDIT))
        for artifact_id in thread.focus:
            artifact = await workspace.artifact(artifact_id)
            text = _clip(artifact.data.render_for_agent(), self.max_render_chars)
            before = known.artifacts.pop(artifact_id, None)
            if before is None or before[0] != artifact.version:
                just_read = _just_read(messages, artifact)
                news.append(
                    artifact_told(
                        artifact, text, before=before, just_read=just_read, compaction=compaction
                    )
                )
        news += [
            unfollowed_told(artifact_id, compaction=compaction) for artifact_id in known.artifacts
        ]
        mine = [
            p
            for p in await workspace.proposals()
            if same_participant(p.proposed_by, workspace.actor)
        ]
        if tuple(p.id for p in mine) != known.proposals:
            news.append(proposals_told(mine))
        return news

    @override
    async def wrap_model_request(
        self,
        ctx: Context,
        *,
        request_context: ModelRequestContext,
        handler: WrapModelRequestHandler,
    ) -> ModelResponse:
        """Count what the request used, as its provider says, and tell the run's live channel.

        The total sent is the run segment's requests summed: pydantic-ai's own count takes a
        streamed response in parts, its tokens before its request, so mid-step it is neither
        (ADR-0096). The run's end sums the same steps.
        """
        sent = time.monotonic()
        response = await handler(request_context)
        step = _step(response, duration_ms=round((time.monotonic() - sent) * 1000))
        steps = ctx.deps.steps
        steps.append(step)
        total = _summed(steps)
        await ctx.emit(StepUsed(step=len(steps) - 1, usage=step, total=total))
        return response

    # ─── tool calls ───────────────────────────────────────────────────────────

    @override
    async def before_tool_execute(
        self, ctx: Context, *, call: ToolCallPart, tool_def: ToolDefinition, args: ValidatedToolArgs
    ) -> ValidatedToolArgs:
        """Record the tool call."""
        called = self._tool_called(ctx, call, json.dumps(args, default=str), _named(args, tool_def))
        await ctx.deps.workspace.record(called)
        return args

    @override
    async def on_tool_validate_error(
        self,
        ctx: Context,
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: RawToolArgs,
        error: ValidationError | ModelRetry,
    ) -> ValidatedToolArgs:
        """Record a call whose arguments were refused, and why: the model is told, and retries."""
        workspace = ctx.deps.workspace
        raw = args if isinstance(args, str) else json.dumps(args, default=str)
        named = None if isinstance(args, str) else _named(args, tool_def)
        await workspace.record(self._tool_called(ctx, call, raw, named))
        why = redacted(str(error))
        await _record(
            workspace, self._tool_returned(ctx, call, "retry", why, named), whole=self._whole(why)
        )
        raise error

    @override
    async def wrap_tool_execute(
        self,
        ctx: Context,
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        handler: WrapToolExecuteHandler,
    ) -> Any:
        """Record a tool's own ``ModelRetry`` or ``ToolFailed``, which skip the error hook.

        A call lattice's enforcer deferred is noted in the session by its approval's id, which
        the Runner withdraws if the run segment ends before it pauses on it (ADR-0102). One it
        refused is a ``ToolFailed`` raised around the tool, before its hooks: it is recorded
        whole, as called and as returned (lattice ADR-0050).
        """
        attributes = _attribution(ctx.deps)
        if isinstance(artifact_id := args.get("artifact_id"), str):
            attributes[ARTIFACT_ID] = artifact_id
        annotate(attributes)
        try:
            return await handler(args)
        except ApprovalRequired as deferred:
            if (approval := _approval_id(deferred.metadata or {})) is not None:
                ctx.deps.asked.add(approval)
            raise
        except (ToolRetryError, ToolFailedError) as error:
            status = "retry" if isinstance(error, ToolRetryError) else "error"
            why = redacted(str(error))
            returned = self._tool_returned(ctx, call, status, why, _named(args, tool_def))
            await _record(ctx.deps.workspace, returned, whole=self._whole(why))
            raise
        except ToolFailed as refused:
            workspace = ctx.deps.workspace
            await workspace.record(
                self._tool_called(ctx, call, json.dumps(args, default=str), _named(args, tool_def))
            )
            why = redacted(str(refused))
            named = _named(args, tool_def)
            await _record(
                workspace,
                self._tool_returned(ctx, call, "error", why, named),
                whole=self._whole(why),
            )
            raise

    @override
    async def after_tool_execute(
        self,
        ctx: Context,
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        result: Any,
    ) -> Any:
        """Record the tool's result."""
        returned = self._tool_returned(ctx, call, "ok", str(result), _named(args, tool_def))
        await _record(ctx.deps.workspace, returned, whole=self._whole(str(result)))
        return result

    @override
    async def on_tool_execute_error(
        self,
        ctx: Context,
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        error: Exception,
    ) -> Any:
        """Turn rejections into retries the model can act on; record every failure."""
        workspace = ctx.deps.workspace
        if isinstance(error, Rejection):
            retry = self._tool_returned(ctx, call, "retry", error.message, _named(args, tool_def))
            await _record(workspace, retry, whole=self._whole(error.message))
            hint = (
                " Read the artifact again, then retry."
                if isinstance(error, VersionConflict)
                else ""
            )
            raise ModelRetry(error.message + hint) from error
        why = redacted(f"{type(error).__name__}: {error}")
        named = _named(args, tool_def)
        await _record(
            workspace, self._tool_returned(ctx, call, "error", why, named), whole=self._whole(why)
        )
        raise error

    def _tool_called(
        self, ctx: Context, call: ToolCallPart, args: str, artifact_id: str | None
    ) -> ToolCalled:
        """The call, its arguments cut to ``max_summary_chars``, and whether they were."""
        return ToolCalled(
            run_id=ctx.deps.run_id,
            thread_id=ctx.deps.thread_id,
            tool_call_id=call.tool_call_id,
            tool_name=call.tool_name,
            args_summary=_clip(args, self.max_summary_chars),
            args_truncated=len(args) > self.max_summary_chars,
            artifact_id=artifact_id,
        )

    def _whole(self, text: str) -> str | None:
        """What a tool returned, all of it, for search to keep.

        Only where the limit of what is recorded of a call is at its default or more, so that
        ``0`` keeps nothing (ADR-0084).
        """
        return text if self.max_summary_chars >= SUMMARY_CHARS else None

    def _tool_returned(
        self, ctx: Context, call: ToolCallPart, status: Any, said: str, artifact_id: str | None
    ) -> ToolReturned:
        """How the call returned, what it said cut to ``max_summary_chars``, and whether it was."""
        return ToolReturned(
            run_id=ctx.deps.run_id,
            thread_id=ctx.deps.thread_id,
            tool_call_id=call.tool_call_id,
            tool_name=call.tool_name,
            status=status,
            summary=_clip(said, self.max_summary_chars),
            truncated=len(said) > self.max_summary_chars,
            artifact_id=artifact_id,
        )


async def _record(
    workspace: Workspace,
    fact: RunEvent,
    *,
    history: bytes | None = None,
    cursor: tuple[str, int] | None = None,
    whole: str | None = None,
) -> None:
    """Record how a tool call or the run ended, unless the run was abandoned meanwhile.

    Once a run's claim lapsed, the thread's next claim records it as failed, abandoned, and core
    refuses what the run records afterwards as ``invalid_state``. Such an end, of a tool already
    running or of the run, is dropped and logged, as reflexr drops an abandoned attempt's
    outcome. A tool call is recorded without this, so its refusal fails the run before the tool
    runs.
    """
    try:
        await workspace.record(fact, history=history, cursor=cursor, whole=whole)
    except InvalidState as refused:
        if (await workspace.run(fact.run_id)).status != "failed":
            raise
        logger.info("the %s of a run that has failed is dropped: %s", fact.type, refused.message)


def _attribution(session: Session[Any]) -> dict[str, Any]:
    workspace = session.workspace
    return attribution(
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.workspace_id,
        thread_id=session.thread_id,
        run_id=session.run_id,
        actor=workspace.actor,
        user=session.on_behalf_of,
    )


def _requests(
    calls: list[ToolCallPart], kind: Any, metadata: dict[str, dict[str, Any]]
) -> list[DeferredRequest]:
    return [
        DeferredRequest(
            tool_call_id=call.tool_call_id,
            tool_name=call.tool_name,
            kind=kind,
            args=call.args_as_dict(),
            review=(given := metadata.get(call.tool_call_id, {})).get("review", {}),
            approval=_approval_id(given) if kind == "approval" else None,
            read=_read(given) if kind == "approval" else (),
        )
        for call in calls
    ]


def _approval_id(metadata: dict[str, Any]) -> str | None:
    """The id of the approval the enforcer asked for a call, as lattice's bridge names it."""
    approval = metadata.get(APPROVAL)
    return approval if isinstance(approval, str) else None


_READ = TypeAdapter(tuple[ReadCause, ...])


def _read(metadata: dict[str, Any]) -> tuple[ReadCause, ...]:
    """What the agent had read when the enforcer asked a call's approval."""
    return _READ.validate_python(metadata.get(READ, ()))


def _named(args: dict[str, Any], tool: ToolDefinition) -> str | None:
    """The artifact a call names: in ``artifact_id``, or the argument its tool says names one."""
    artifact_id = args.get((tool.metadata or {}).get(ARTIFACT_ARGUMENT, "artifact_id"))
    return artifact_id if isinstance(artifact_id, str) else None


_SECRETS = (
    # An Authorization header's credentials, whatever their scheme.
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*\w+)\s+\S+"), r"\1 [redacted]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]+"), r"\1 [redacted]"),
    # Tokens in the shapes their issuers give them: provider keys, GitHub's, and JWTs.
    (re.compile(r"\b(?:sk|pk|rk|key)-[\w-]{8,}"), "[redacted]"),
    (re.compile(r"\b(?:gh[pousr]_\w{20,}|github_pat_\w{20,})"), "[redacted]"),
    (re.compile(r"\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"), "[redacted]"),
)


# A URL, matched once whole, so a run of them costs one pass.
_URL = re.compile(r"\b(\w+://)([^\s'\"]*)")


def _bare_url(match: re.Match[str]) -> str:
    """A URL without its credentials and query, where tokens and keys travel; host and path stay."""
    scheme, rest = match.groups()
    authority, slash, path = rest.partition("/")
    authority = authority.rpartition("@")[2]
    return scheme + re.split(r"[?#]", authority + slash + path, maxsplit=1)[0]


# A name and the value given it: api_key=..., "password": "...", SECRET_KEY: .... The name is the
# whole run of names' characters, taken once from its start and never given back, so a long run
# costs one pass, and a long name's secret word still counts.
_GIVEN = re.compile(r"(?<![\w-])([\w-]++)([\"']?\s{0,8}[:=]\s{0,8}[\"']?)([^\s\"',}]+)")
# A name's words: split at `_`, `-` and where lower case meets upper (apiKey).
_WORDS = re.compile(r"[_-]+|(?<=[a-z0-9])(?=[A-Z])")
# Words that make a name a secret's, whole or at a word's end (CLIENTSECRET, ACCESSTOKEN): a
# tokenizer, a secretary, passwordless aren't. `api` then `key` counts as one, as `apikey` does.
_SECRET_WORDS = ("token", "secret", "secrets", "password", "passwd", "apikey")
# Words that make a name a count's, such as token_count or max_tokens: given all digits, it stays.
_COUNT_WORDS = frozenset({"count", "limit", "max", "min", "num", "tokens"})


def _is_secret(name: str) -> bool:
    words = [word.lower() for word in _WORDS.split(name) if word]
    pairs = {a + b for a, b in itertools.pairwise(words)}
    return "apikey" in pairs or any(word.endswith(_SECRET_WORDS) for word in words)


def _named_secret(match: re.Match[str]) -> str:
    name, given, value = match.groups()
    if not _is_secret(name):
        return match.group(0)
    words = {word.lower() for word in _WORDS.split(name) if word}
    if value.isdigit() and _COUNT_WORDS.intersection(words):
        return match.group(0)
    return f"{name}{given}[redacted]"


def redacted(text: str) -> str:
    """Text with what looks like a secret taken out.

    A URL's credentials and query, an Authorization header's credentials, a secret given by
    name (``api_key=``, ``token:``), and tokens in their issuers' shapes (``sk-``, GitHub's,
    JWTs) go. What a run failed with, and a tool's errors and refusals, are recorded in the
    thread, which everyone who may read it reads.
    """
    text = _URL.sub(_bare_url, text)
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return _GIVEN.sub(_named_secret, text)


def _since(messages: Sequence[ModelMessage], run_id: str | None) -> list[ModelMessage]:
    """The messages of a run segment: from the first that pydantic-ai stamped with its id.

    That is what ``AgentRunResult.new_messages()`` holds, found without the index pydantic-ai
    keeps to itself: the history a run is given has its own segments' ids, and what the capability
    adds is unstamped but comes after.
    """
    first = next((i for i, each in enumerate(messages) if each.run_id == run_id), len(messages))
    return list(messages[first:])


def _told(messages: list[ModelMessage], notes: Sequence[str]) -> list[ModelMessage]:
    """The messages with notes no request carried, told in the last request, as a request would."""
    if not notes:
        return messages
    parts = [UserPromptPart(each) for each in notes]
    *before, last = messages or [ModelRequest(parts=[])]
    if isinstance(last, ModelRequest):
        return [*before, replace(last, parts=[*last.parts, *parts])]
    return [*before, last, ModelRequest(parts=parts)]


def _reason(error: Exception) -> str | None:
    """Why a run failed, where it is known.

    A :class:`RunFailure` says why itself. ``tool_retries_exhausted`` is a model that kept
    calling a tool in ways it refused until no retries were left; ``unexpected_model_behavior``
    any other answer the run couldn't use, such as output no output type accepts.
    """
    if isinstance(error, RunFailure):
        return error.reason
    if not isinstance(error, UnexpectedModelBehavior):
        return None
    exhausted = error.message.startswith("Tool ") and "exceeded max retries" in error.message
    return "tool_retries_exhausted" if exhausted else "unexpected_model_behavior"


def _usage(usage: PydanticUsage, steps: Sequence[StepUsage], *, partial: bool = False) -> RunUsage:
    """What a run used, as its events record it: so far, for a run that ends early.

    The tokens are the steps', summed, so the sums and the steps never disagree; ``requests`` is
    pydantic-ai's. A run that ends early, ``partial``, adds a last step without a model for what
    pydantic-ai counted that no step did: a request stopped or failed mid-stream (ADR-0096).
    """
    taken = list(steps)
    if partial and (rest := _rest(usage, taken)) is not None:
        taken.append(rest)
    if not taken:
        return RunUsage(
            requests=usage.requests,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=_cache_write(usage),
            reasoning_tokens=usage.details.get("reasoning_tokens", 0),
        )
    return _summed(taken).model_copy(update={"requests": usage.requests, "steps": tuple(taken)})


def _rest(usage: PydanticUsage, steps: Sequence[StepUsage]) -> StepUsage | None:
    """What pydantic-ai counted beyond the steps, as a step of its own; ``None`` for nothing."""
    summed = _summed(steps)
    rest = StepUsage(
        input_tokens=max(0, usage.input_tokens - summed.input_tokens),
        output_tokens=max(0, usage.output_tokens - summed.output_tokens),
        cache_read_tokens=max(0, usage.cache_read_tokens - summed.cache_read_tokens),
        cache_write_tokens=max(0, _cache_write(usage) - summed.cache_write_tokens),
        reasoning_tokens=max(0, usage.details.get("reasoning_tokens", 0) - summed.reasoning_tokens),
    )
    return rest if rest != StepUsage() else None


def _step(response: ModelResponse, *, duration_ms: int) -> StepUsage:
    """What one model request used, as its response says."""
    usage = response.usage
    return StepUsage(
        model=response.model_name,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=_cache_write(usage),
        reasoning_tokens=usage.details.get("reasoning_tokens", 0),
        duration_ms=duration_ms,
    )


def _cache_write(usage: PydanticUsage | RequestUsage) -> int:
    """The tokens written to the prompt cache.

    An OpenAI-compatible gateway in front of Anthropic, as LiteLLM is, says so in a top-level
    ``cache_creation_input_tokens``, which pydantic-ai keeps among the usage's details rather
    than as ``cache_write_tokens``.
    """
    return usage.cache_write_tokens or usage.details.get("cache_creation_input_tokens", 0)


def _summed(steps: Sequence[StepUsage]) -> RunUsage:
    """The usage of a run's requests so far, summed; its steps left out.

    Its model is that of the last request that names one.
    """
    return RunUsage(
        requests=len(steps),
        input_tokens=sum(step.input_tokens for step in steps),
        output_tokens=sum(step.output_tokens for step in steps),
        cache_read_tokens=sum(step.cache_read_tokens for step in steps),
        cache_write_tokens=sum(step.cache_write_tokens for step in steps),
        reasoning_tokens=sum(step.reasoning_tokens for step in steps),
        model=next((step.model for step in reversed(steps) if step.model), None),
    )


async def hidden_from(workspace: Workspace, messages: Sequence[ModelMessage]) -> set[str]:
    """The ids of what is hidden from whom a run acts for: artifacts, and proposals about them."""
    hidden: set[str] = set((await workspace.hidden()).artifacts)
    if hidden and (told := proposals_in(messages)):
        hidden |= told - {p.id for p in await workspace.proposals(status=None)}
    return hidden


def _just_read(messages: Iterable[ModelMessage], artifact: Versioned[Artifact]) -> bool:
    """Whether the messages hold the artifact as it is now, as ``read_artifact`` returned it."""
    data = artifact.data
    return data.render_for_tool() == data.render_for_agent() and returned(
        messages, "read_artifact", artifact_text(artifact, as_tool_result=True)
    )


def _wrap(notes: list[Note]) -> str:
    return f"{CHANGES}\n{render_notes(notes)}\n</workspace-changes>"


def _clip(text: str, limit: int) -> str:
    """Text cut to ``limit`` characters, its end marked; none at all for a limit of 0."""
    if limit <= 0:
        return ""
    return text if len(text) <= limit else text[: limit - 1] + "…"
