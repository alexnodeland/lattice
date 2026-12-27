"""The Runner: starts, steers, pauses, resumes and stops agent runs in threads.

Surfaces (WebSocket, REST, MCP) share one Runner, so a message behaves the same wherever it
comes from:

- In an idle thread, a message starts a run.
- In a busy thread, it steers the running agent: the run's watcher delivers it.
- In a thread whose run is paused on questions, it is the reply: questions are answered with
  it, ``ask_user``'s as a reply in place of choices (ADR-0083), approvals are declined with it
  as the reason, and the run resumes. A form is answered only by its own answer, so a message
  posted while one is open waits, not taken, and reaches the run as it resumes, beside the
  form's values (lattice RFC-0005). So is an approval lattice's enforcer asked.

An approval the enforcer asked (lattice RFC-0011) pauses its run naming its id, and is answered
in the application's store of approvals (ADR-0101). An answer sent with the Runner is the
store's, given by the person who sends it, and the store says who may give it. The Runner
follows each approval a paused run waits on, so one answered anywhere else, as on portalr's
approval page, or that expires or is withdrawn, is committed in the thread as the store settled
it, and the run resumes. As it resumes, the call is given the approval's id back, so the
enforcer lets it through on that approval alone.

The log decides what each turn carries out (ADR-0055). A thread's messages are taken in order,
each by one turn: as the prompt of a run, the reply to a paused one, or through the watcher of
the run that holds the thread. A turn acts for one author (ADR-0057): it takes messages up to the
first from someone else, whose messages start the next turn, and a resumed run acts for whoever
answered it. A message is a message, however it was committed: in a paused thread the oldest
one not taken is the reply. Post a notice for what should not be one. A message or an answer
sent with the runner asks for a turn; whoever holds the thread next, in any process, starts it
with the oldest message not yet taken, and a run hands its thread over the same way as it ends.
A message committed directly, without the runner, asks for nothing, so it starts no turn, but
the thread's next turn takes it. A message is taken in the transaction of the write that
consumes it: the start of the run it prompts, the answer it replies with, or the end of the run
that delivered it. So a turn that fails or is stopped before it starts takes nothing.

A notice, a ``post_message`` of kind ``notice``, is for people: it is committed as it is, so it
starts no run, and the thread's agent is not told unless its capability asks for notices
(ADR-0051).

Runs are asyncio tasks in this process. Their live frames go to :attr:`Runner.live`, where any
connection can :meth:`Runner.watch` them. An application stops them with :meth:`Runner.aclose`
as it shuts down, before its storage closes. A run whose process dies instead stays ``running``
until its thread is next claimed, and is then recorded as failed, with the reason ``abandoned``.
A run whose claim lapses while its process lives on is cancelled then; if the thread's next run
records it as abandoned first, the capability drops what it records afterwards. What a dead
process was asked is not left for the thread's next command (ADR-0070): a claimant its claim
refused looks again once that claim could have lapsed, and :meth:`Runner.recover` takes what
was asked and not taken as an application starts.

Surfaces send each command with the id its client chose to :meth:`Runner.execute`, which
remembers results in :class:`~artifactr.agent.CommandResults`, so a retried command is carried
out once (ADR-0048). The command, and the reads that find what it is about, are checked as its
sender; the Runner's own work, holding threads, keeping its cursors and planning turns, acts as
the system's ``runner`` (ADR-0056).

Each turn (a run started by a message, or resumed by answers) is traced as its own trace, an
``invoke_workflow turn`` span linked to the span that started it (ADR-0035). The thread is the
session: it is the turn's ``session.id`` and pydantic-ai's ``conversation_id``, and it is placed
in OpenTelemetry baggage for the turn's duration.

When a turn ends, the Runner hands it to its evaluators, which judge it in the background
(ADR-0044), so evaluation never slows or fails the turn.
"""

import asyncio
import contextlib
import contextvars
import itertools
import logging
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Final, Literal, Protocol

from opentelemetry import baggage, trace
from opentelemetry import context as otel_context
from opentelemetry.metrics import MeterProvider
from opentelemetry.trace import (
    INVALID_SPAN_CONTEXT,
    Link,
    Span,
    SpanContext,
    StatusCode,
    TracerProvider,
)
from pydantic import JsonValue
from pydantic_ai import (
    Agent,
    AgentRunResult,
    DeferredToolRequests,
    DeferredToolResults,
    ModelMessage,
    ModelResponse,
    ToolDenied,
)
from pydantic_ai.messages import repair_messages
from pydantic_ai.models import Model

from artifactr.agent.capability import hidden_from, redacted
from artifactr.agent.compaction import (
    Cover,
    Written,
    boundary_index,
    is_summary,
    message_tokens,
    view,
)
from artifactr.agent.full import Compactable, Fullness
from artifactr.agent.live import FanoutChannel, forward_live
from artifactr.agent.liveness import Liveness, watched
from artifactr.agent.naming import ChatNamer, Naming, Why
from artifactr.agent.results import CommandKey, CommandResults, InMemoryCommandResults
from artifactr.agent.session import Session, Trigger, last_seen, load_history
from artifactr.agent.shown import ties
from artifactr.agent.summary import (
    carried,
    check,
    instruction,
    known,
    listed,
    replies,
    rests_on_lookup,
    sources,
    unseen,
)
from artifactr.agent.turn_limit import DEFAULT_REQUESTS, TurnLimits, TurnRequestsReached
from artifactr.core import (
    ASK_USER,
    NOTHING_NEW,
    NOTHING_TO_CLEAR,
    TURN_REQUESTS,
    Actor,
    AgentActor,
    AnswerDeferred,
    ArtifactId,
    AutomaticCompaction,
    BelowLeast,
    Command,
    CommandResult,
    Compacting,
    Compaction,
    CompactionDue,
    CompactThread,
    Cut,
    DeferredAnswered,
    DeferredRequest,
    EditSummary,
    Envelope,
    ExternalAgentActor,
    Forbidden,
    InvalidState,
    LiveFrame,
    MessageId,
    MessagePosted,
    NotFound,
    Outcome,
    PostMessage,
    Recorded,
    Rejection,
    Run,
    RunEnded,
    RunId,
    RunPaused,
    RunStarted,
    SetThreadSetting,
    StopRun,
    SystemActor,
    TenantId,
    Thread,
    ThreadContext,
    ThreadFull,
    ThreadId,
    UndoCompaction,
    UserActor,
    ValidationFailed,
    WayOut,
    WorkspaceId,
    acting_for,
    answer_for_model,
    compaction_due,
    full_for,
    least_maximum,
    new_id,
    new_message_id,
    new_run_id,
    same_principal,
    takes_more,
    would_compact,
)
from artifactr.core.rules import edited, restored
from artifactr.core.visibility import seen_request
from artifactr.telemetry import Telemetry, attribution, parse_traceparent
from artifactr.telemetry.attributes import (
    ERROR_TYPE,
    GEN_AI_OPERATION_NAME,
    GEN_AI_WORKFLOW_NAME,
    LANGFUSE_OBSERVATION_TYPE,
    SESSION_ID,
    TENANT_ID,
    TURN_OUTCOME,
    TURN_REASON,
    TURN_TRIGGER,
    WORKSPACE_ID,
)
from artifactr.telemetry.metrics import TURN_DURATION, TURNS
from artifactr.workspace import Access, ThreadBusy, Workspace
from lattice_core.agents import APPROVAL
from lattice_core.approvals import (
    Answer,
    Approval,
    ApprovalError,
    Approvals,
    NotAnAnswerer,
    NotPending,
    Subject,
    UnknownApproval,
    arguments_digest,
)
from lattice_core.capabilities import Caller, PersonCaller
from lattice_core.context import estimate_tokens

logger = logging.getLogger("artifactr.agent")

type TurnContext = Callable[[Session[Any]], AbstractAsyncContextManager[object]]
"""A context entered around each turn, inside the turn's span, given the run's session.

It is a port (ADR-0034): a backend that attributes a turn in its own way, such as Langfuse's
propagated trace attributes, implements it, and the Runner stays free of the backend.
"""

type TurnOutcome = Literal["completed", "paused", "failed", "stopped"]
"""How a turn ended: the agent finished, paused on questions, raised, or was stopped."""

USE_MODEL: Final = "artifactr:use_model"
"""What a turn asks, as its agent acting for its author, to answer with the model a message
named (ADR-0097): an ``Access`` with that ``model``."""

_RUNNER: Final = SystemActor(name="runner")

_ANSWER: Final = "artifactr:answer_deferred"
"""Answering a paused run's request, which artifactr asks before the store of approvals."""
"""Who the Runner's own work acts as: holding threads, keeping its cursors, planning turns."""

_COMPACT: Final = "artifactr:compact_thread"
"""Compacting a thread, which is asked of whoever does it and of whoever is told that they may."""

type _ThreadKey = tuple[TenantId, WorkspaceId, ThreadId]
"""A thread, wherever it is: thread ids are unique only within a workspace."""


_FORM: Final = "ask_form"
"""The tool whose requests a message doesn't answer: artifactr.ui's form (lattice RFC-0005).

A form is answered with its values, which the application's check holds to the form's schema,
so free text from the chat never answers one: the run waits for the form's own answer.
"""

_STOPPED: Final = "its run was stopped"
"""Why an approval a run asked is withdrawn when the run is stopped before it pauses on it."""

_LIMITED: Final = "its turn reached its limit of requests"
"""Why an approval a run asked is withdrawn when its turn reaches its limit before it pauses."""

_FAILED: Final = "its run failed"
"""Why an approval a run asked is withdrawn when the run fails before it pauses on it."""

_ABANDONED = "the run was abandoned: its claim lapsed"
"""The error recorded for a run whose claim lapsed before it ended, whether its process stopped
or lived on."""

NOT_TAKEN: Final = (
    "The last message got no reply: whoever sent it isn't allowed to start the assistant in "
    "this thread. Ask someone who can start the assistant to send it again."
)
"""The notice posted in a thread when a message's turn was refused (ADR-0095)."""


def too_full(full: Fullness) -> str:
    """The notice posted when a thread was found too full for a message it has (ADR-0115)."""
    limits, size = full.limits, full.full
    ways = ["compact it"] if full.compacting else []
    if full.raisable:
        ways.append("raise its maximum")
    if full.by_itself and not limits.compact_auto.value and limits.compact_auto.workspace:
        ways.append("turn on automatic compaction")
    ways.append("start a new chat")
    using = "" if limits.model is None else f" with {_quoted(limits.model)}"
    either = f"{', '.join(ways[:-1])} or {ways[-1]}" if len(ways) > 1 else ways[0]
    shorter = " A shorter message would fit." if size.takes_one(0) else ""
    return (
        f"The last message got no reply: this chat is full. It has used {size.used:,} of the "
        f"{size.maximum:,} tokens it may{using}, and the message and its reply need more than is "
        f"left. You can {either}, and then send the message again.{shorter}"
    )


type ModelFor = Callable[[str], Model]
"""The host's models by name (ADR-0097): the model a message asked for, by the name it gave.

It raises :class:`LookupError`, as a dict's ``__getitem__`` does, for a name it doesn't know.
The Runner calls it as each turn starts, so a host caches its models, one per name.
"""


_SHOWN: Final = 64
"""How much of a model's name a notice shows: a name from an old log may be any length."""


def _named(name: str, *, inherited: bool) -> str:
    """How a notice names the model: the last message's choice, or the one a run resumes with."""
    if inherited:
        return f"This run was using the model {_quoted(name)}"
    return f"The last message asked for the model {_quoted(name)}"


def _quoted(name: str) -> str:
    """A model's name, as a notice shows it."""
    shown = name if len(name) <= _SHOWN else f"{name[:_SHOWN]}..."
    return "`" + shown.replace("`", "'").replace("\n", " ") + "`"


def model_not_allowed(name: str, *, inherited: bool = False) -> str:
    """The notice when a turn asks for a model its author may not use (ADR-0097)."""
    return (
        f"{_named(name, inherited=inherited)}, which the sender of the last message isn't "
        "allowed to use here, so the default model is answering instead. To use that model, "
        "ask an admin of this workspace for access, or pick another one."
    )


def model_unknown(name: str, *, inherited: bool = False) -> str:
    """The notice when a turn asks for a model the app doesn't offer (ADR-0097)."""
    return (
        f"{_named(name, inherited=inherited)}, which this app doesn't offer, so the default "
        "model is answering instead. Pick one of the models offered, or send the message "
        "without choosing one."
    )


def model_unavailable(name: str, *, inherited: bool = False) -> str:
    """The notice when the host failed to set up the model a turn asked for (ADR-0097)."""
    return (
        f"{_named(name, inherited=inherited)}, which couldn't be set up right now, so the "
        "default model is answering instead. Try that model again in a moment, or pick "
        "another one."
    )


def model_not_chosen(name: str, *, inherited: bool = False) -> str:
    """The notice when a turn asks for a model in an app that answers with one (ADR-0097)."""
    return (
        f"{_named(name, inherited=inherited)}, but this app answers with one model only, so "
        "that model is answering instead. Send messages without choosing a model."
    )


@dataclass(frozen=True)
class EndedTurn:
    """A turn that has ended, as the Runner hands it to its evaluators."""

    session: Session[Any]
    """The turn's session: its workspace handle (acting as the agent), thread and run."""

    outcome: TurnOutcome
    """How the turn ended."""

    span: SpanContext
    """The turn's ``invoke_workflow turn`` span, on whose trace evaluations are recorded."""


class TurnEvaluator(Protocol):
    """Judges turns after they end: a port (ADR-0034, ADR-0044).

    ``artifactr.evals.OnlineEvaluator`` adapts evalr's online evaluation to it; the Runner
    knows nothing of evalr.
    """

    def submit(self, turn: EndedTurn) -> object:
        """Start judging a turn that ended, in the background, and return at once.

        It must not wait for the evaluation: the Runner calls it as the turn ends. A failure
        it raises is recorded on the turn's span, never raised to the turn.
        """
        ...


@dataclass(frozen=True)
class RunHandle:
    """A run started by a :class:`Runner`."""

    run_id: RunId
    thread_id: ThreadId
    task: "asyncio.Task[AgentRunResult[Any]]"

    async def wait(self) -> AgentRunResult[Any]:
        """Wait for the run to finish (or pause) and return its result."""
        return await self.task


@dataclass(frozen=True)
class Sent:
    """What posting a message, or an answer, did."""

    outcome: Recorded
    """The recorded message or answer, with the ``run_id`` of :attr:`run`, if there is one."""

    run: RunHandle | None
    """The run it started or resumed, or ``None`` when it started none, which is not a failure:

    - The thread's run is active, in this process or another, so the message steers it. If
      that run is ending or pausing and takes no more messages, it hands the thread over as it
      releases it, and the next turn takes the message. If its process died, this runner looks
      again once the run's claim could have lapsed, and takes the message then.
    - Another message or answer took the thread first, and its turn takes this one too, if it
      acts for the same author; otherwise the turn after it does.
    - An answer leaves some of the paused run's requests unanswered, so the run waits for them.
    - The runner is closed (:meth:`Runner.aclose`), as the application shuts down. The thread's
      next claimant, in any process, carries the message or answer out.

    The run it started may take an older message first: the thread's oldest message that no
    turn has taken, however it was committed. In a paused thread, that message is the reply. A
    message in an idle thread, such as one just created, starts a run unless another starts one
    first, so code that owns its thread can assert that ``run`` is set.
    """


class Runner[AppDepsT]:
    """Runs an agent in workspace threads.

    Args:
        agent: The agent, whose ``deps_type`` is ``Session[AppDepsT]`` and which has the
            :class:`~artifactr.agent.ArtifactWorkspace` capability.
        app: The application's dependencies, passed to every run as ``ctx.deps.app``.
        live: Where runs' live frames go. Defaults to an in-process fan-out.
        agent_name: How the agent is named in the workspace.
        claim_ttl: How long a thread claim lasts without renewal, should this process die. Once
            it lapses, the thread's next run records the run left behind as abandoned, and a run
            of this process whose claim is lost is cancelled. A claim is lost as storage says,
            not as this process's loop does: one renewed late, after a stall, is kept if no
            one else had it meanwhile. A claim is renewed every third of
            it, so a run survives one failed renewal, or storage that stalls for about two thirds
            of it. It must exceed the clock skew between replicas.
        look_again_after: How long a claimant that finds its thread claimed waits before it looks
            again, in case the claim's holder died. Defaults to ``claim_ttl``, the soonest the
            claim could have lapsed; a look before then is refused, and waits again.
        tracer_provider: Where turn spans go. Defaults to the global tracer provider.
        meter_provider: Where turn metrics go. Defaults to the global meter provider.
        turn_context: Entered around each turn, inside its span.
        evaluators: Given each turn as it ends, to judge it in the background, such as
            ``artifactr.evals.OnlineEvaluator``s.
        results: Where :meth:`execute` remembers commands' results. Defaults to the 10,000
            most recent, in this process.
        liveness: How long a turn waits for a model, or a tool, that sends nothing before it
            fails the run, ``model_stalled`` or ``tool_stalled``. Defaults to
            :class:`~artifactr.agent.Liveness`'s: two minutes for a hosted model, five for a
            local one, ten for a tool.
        model_for: The host's models by name, for messages that name one (ADR-0097). A turn
            answers with the model its first message names, if its author may use it
            (``artifactr:use_model``) and the host knows it; otherwise with the agent's own,
            and a notice says why. Without it, every turn answers with the agent's own model,
            and a message that names one is told so.
        approvals: The application's store of approvals, the one its enforcer asks (lattice
            RFC-0011). An approval a call waits on is answered there, and the Runner follows
            each one a paused run waits on, so an answer given anywhere resumes the run
            (ADR-0101). Without it, an answer to one is refused.
        surface: The surface the store records an answer sent with the Runner as given on:
            ``portalr``, whose thread shows the request, by default.
        naming: How new chats are named by a small model beside the turn that starts them, as a
            side effect the agent never sees (ADR-0123). Without it, no chat is named.
    """

    def __init__(
        self,
        agent: Agent[Session[AppDepsT], Any],
        *,
        app: AppDepsT,
        live: FanoutChannel | None = None,
        agent_name: str = "assistant",
        claim_ttl: timedelta = timedelta(seconds=30),
        look_again_after: timedelta | None = None,
        tracer_provider: TracerProvider | None = None,
        meter_provider: MeterProvider | None = None,
        turn_context: TurnContext | None = None,
        evaluators: Sequence[TurnEvaluator] = (),
        results: CommandResults | None = None,
        liveness: Liveness | None = None,
        model_for: ModelFor | None = None,
        approvals: Approvals | None = None,
        surface: str = "portalr",
        naming: Naming | None = None,
    ) -> None:
        self._agent = agent
        self._approvals = approvals
        self._surface = surface
        self._follows: dict[str, asyncio.Task[None]] = {}
        self._model_for = model_for
        self._results = results or InMemoryCommandResults()
        self._liveness = liveness or Liveness()
        self._turn_context = turn_context
        self._evaluators = tuple(evaluators)
        self._app = app
        self.live = live or FanoutChannel()
        self._agent_name = agent_name
        self._claim_ttl = claim_ttl
        self._look_again_after = claim_ttl if look_again_after is None else look_again_after
        self._runs: dict[RunId, RunHandle] = {}
        self._handovers: set[asyncio.Task[None]] = set()
        self._looks: set[asyncio.Task[None]] = set()
        self._waiting: set[_ThreadKey] = set()
        self._closed = False
        self._telemetry = Telemetry(tracer_provider=tracer_provider, meter_provider=meter_provider)
        self._namer = (
            None
            if naming is None
            else ChatNamer[AppDepsT](
                naming,
                app=app,
                agent_name=agent_name,
                answers=partial(self._resolved, naming=True),
                telemetry=self._telemetry,
            )
        )

    async def execute(
        self, workspace: Workspace, command: Command | StopRun, *, command_id: str
    ) -> CommandResult:
        """Carry out a command the way every surface should, once per ``command_id``.

        Messages and answers go through :meth:`send` and :meth:`answer`, so they start, steer
        and resume runs; ``stop_run`` stops a run of this workspace that runs in this process;
        everything else, notices included, is committed as-is. A rejection is the result, not
        raised.

        A command is known by its tenant, workspace, sender (the handle's actor, as a
        participant) and ``command_id``. The first time, it is carried out and its result is
        remembered. A repeated id returns the remembered result and carries nothing out,
        whatever command it comes with, so a retry is safe on every surface.
        """
        if "\x00" in command_id:  # remembered under no key: storage can't hold it (ADR-0064)
            refused = ValidationFailed("text cannot hold a NUL character", [])
            return CommandResult(command_id=command_id, ok=False, rejection=refused.payload())
        key = CommandKey(
            tenant_id=workspace.tenant_id,
            workspace_id=workspace.workspace_id,
            participant=workspace.actor.participant,
            command_id=command_id,
        )
        if (remembered := await self._results.get(key)) is not None:
            return remembered
        try:
            outcome = await self._carry_out(workspace, command)
        except Rejection as rejection:
            result = CommandResult(command_id=command_id, ok=False, rejection=rejection.payload())
        else:
            result = CommandResult(command_id=command_id, ok=True, outcome=outcome)
        await self._results.put(key, result)
        return result

    async def send(
        self,
        workspace: Workspace,
        thread_id: ThreadId,
        content: str,
        *,
        message_id: MessageId | None = None,
        model: str | None = None,
    ) -> Sent:
        """Post a message as the workspace handle's actor, and ask for the thread's next turn.

        A ``model`` is the one to answer with, if this message starts a turn (ADR-0097): one
        that joins a running turn is answered by the turn's model. A model the sender may not
        use, or the host doesn't know, is not refused here: the turn answers with the agent's
        own, and a notice says so.

        Raises:
            InvalidState: If ``message_id`` is already used in the workspace; nothing is done.
            ThreadFull: If the thread is known to be too full for the message (ADR-0115), which is
                an ``InvalidState`` too; nothing is done. A message that joins a running turn, or
                answers a paused one, is never refused for that.
            Forbidden: If ``authorize`` refuses the message, or the turn it would start, as
                the agent acting for the sender (ADR-0057); nothing is done.
        """
        message = PostMessage(
            thread_id=thread_id,
            content=content,
            message_id=message_id or new_message_id(),
            model=model,
        )
        await _check_starting(workspace, thread_id)
        refusal = await self._refusal(workspace, message)
        posted = await workspace.commit(message, refusal=refusal)
        return _sent(posted, await self._ask(_runner(workspace, thread_id), thread_id, posted.seq))

    async def ask(self, workspace: Workspace, thread_id: ThreadId) -> RunHandle | None:
        """Ask for the thread's next turn, for whatever its log has that no turn has taken.

        :meth:`send` asks once it has committed its message. A caller whose ask may have been
        lost, because its process stopped between the two, asks again here: a retried send
        finds its message id used (ADR-0064). It is asked as :meth:`send` is, as the agent
        acting for the handle's actor. With nothing untaken, it does nothing.

        Raises:
            Forbidden: If ``authorize`` refuses the turn it would start.
        """
        await _check_starting(workspace, thread_id)
        runner = _runner(workspace, thread_id)
        return await self._ask(runner, thread_id, await runner.head_seq())

    async def answer(self, workspace: Workspace, command: AnswerDeferred) -> Sent:
        """Answer one of a paused run's requests, resuming the run once all are answered.

        An approval the enforcer asked is answered in the store first, as the person the
        handle's actor is, bound to the arguments the request shows by their digest, with the
        answer, if it is text, as the reason (ADR-0101). The store's refusal is the answer's. One
        settled already, as on another surface, is refused with how it was settled, and the
        thread takes that.

        Raises:
            Forbidden: If the actor isn't a person, neither artifactr nor the store lets them
                answer it, or they approve a call about an artifact hidden from them.
            InvalidState: If the approval was settled already, or the Runner keeps no store.
            NotFound: If the store has no such approval.
        """
        # The sender is asked as it answers, not as it reads runs. The run says which thread it is.
        run = await workspace.lend(_RUNNER).run(command.run_id)
        runner = _runner(workspace, run.thread_id)
        request = _open(run, command.tool_call_id)
        if (
            request is not None
            and command.approved
            and seen_request(request, await workspace.hidden()).withheld
        ):
            raise Forbidden("you may not see what this call is about, so you can't approve it")
        approval = None if request is None else request.approval
        if request is not None and approval is not None and command.approved is not None:
            await self._answer_approval(workspace, run, request, approval, command)
        try:
            answered = await workspace.commit(command)
        except InvalidState:
            if approval is None or command.tool_call_id not in (await runner.run(run.id)).answers:
                raise
            answered = Recorded()  # the store's answer, as the Runner followed it, came first
        return _sent(answered, await self.resume(workspace, command.run_id))

    async def _answer_approval(
        self,
        workspace: Workspace,
        run: Run,
        request: DeferredRequest,
        approval: str,
        command: AnswerDeferred,
    ) -> None:
        """Answer the approval a request waits on in the store, as the handle's person."""
        if self._approvals is None:
            raise InvalidState(f"approval {approval} is answered where the application keeps them")
        actor = workspace.actor
        if not isinstance(actor, UserActor):
            raise Forbidden("an approval is answered by a person")
        await workspace.check(Access(action=_ANSWER, thread_id=run.thread_id))
        reason = command.answer.strip() if isinstance(command.answer, str) else ""
        answer = Answer(
            approved=bool(command.approved),
            arguments_digest=arguments_digest(request.args),
            surface=self._surface,
            reason=reason or None,
        )
        try:
            await self._approvals.answer(approval, answer, subject=Subject(id=actor.id))
        except NotPending as settled:  # answered first, expired or withdrawn: the thread takes it
            await self._settle(_runner(workspace, run.thread_id), run, request, settled.approval)
            await self.resume(workspace, run.id)
            raise InvalidState(str(settled)) from None
        except NotAnAnswerer as refused:
            raise Forbidden(str(refused)) from None
        except UnknownApproval:
            raise NotFound("approval", approval) from None
        except ApprovalError as refused:  # an answer to other arguments than the store's
            raise InvalidState(str(refused)) from None

    def _follow(self, runner: Workspace, run: Run) -> None:
        """Follow each approval a paused run waits on in the store, until it is settled.

        Each has one follower in this process; :meth:`aclose` cancels them.
        """
        store = self._approvals
        if store is None or self._closed:
            return
        for request in run.pending:
            approval = request.approval
            if approval is None or request.tool_call_id in run.answers:
                continue
            if approval not in self._follows:
                follower = asyncio.create_task(
                    self._settle_when_answered(store, runner, run, request, approval),
                    context=contextvars.Context(),
                )
                self._follows[approval] = follower

    async def _settle_when_answered(
        self,
        store: Approvals,
        runner: Workspace,
        run: Run,
        request: DeferredRequest,
        approval: str,
    ) -> None:
        """Once the store settles an approval a run waits on, commit it and resume the run."""
        try:
            async for seen in store.watch(approval):
                if seen.state != "pending":
                    await self._settle(runner, run, request, seen)
                    await self.resume(runner, run.id)
        except Exception:
            logger.exception(
                "following approval %s of run %s failed; an answer in its thread resumes it",
                approval,
                run.id,
            )
        finally:
            self._follows.pop(approval, None)

    async def _settle(
        self, runner: Workspace, run: Run, request: DeferredRequest, approval: Approval
    ) -> None:
        """Commit in the thread how the store settled the approval a request waits on.

        It is committed as the person who answered it, which the log then says; one that expired
        or was withdrawn, or that a service principal answered, as the person it was asked for.
        One the thread refuses that person is committed as the Runner. Whoever answered, the run
        goes on for whom it asked (ADR-0107). One answered in the thread already is left as it is.
        """
        given = approval.answer
        command = AnswerDeferred(
            run_id=run.id,
            tool_call_id=request.tool_call_id,
            answer=_settled(approval),
            approved=approval.state == "approved",
        )
        by = given.by.id if given is not None and not given.by.service else None
        person = by or _person(approval.asked_by)
        with contextlib.suppress(InvalidState):  # answered in the thread already
            try:
                if person is None:
                    raise Forbidden("no one to answer it as")
                await runner.acting_in(UserActor(id=person), run.thread_id).commit(command)
            except Forbidden:
                await runner.commit(command)

    async def resume(self, workspace: Workspace, run_id: RunId) -> RunHandle | None:
        """Ask for the thread's next turn, which resumes a paused run whose requests are answered.

        The turn is whatever the thread's log calls for, as for a message: the thread's oldest
        message that no turn has taken answers the run's open requests, if it has any, and
        otherwise goes to the resumed run with any later ones. With nothing asked of the thread
        that no turn has taken, it does nothing.
        """
        run = await workspace.run(run_id)
        runner = _runner(workspace, run.thread_id)
        return await self._ask(runner, run.thread_id, await runner.head_seq())

    async def recover(self, workspace: Workspace) -> list[RunHandle]:
        """Take the turns the workspace was asked for, and end the runs a dead process left.

        Call it for each workspace as the application starts. A process that died holding a
        thread, or between an ask and its claim, left what was asked for no one to take
        (ADR-0070). A thread whose dead holder's claim has not lapsed yet is looked at again
        once it could have. Give it a keeper's handle
        (:meth:`~artifactr.workspace.Workspaces.keeper`), which finds what was left in every
        chat. It acts as the Runner, as a hand-over does, and asks nothing of the
        handle's actor; a thread hidden from the Runner is not swept. A thread whose turn fails
        to start is logged, and the others are still taken. A closed runner takes none. Returns
        the runs it started.

        A run left ``running`` by a process that died is recorded as failed, ``abandoned``,
        once its thread can be claimed, as the thread's next turn would record it (ADR-0095):
        until then every client is told the run is active. Its usage went with its process, so
        it has none. A thread claimed by another, as a dead process's thread still is until its
        claim lapses, is swept again once, ``look_again_after`` later; a live holder's is left
        to it, as it records its own run's end.
        """
        listing = workspace.lend(_RUNNER)
        taken = [
            await self._take_or_log(_runner(listing, thread.id), thread.id)
            for thread in await listing.threads()
        ]
        for run in await listing.runs(status="running"):
            runner = _runner(listing, run.thread_id)
            await self._sweep(runner, run.id, run.thread_id, again=True)
        for run in await listing.runs(status="paused"):
            self._follow(_runner(listing, run.thread_id), run)
        return [handle for handle in taken if handle is not None]

    async def _sweep(
        self, runner: Workspace, run_id: RunId, thread_id: ThreadId, *, again: bool
    ) -> None:
        """Record a thread's run a dead process left as abandoned, once the thread can be claimed.

        With ``again``, a thread another claim holds is swept once more ``look_again_after``
        later, by when a dead holder's claim has lapsed; :meth:`aclose` cancels the wait.
        """
        if self._closed or run_id in self._runs:
            return  # a closed runner, or this process's own run, which records its end
        try:
            claim = runner.claim_thread(thread_id, holder=new_id("claim"), ttl=self._claim_ttl)
            async with claim:
                await _abandon(runner, thread_id)
        except ThreadBusy:
            if again:
                look = asyncio.create_task(self._sweep_again(runner, run_id, thread_id))
                self._looks.add(look)
                look.add_done_callback(self._looks.discard)

    async def _sweep_again(self, runner: Workspace, run_id: RunId, thread_id: ThreadId) -> None:
        await asyncio.sleep(self._look_again_after.total_seconds())
        try:
            await self._sweep(runner, run_id, thread_id, again=False)
        except Exception:
            logger.exception("sweeping thread %s for run %s failed", thread_id, run_id)

    async def stop(self, run_id: RunId) -> bool:
        """Cancel a run of this process. Returns whether there was one to stop.

        It asks nothing: callers check. ``execute`` asks ``artifactr:stop_run`` before it stops
        a run for a client.
        """
        handle = self._runs.get(run_id)
        if handle is None:
            return False
        handle.task.cancel()
        await asyncio.gather(handle.task, return_exceptions=True)
        return True

    async def drain(self) -> None:
        """Wait until no run of this process is handing its thread over, and no chat is being named.

        A run that ends hands its thread over in the background (ADR-0055): it starts the
        thread's next turn if a message or an answer asked for one meanwhile. This waits until
        none is pending, not for the turns they start. :meth:`aclose` cancels them instead; a
        hand-over it cancels ends this wait, rather than raising here. It does not wait for a
        claimant that another holder's claim refused to look again, ``look_again_after`` on. A
        job that names a new chat (ADR-0123) is waited for too, up to its deadline.
        """
        while pending := [
            task
            for task in (*self._handovers, *(self._namer.pending() if self._namer else ()))
            if not task.done()
        ]:
            await asyncio.gather(*pending, return_exceptions=True)

    async def aclose(self) -> None:
        """Stop every run of this process, wait for them to end, and start no more."""
        self._closed = True
        tasks: list[asyncio.Task[Any]] = [handle.task for handle in self._runs.values()]
        tasks += self._handovers
        tasks += self._looks
        tasks += self._follows.values()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._namer is not None:
            await self._namer.aclose()

    def watch(self, run_id: RunId) -> AsyncIterator[LiveFrame]:
        """Yield a run's live frames from now until it ends."""
        return self.live.watch(run_id)

    def running(self, thread_id: ThreadId) -> RunHandle | None:
        """Return this process's run in a thread, if there is one.

        A run is forgotten as its task's done callbacks run, the loop's turn after the task is
        done, and before anything awaiting the task resumes.
        """
        return next((h for h in self._runs.values() if h.thread_id == thread_id), None)

    async def compact(self, workspace: Workspace, command: CompactThread) -> Recorded:
        """Leave a thread's old tool results out of what its agent is sent, from its next request.

        Where to cut needs the thread's history, which core doesn't read, so it is worked out
        here, once, and committed with the command (ADR-0110). The newest part stays whole, as
        much of it as ``compact:keep`` says (ADR-0116). Nothing is deleted, and nothing about a
        run changes: an active run reads the thread at each request, so it takes the compaction
        from its next, and a paused run's answer still matches its call.

        Raises:
            NotFound: If the thread is missing, or hidden from the caller.
            Forbidden: If the caller may not compact it.
            InvalidState: If there is nothing to clear, or nothing new since the last compaction.
        """
        # What it finds is kept in the thread, so it is found as the thread's own work is.
        workspace = workspace.acting_in(workspace.actor, command.thread_id)
        thread = await workspace.thread(command.thread_id)
        await workspace.check(Access(action=_COMPACT, thread_id=thread.id))
        runs = await workspace.runs(thread_id=thread.id)
        asked = runs[-1].model if runs else None
        context = await workspace.thread_context(thread.id, model=asked)
        saved = await workspace.history(thread.id)
        what = Compactable(thread, saved, context, command.compaction_id)
        never = thread.compaction is None or thread.compaction.whole
        nothing = NOTHING_TO_CLEAR if never else NOTHING_NEW
        if what.covers is None and what.clearing is None:
            raise InvalidState(nothing)
        ids = await known(workspace)
        model = self._model_of(asked)
        written = (
            None
            if what.covers is None
            else await self._written(
                workspace, thread, what.chunks, what.covers, ids, model=model, note=command.note
            )
        )
        if written is not None and not written.lines:
            await _runner(workspace, thread.id).save_cursor(_unkept(thread), what.newest_old)
        cut = what.cut(written, await carried(workspace, thread, ids))
        if cut is None:
            assert written is not None, "with no summary asked for, clearing was found above"
            raise InvalidState(f"{nothing}, and no summary was kept: {written.reason}")
        return await workspace.commit(command, cut=cut)

    async def edit_summary(self, workspace: Workspace, command: EditSummary) -> Recorded:
        """Take lines out of a thread's summary, and add a person's own (ADR-0117).

        How long the thread is before and after needs its history, so it is worked out here and
        committed with the command. No model is asked. An active run reads the thread at each
        request, so it takes the edit from its next.

        Raises:
            NotFound: If the thread or a line is missing, or hidden from the caller.
            Forbidden: If the caller may not compact the thread, or is no person.
            SummaryUnchanged: If the version isn't the one in effect, nothing is summarized, a
                line isn't the caller's to take out, or there is no room for those added.
        """
        now = datetime.now(UTC)
        actor, was = await self._changes(workspace, command.thread_id)
        cut = Cut(tokens_before=0, tokens_after=0, at=now)
        if was is not None and was.compaction_id == command.of:
            version = edited(was, command, by=actor, at=now)
            cut = await self._measured(workspace, command.thread_id, was, version)
        return await workspace.commit(command, cut=cut)

    async def undo_compaction(self, workspace: Workspace, command: UndoCompaction) -> Recorded:
        """Put back what a thread's agent read before a compaction, or a change of one (ADR-0117).

        No model is asked. The next request begins as one did under that version, so a provider's
        cache that still has that start serves it.

        Raises:
            NotFound: If the thread or the version is missing, or the thread hidden from the caller.
            Forbidden: If the caller may not compact the thread, or is no person.
            SummaryUnchanged: If the version it is of isn't the one in effect, or the one to put
                back is; or if it makes the thread longer while a turn is under way, past what it
                could answer in, or so long that it would be compacted by itself again.
        """
        thread_id = command.thread_id
        _, was = await self._changes(workspace, thread_id)
        cut, back = Cut(tokens_before=0, tokens_after=0), None
        if was is not None and was.compaction_id == command.of:
            if command.to is not None:
                back = await _runner(workspace, thread_id).version(thread_id, command.to)
                if back is None:
                    raise NotFound("compaction", command.to)
            cut = await self._measured(workspace, thread_id, was, restored(back, command))
        return await workspace.commit(command, cut=cut)

    @staticmethod
    async def _changes(
        workspace: Workspace, thread_id: ThreadId
    ) -> tuple[UserActor, Compaction | None]:
        """Who may change what a thread's agent reads, and the version in effect.

        The version is as far as the Runner may read it, whatever of it is hidden from them: it is
        measured whole.
        """
        await workspace.thread(thread_id)
        await workspace.check(Access(action=_COMPACT, thread_id=thread_id))
        if not isinstance(workspace.actor, UserActor):
            raise Forbidden("what a thread's agent reads of it is changed by a person")
        thread = await _runner(workspace, thread_id).thread(thread_id)
        return workspace.actor, thread.compaction

    async def _measured(
        self, workspace: Workspace, thread_id: ThreadId, was: Compaction, version: Compaction
    ) -> Cut:
        """What it does to a thread's size to read it by another version than the one in effect."""
        history = repair_messages(await load_history(workspace, thread_id))
        before, after = (
            message_tokens(view(history, each, search=True)) for each in (was, version)
        )
        runs = await workspace.runs(thread_id=thread_id)
        asked = runs[-1].model if runs else None
        _, kept = await workspace.kept_context(thread_id, model=asked)
        latest = await workspace.thread_context(thread_id, model=asked)
        return Cut(
            tokens_before=before,
            tokens_after=after,
            at=datetime.now(UTC),
            room=takes_more(kept, after - before),
            compacts=would_compact(latest, after - before),
            busy=any(run.status == "running" for run in runs),
        )

    async def _make_room(self, turn: "_Turn", session: Session[AppDepsT]) -> None:
        """Compact the thread before its turn's first request, if it is due (ADR-0114).

        Whatever goes wrong, the turn goes on: only a stop, which stops both, gets out of here.
        The thread's setting asks for it, not the turn's author, who may post and not compact: so
        it is recorded as a step of the turn, by the Runner. That it may is asked before a model
        is, whose answer would otherwise be paid for and refused.
        """
        workspace, thread_id = session.workspace, session.thread_id
        try:
            assert isinstance(turn.prompt, str), "a new turn's prompt is its message"
            context = await workspace.thread_context(thread_id, model=turn.model)
            message = estimate_tokens(turn.prompt)
            due = compaction_due(context, message=message)
            if due is not None:
                recording = Access(action="artifactr:record", thread_id=thread_id)
                await _runner(workspace, thread_id).check(recording)
                full = await self._fullness(workspace, thread_id, turn.prompt, turn.model)
                await self._compact_itself(turn, session, context, due, full, message)
        except Exception:
            logger.exception(
                "compacting thread %s by itself failed, and its turn goes on without", thread_id
            )

    async def _compact_itself(
        self,
        turn: "_Turn",
        session: Session[AppDepsT],
        context: ThreadContext,
        due: CompactionDue,
        full: Fullness | None,
        message: int,
    ) -> None:
        """Compact a thread that is due, if there is a cut that is worth it.

        The Runner commits it, fenced by the turn's claim on the thread.
        """
        thread = await session.workspace.thread(session.thread_id)
        saved = await session.workspace.history(thread.id)
        command = CompactThread(thread_id=thread.id)
        what = Compactable(thread, saved, context, command.compaction_id, message=message)
        cut = await self._worth_it(turn, session, due, full, thread, what)
        if cut is None:
            return
        went_by = AutomaticCompaction(
            run_id=session.run_id,
            used_tokens=due.used,
            start_tokens=due.start,
            maximum_tokens=due.maximum,
        )
        await _runner(session.workspace, thread.id).commit(
            command,
            cut=cut.model_copy(update={"automatic": went_by}),
            claim=session.delivered.claim,
        )

    async def _worth_it(
        self,
        turn: "_Turn",
        session: Session[AppDepsT],
        due: CompactionDue,
        full: Fullness | None,
        thread: Thread,
        what: Compactable,
    ) -> Cut | None:
        """The cut to make in a thread that is due, or ``None`` where none is worth it.

        Clearing alone, where that is enough, asks no model. Otherwise one is asked only where a
        summary could be enough, and only once a tenth of the maximum has grown old since one was
        last asked: that it is about to be is saved first, so neither a model that fails nor a
        process that dies has it asked again at every turn.

        Where the thread is too ``full`` for the turn's message, the choice is between a request
        and a message that can't be answered, so what counts is whether that fits (ADR-0115). One
        is then asked for whenever it was last, unless the one that was needed came to nothing.

        What the model reads is what the turn's author may see, and it is the turn's own model.
        """
        if due.leaves_room(what.cleared):
            return what.clearing
        workspace, runner = session.workspace, _runner(session.workspace, thread.id)
        asks = what.covers is not None and due.leaves_room(what.at_best)
        if full is None:
            asks = asks and what.grown_since(await runner.cursor(_tried(thread))) >= due.tenth
        elif asks or not full.clears:
            asks = full.sums and not full.unkept
        if not asks or what.covers is None:
            return what.clearing if full is not None and full.clears else None

        def enough(cut: Cut | None) -> bool:
            freed = what.frees(cut)
            return freed >= due.tenth or (full is not None and full.full.fits(freed))

        ids = await known(workspace)
        await runner.save_cursor(_tried(thread), what.newest_old)
        await self.live.send(LiveFrame(run_id=session.run_id, event=Compacting()))
        try:
            written = await self._written(
                workspace, thread, what.chunks, what.covers, ids, model=turn.resolved
            )
        finally:
            await self.live.send(LiveFrame(run_id=session.run_id, event=Compacting(done=True)))
        cut, wrote = what.cut(written, await carried(workspace, thread, ids)), len(written.lines)
        if written.lines and not enough(cut):
            reason = "the summary was too long to make room"
            written = replace(written, lines=(), left_out=(), reason=reason)
            cut = what.cut(written)
        if full is not None and not written.lines:
            await runner.save_cursor(_unkept(thread), what.newest_old)
        if enough(cut):
            return cut
        # The log of the thread says nothing of it, since nothing took effect: say why here, in
        # counts and never in anyone's words. An error's own text was logged as it was raised.
        logger.warning(
            "thread %s: a summary was asked for by itself and nothing came of it: %s "
            "(%d lines passed the checks; dropped: %s)",
            thread.id,
            written.reason.partition(":")[0],
            wrote,
            dict(Counter(line.reason for line in written.dropped)),
        )
        return None

    # ─── a thread too full for a message (ADR-0115) ───────────────────────────

    async def _refusal(self, workspace: Workspace, message: PostMessage) -> ThreadFull | None:
        """Why the thread can't take a message, if it is known to be too full for it.

        It is asked as its turn would be, as the agent acting for the sender, and for the model
        that would answer. Whatever goes wrong, the message goes through: its turn looks again.
        """
        thread_id = message.thread_id
        agent = AgentActor(thread_id=thread_id, on_behalf_of=acting_for(workspace.actor))
        try:
            answers, _ = await self._answers(_runner(workspace, thread_id), agent, message.model)
            model = None if answers is None else message.model
            full = await self._fullness(
                workspace.acting_in(agent, thread_id), thread_id, message.content, model
            )
            if full is None or not full.refuses or await self._busy(workspace, thread_id):
                return None
            return ThreadFull(
                thread_id,
                full.full,
                full.limits,
                compacting=full.compacting,
                ways=[way async for way in self._ways(workspace, thread_id, full)],
            )
        except NotFound:
            return None  # the commit says so
        except Exception:
            logger.exception(
                "whether thread %s is full couldn't be told, so its message goes through",
                thread_id,
            )
            return None

    async def _fullness(
        self, acting: Workspace, thread_id: ThreadId, content: str, model: str | None
    ) -> Fullness | None:
        """Whether a thread is too full for a message, where that is known, and what could help.

        A thread compacted since its last count isn't known to be, since what a compaction freed is
        an estimate: so compacting always lets the next message through, whose request counts the
        thread again.
        """
        message = estimate_tokens(content)
        usage, context = await acting.kept_context(thread_id, model=model)
        if usage.compacted or full_for(context, message) is None:
            return None
        thread, saved = await acting.thread(thread_id), await acting.history(thread_id)
        what = Compactable(thread, saved, context, message=message)
        unkept = await _runner(acting, thread_id).cursor(_unkept(thread))
        return what.fullness(usage, context, message, unkept=unkept)

    async def _busy(self, workspace: Workspace, thread_id: ThreadId) -> bool:
        """Whether a message joins a turn that is under way, or answers a paused one."""
        if self.running(thread_id) is not None:
            return True
        runner = _runner(workspace, thread_id)
        return bool(
            await runner.runs(thread_id=thread_id, status="running")
            or await runner.runs(thread_id=thread_id, status="paused")
        )

    @staticmethod
    async def _ways(
        workspace: Workspace, thread_id: ThreadId, full: Fullness
    ) -> AsyncIterator[WayOut]:
        """What the handle's actor may do in a full thread so that it takes their message."""
        if full.compacting:
            try:
                await workspace.check(Access(action=_COMPACT, thread_id=thread_id))
                yield "compact"
            except Forbidden:
                pass
        limits = full.limits
        if full.raisable and limits.model is not None:
            higher = SetThreadSetting(
                thread_id=thread_id,
                key="context-max",
                model=limits.model,
                value=full.full.needed,
            )
            if await workspace.may_set(higher):
                yield "raise_maximum"
        if full.by_itself and not limits.compact_auto.value:
            on = SetThreadSetting(thread_id=thread_id, key="compact:auto", value=True)
            if await workspace.may_set(on):
                yield "turn_on_automatic"

    async def _least(self, workspace: Workspace, command: SetThreadSetting) -> BelowLeast | None:
        """Why a thread's own maximum can't be that low, where the least that would do is known.

        It is asked only of one that lowers it: raising a maximum is a way out, however little.
        Where nothing in the thread's reach would do, there is no least to name, and the maximum is
        read as no lower than what the thread can be brought to.
        """
        thread_id, value = command.thread_id, command.value
        if command.key != "context-max" or not isinstance(value, int):
            return None
        agent = AgentActor(thread_id=thread_id, on_behalf_of=acting_for(workspace.actor))
        acting = workspace.acting_in(agent, thread_id)
        try:
            usage, context = await acting.kept_context(thread_id, model=command.model)
            if usage.compacted or context.limits is None or context.limits.unread:
                return None
            most = context.limits.context_max
            if context.fill.basis != "measured" or (most.value is not None and value >= most.value):
                return None
            thread, saved = await acting.thread(thread_id), await acting.history(thread_id)
            what = Compactable(thread, saved, context, least=True)
            unkept = await _runner(workspace, thread_id).cursor(_unkept(thread))
        except NotFound:
            return None  # the commit says so
        except Exception:
            logger.exception(
                "the least maximum of thread %s couldn't be told, so it is set", thread_id
            )
            return None
        summed = what.readable(context) and not what.unkept(unkept, value)
        used = what.carried(usage) + usage.changed_tokens
        left = max(used - (what.at_best if summed else what.cleared), 0)
        least = least_maximum(left, replies=3)  # a summary, a message, and its reply
        if value >= least or (most.ceiling is not None and most.ceiling < least):
            return None
        return BelowLeast(command.key, model=command.model, least=least)

    async def _written(
        self,
        workspace: Workspace,
        thread: Thread,
        chunks: Sequence[Sequence[ModelMessage]],
        covers: Cover,
        ids: Mapping[ArtifactId, Collection[str]],
        *,
        model: Model | None,
        note: str = "",
    ) -> Written:
        """Ask ``model`` for a summary of what is newly covered, and check what it says.

        The request is the thread's own next request, with the compaction in effect still applied
        and one instruction at its end, so a cache holds all but that message (ADR-0112). It is
        asked outside any transaction, no tool of its answer is run, and nothing is recorded as a
        run. Whatever goes wrong is a reason, not a failure: clearing alone is what is left.

        Each line is recorded with the artifacts its quote is of, and with all that the model had
        read, by ``ids``: every artifact the person who compacts may read, and what names it. The
        artifacts the turns show that are hidden from that person are recorded too: no line is of
        them, and whoever may see one is told so.
        """
        if covers.run_id is None:
            return Written(reason=covers.reason)
        session = Session[AppDepsT].start(
            workspace,
            thread.id,
            app=self._app,
            agent_name=self._agent_name,
            on_behalf_of=acting_for(workspace.actor),
            summary=True,
        )
        history = repair_messages([message for chunk in chunks for message in chunk])
        hidden = await hidden_from(session.workspace, history)
        withheld = await _naming(session.workspace, session.thread_id)
        # As the thread's turns send it: once it has been compacted its summary says it can look up.
        sent = view(history, thread.compaction, hidden, search=thread.compaction is not None)
        at = boundary_index(sent, covers.run_id)
        if at is None:
            return Written(reason="the message the summary ends at is not one the model is sent")
        covered = sent[:at]
        asked = instruction(note, listed(covered), earlier=is_summary(sent[0]))
        name = model or self._agent.model
        label = getattr(name, "model_name", "") if name is not None else ""
        limit = self._liveness.limits(label)[0]
        try:
            async with asyncio.timeout(limit):
                response, read = await self._answer(asked, session, history, thread.id, model)
        except Exception as error:
            logger.exception("thread %s: asking for a summary failed", thread.id)
            return Written(reason=f"the model failed: {redacted(str(error))}")
        usage = session.steps[-1] if session.steps else None
        used = None if usage is None else usage.model
        if response.tool_calls:
            return Written(
                reason="the model answered with a call to a tool, which is never carried out",
                model=used,
                usage=usage,
            )
        # Looked for off the event loop: every artifact is, in every message.
        shows = await asyncio.to_thread(ties, read, ids)
        found = sources(covered, await asyncio.to_thread(ties, covered, ids))
        had = {artifact for artifacts in shows.values() for artifact in artifacts}
        looked = rests_on_lookup(sent, thread.compaction)
        lines, dropped = check(response.text or "", found, had, looked=looked)
        # Where the model wrote nothing that can be kept, what needs no model still stands.
        reason = "" if lines else "no line the model wrote was kept"
        lines = [*lines, *replies(covered, lines)]
        ends = None if thread.compaction is None else thread.compaction.summarizes_to
        left_out = await asyncio.to_thread(unseen, history, ends, covers.run_id, withheld)
        return Written(
            lines=tuple(lines),
            dropped=tuple(dropped),
            left_out=left_out,
            reason=reason,
            model=used,
            usage=usage,
        )

    async def _answer(
        self,
        asked: str,
        session: Session[AppDepsT],
        history: list[ModelMessage],
        thread_id: ThreadId,
        model: Model | None,
    ) -> tuple[ModelResponse, list[ModelMessage]]:
        """The model's response to the thread's history and one more message, and no more.

        It stops at the response: the tool calls in it are not carried out. With it come the
        messages it was asked with, and what it was told of the workspace among them.
        """
        async with self._agent.iter(
            asked,
            model=model,
            deps=session,
            message_history=history,
            conversation_id=thread_id,
        ) as run:
            nodes = aiter(run)
            node = await anext(nodes)
            while not Agent.is_call_tools_node(node):
                node = await anext(nodes)  # a run that ends first raises: it is a failure
            return node.model_response, run.all_messages()

    def _model_of(self, name: str | None) -> Model | None:
        """The model a thread's latest run asked for, if the host knows it; else the agent's own."""
        if name is None or self._model_for is None:
            return None
        try:
            return self._model_for(name)
        except Exception:
            logger.exception("setting up model %r for a summary failed", name)
            return None

    async def _carry_out(self, workspace: Workspace, command: Command | StopRun) -> Outcome:
        match command:
            case PostMessage(kind="message"):
                sent = await self.send(
                    workspace,
                    command.thread_id,
                    command.content,
                    message_id=command.message_id,
                    model=command.model,
                )
                return sent.outcome
            case AnswerDeferred():
                return (await self.answer(workspace, command)).outcome
            case CompactThread():
                return await self.compact(workspace, command)
            case EditSummary():
                return await self.edit_summary(workspace, command)
            case UndoCompaction():
                return await self.undo_compaction(workspace, command)
            case SetThreadSetting():
                return await workspace.commit(
                    command, refusal=await self._least(workspace, command)
                )
            case StopRun():
                run = await workspace.run(command.run_id)  # it must belong to this workspace
                await workspace.check(Access(action="artifactr:stop_run", thread_id=run.thread_id))
                if not await self.stop(command.run_id):
                    raise NotFound("running run", command.run_id)
                return Recorded()
            case _:
                return await workspace.commit(command)

    # ─── turns, from the log (ADR-0055) ───────────────────────────────────────

    async def _ask(
        self, runner: Workspace, thread_id: ThreadId, seq: int | None
    ) -> RunHandle | None:
        """Ask for a turn for what is committed up to ``seq``, and take it if the thread is free.

        The ask is saved before the thread is claimed, so a run that holds the thread and
        refuses this claim sees it when it releases the thread, and hands the thread over.
        ``runner`` is a handle acting as the Runner, as every handle from here on is.
        """
        caller = trace.get_current_span().get_span_context()
        return await self._take(runner, thread_id, caller, ask=seq or 0)

    async def _take(
        self,
        workspace: Workspace,
        thread_id: ThreadId,
        caller: SpanContext | None,
        *,
        ask: int | None = None,
    ) -> RunHandle | None:
        """Start the turn the thread was asked for and no run has taken, if it is free.

        With ``ask``, it first saves that the log up to that ``seq`` asks for a turn. A claimant
        that starts nothing looks again once it has released the thread, since a command it
        refused meanwhile relies on it. Each round starts a turn, finds nothing asked, finds the
        thread busy, or records what it found as taken; one that does none of these, as when a
        paused run waits for a form, ends the claimant unless the cursors moved meanwhile. So it
        ends. One that is cancelled from its ask on hands the thread over as it propagates, as a
        run does: storage may have saved the ask of a call cut short. One that fails hands over
        only once it has read the cursors, with what it read, so a failure that persists never
        hands over without end. The turn links to ``caller``, or else to where the message or
        answer it carries out was committed.
        """
        read: tuple[int, int] | None = None  # the cursors, taken and asked, as it last read them
        try:
            if ask is not None:
                await workspace.save_cursor(_asked(thread_id), ask)
            while not self._closed:
                last = read
                read = (
                    await _taken_seq(workspace, thread_id),
                    await workspace.cursor(_asked(thread_id)),
                )
                taken, asked = read
                if asked <= taken or read == last:  # nothing asked, or nothing it can take
                    return None
                handle = await self._start(workspace, thread_id, caller)
                if handle is not None:
                    return handle
        except ThreadBusy:
            # A holder that lives hands the thread over as it releases it; one that died never
            # will, so this looks again once its claim could have lapsed.
            self._retake(workspace, thread_id)
            return None
        except (asyncio.CancelledError, Exception):  # any claim is released
            # A CancelledError raised while no one cancels the claimant, as a storage call's
            # own cancellation can be, is a failure like any other.
            claimant = asyncio.current_task()
            assert claimant is not None, "a claimant is a task"
            cancelled = claimant.cancelling() > 0
            if cancelled or read is not None:  # cancelled, it hands over whatever it read
                taken, asked = read or (0, 0)
                self._hand_over(workspace, thread_id, taken=taken, asked=asked, cancelled=cancelled)
            raise
        return None

    async def _start(
        self, workspace: Workspace, thread_id: ThreadId, caller: SpanContext | None
    ) -> RunHandle | None:
        """Claim the thread and start the turn the log calls for, if any.

        Raises:
            ThreadBusy: If another holder has the thread.
        """
        # Each claim has a holder of its own, so a run resuming cannot renew the claim its
        # pausing segment still holds. The writes that consume messages are fenced by it.
        claim = (thread_id, new_id("claim"))
        async with contextlib.AsyncExitStack() as stack:
            lost = await stack.enter_async_context(
                workspace.claim_thread(thread_id, holder=claim[1], ttl=self._claim_ttl)
            )
            await _abandon(workspace, thread_id)
            turn = None if self._closed else await self._plan(workspace, claim)
            if turn is None or self._closed:
                return None
            limit, used = await self._turn_requests(workspace, thread_id, turn)
            session = Session[AppDepsT].start(
                workspace,
                thread_id,
                app=self._app,
                run_id=turn.run_id,
                agent_name=self._agent_name,
                trigger=turn.trigger,
                watch_after=turn.watch_after,
                on_behalf_of=turn.on_behalf_of,
                message_ids=turn.message_ids,
                model=turn.model,
                # A run that goes on is no new turn (ADR-0114).
                make_room=partial(self._make_room, turn) if turn.deferred is None else None,
                turn_requests=limit,
                requests_used=used,
            )
            session.delivered.seq, session.delivered.cursor = turn.taken, _taken(thread_id)
            session.delivered.claim = claim
            held = stack.pop_all()  # the run's task holds the claim from here
        if caller is None:  # a hand-over: the turn links to what it carries out
            caller = parse_traceparent(turn.traceparent) or INVALID_SPAN_CONTEXT
        # Started eagerly, the task holds the claim before anything can cancel it, so a run
        # stopped at once still releases the thread.
        # A new chat is named beside its first turn, or once that turn's answer has ended where
        # the application says one server answers both (ADR-0123).
        naming = self._naming_of(workspace, thread_id, turn, caller)
        after = naming is not None and self._namer_after()
        if naming is not None and not after:
            naming()
        task = asyncio.Task(
            self._run(held, lost, session, turn, caller, naming, after),
            loop=asyncio.get_running_loop(),
            eager_start=True,
        )
        handle = RunHandle(run_id=turn.run_id, thread_id=thread_id, task=task)
        self._runs[turn.run_id] = handle
        task.add_done_callback(lambda _: self._finished(handle))
        return handle

    async def _turn_requests(
        self, workspace: Workspace, thread_id: ThreadId, turn: "_Turn"
    ) -> tuple[int, int]:
        """The turn's limit of requests to the model, and what its earlier segments used of it.

        The limit is the setting's value for whom the turn acts for, as the turn begins (ADR-0119);
        a chat's own limits don't change it. A turn that resumes after a pause has used the
        requests of the segments before it, which their ``run_paused`` events count. Neither may
        fail the turn, as a failure before it takes its message would plan it again on every
        claim: what can't be read is logged, and the turn has lattice-core's default, and nothing
        used.
        """
        runner = _runner(workspace, thread_id)
        try:
            person = _person_of(turn.on_behalf_of)
            limit = await runner.turn_requests(person)
        except Exception:
            logger.exception(
                "thread %s: the limit of requests for its turn couldn't be read, so it has %d",
                thread_id,
                DEFAULT_REQUESTS,
            )
            limit = DEFAULT_REQUESTS
        used = 0
        if turn.deferred is not None:
            try:
                used = await _requests_used(runner, thread_id, turn.run_id)
            except Exception:
                logger.exception(
                    "thread %s: the requests of run %s before its pause couldn't be counted",
                    thread_id,
                    turn.run_id,
                )
        return limit, used

    async def _plan(self, workspace: Workspace, claim: tuple[ThreadId, str]) -> "_Turn | None":
        """Decide, holding the thread, which turn carries out the oldest message not taken.

        With a paused run, that message is its reply: it answers the questions and declines the
        approvals left, and the run resumes. A form left open keeps it paused, as does an approval
        the enforcer asked, and a message posted while only those are open answers nothing and is
        not taken: it waits for their answers.
        A paused run whose requests are all answered resumes, with the messages not taken as its
        prompt. Otherwise the oldest message starts a run. The turn's watcher follows from there, so
        later messages reach it too. ``claim`` is the thread's, ``(thread_id, holder)``, which
        fences the reply's answers.
        """
        thread_id = claim[0]
        taken = await _taken_seq(workspace, thread_id)
        asked = await workspace.cursor(_asked(thread_id))
        if asked <= taken:
            return None  # what was asked for is taken
        # Read before the log, the head is covered by what the log read returns: every event
        # of the thread up to it, although the head itself may be another thread's.
        head = await workspace.head_seq()
        paused = await workspace.runs(thread_id=thread_id, status="paused")
        log = await workspace.read(after_seq=taken, threads={thread_id})
        through = max(log[-1].seq if log else taken, head)
        untaken = [envelope for envelope in log if _from_others(envelope, thread_id)]
        if paused:
            run = paused[-1]
            if run.all_answered:
                # It carries out the last answer, unless a resume that failed before it began took
                # the answers: then the oldest message not taken, or, with neither, nothing.
                answers = [e for e in log if isinstance(e.event, DeferredAnswered)]
                by = answers[-1] if answers else next(iter(untaken), None)
                author = await _resumed_for(workspace, run, by)
                turn = _resume(run, taken, asked, through, untaken, by, author)
                return await self._allowed(workspace, claim, turn)
            if untaken:
                reply = untaken[0]
                replier = workspace.acting_in(reply.actor, thread_id)
                try:
                    replied = await _reply(
                        replier, run, reply, cursor=(_taken(thread_id), reply.seq), claim=claim
                    )
                except Forbidden as refused:  # its author may not answer: the next message may
                    await self._refused(workspace, thread_id, reply.seq, refused)
                    return await self._plan(workspace, claim)
                run = await workspace.run(run.id)
                if not run.all_answered:
                    return None  # a form or an enforcer's approval is open: its answer resumes it
                if not replied:
                    return await self._plan(workspace, claim)  # answers came first
                turn = _resume(run, taken, asked, reply.seq, [], reply, reply.actor)
                return await self._allowed(workspace, claim, turn)
        elif untaken:
            first = untaken[0]
            assert isinstance(first.event, MessagePosted)
            turn = _Turn(
                run_id=new_run_id(),
                trigger="message",
                prompt=first.event.content,
                deferred=None,
                watch_after=first.seq,
                taken=taken,
                asked=asked,
                on_behalf_of=acting_for(first.actor),
                traceparent=first.traceparent,
                message_ids=(first.event.message_id,),
                model=first.event.model,
            )
            return await self._allowed(workspace, claim, turn)
        await workspace.save_cursor(_taken(thread_id), through)  # no message in it to carry out
        return None

    async def _allowed(
        self, workspace: Workspace, claim: tuple[ThreadId, str], turn: "_Turn"
    ) -> "_Turn | None":
        """The turn, if ``authorize`` lets its agent start it, acting for its author; else the next.

        A turn whose author may not start it would refuse its own start forever, so no message
        after it would run (ADR-0057). Nothing is recorded for it: the runner takes the log past
        it, ends a paused run it would have resumed as failed, and plans the next turn. Each
        refusal takes more of the log, or ends the run, so planning again ends.
        """
        thread_id = claim[0]
        agent = AgentActor(
            thread_id=thread_id,
            run_id=turn.run_id,
            name=self._agent_name,
            on_behalf_of=turn.on_behalf_of,
        )
        try:
            await workspace.acting_in(agent, thread_id).check(_starting(thread_id))
        except Forbidden as refused:
            if turn.trigger == "resume":
                ended = RunEnded(
                    run_id=turn.run_id,
                    thread_id=thread_id,
                    status="failed",
                    error=refused.message,
                    reason="forbidden",
                )
                await workspace.record(ended)
            await self._refused(workspace, thread_id, turn.watch_after, refused)
            return await self._plan(workspace, claim)
        turn = await self._with_model(workspace, agent, turn)
        if turn.trigger == "message" and await self._too_full(workspace, agent, turn):
            return await self._plan(workspace, claim)
        return turn

    async def _too_full(self, workspace: Workspace, agent: AgentActor, turn: "_Turn") -> bool:
        """Whether the thread is too full for a new turn's message, which is then passed over.

        A message is refused before it is posted (:meth:`_refusal`), but two may be sent at once,
        and a maximum lowered between. Its turn would then start full. The log is taken past it, so
        that it is planned once, and a notice says why it got no reply. The notice comes first: a
        process that dies between the two posts it once all the same, by its id.
        """
        thread_id = agent.thread_id
        assert isinstance(turn.prompt, str), "a new turn's prompt is its message"
        try:
            acting = workspace.acting_in(agent, thread_id)
            full = await self._fullness(acting, thread_id, turn.prompt, turn.model)
        except Exception:
            logger.exception(
                "whether thread %s is full couldn't be told, so its turn starts", thread_id
            )
            return False
        if full is None or not full.refuses:
            return False
        logger.warning("thread %s is full: it skips a turn through %d", thread_id, turn.watch_after)
        notice_id = f"notice-full-{thread_id}-{turn.watch_after}"
        await _notify(workspace, thread_id, too_full(full), message_id=notice_id)
        await workspace.save_cursor(_taken(thread_id), turn.watch_after)
        return True

    async def _with_model(self, runner: Workspace, agent: AgentActor, turn: "_Turn") -> "_Turn":
        """The turn with the model it asked for, or with the agent's own and a notice why.

        ``agent`` is the turn's agent, acting for its author, who must hold
        ``artifactr:use_model`` for the model; ``runner`` posts the notice. A model asked for
        and not used is never a silence (ADR-0097): the notice says what was asked, what
        answers instead, and what to do.
        """
        resolved, notice = await self._answers(runner, agent, turn.model, turn.inherited)
        if notice is None:
            return replace(turn, resolved=resolved)
        # One notice per turn, however often it is planned: a claim lost after posting it plans
        # the same turn, from the same place in the log, again.
        notice_id = f"notice-model-{turn.run_id}-{turn.watch_after}"
        await _notify(runner, agent.thread_id, notice, message_id=notice_id)
        return replace(turn, model=None)

    async def _answers(
        self, runner: Workspace, agent: AgentActor, name: str | None, inherited: bool = False
    ) -> tuple[Model | None, str | None]:
        """The model that answers where ``name`` was asked for, and the notice where it doesn't.

        No model is the agent's own: with no notice, because none was asked for.
        """
        model, why = await self._resolved(runner, agent, name)
        if why is None:
            return model, None
        notices = {
            "not chosen": model_not_chosen,
            "not allowed": model_not_allowed,
            "unknown": model_unknown,
            "unavailable": model_unavailable,
        }
        assert name is not None, "a model is missing only where one was asked for"
        return None, notices[why](name, inherited=inherited)

    async def _resolved(
        self, runner: Workspace, agent: AgentActor, name: str | None, *, naming: bool = False
    ) -> tuple[Model | None, Why | None]:
        """The model for ``name`` and why there is none: the check and the host's lookup.

        A turn's host failure is logged as an error with its text and traceback, and with the
        thread's id and the model's name: it is the operator's to fix. The naming job's is logged
        by its type alone, as the job's own failures are, since a chat may be private and the
        host's text, built where a chat is read, is not known to hold none of it.
        """
        if name is None:
            return None, None
        if self._model_for is None:
            return None, "not chosen"
        use = Access(action=USE_MODEL, thread_id=agent.thread_id, model=name)
        try:
            await runner.acting_in(agent, agent.thread_id).check(use)
        except Forbidden:
            return None, "not allowed"
        try:
            return self._model_for(name), None
        except LookupError:
            return None, "unknown"
        except Exception as error:
            # A host's failure falls back too: raised here, before the turn takes its
            # message, it would plan the same turn again on every claim.
            if naming:
                logger.warning(
                    "thread %s: setting up the naming model %r failed with %s",
                    agent.thread_id,
                    name,
                    type(error).__name__,
                )
                return None, "unavailable"
            # What the host's own code says, as a turn's always did: its configuration, such as a
            # missing key, and not what a person wrote (a name is one the host listed).
            logger.error(
                "thread %s: setting up model %r failed", agent.thread_id, name, exc_info=error
            )
            return None, "unavailable"

    @staticmethod
    async def _refused(
        workspace: Workspace, thread_id: ThreadId, through: int, refused: Forbidden
    ) -> None:
        """Take a thread's log through a message whose turn its author may not start.

        People are told: a notice says the message got no turn, and why, in their words, so a
        message that starts nothing is never a silence (ADR-0095). The log says the rest. A
        notice the runner may not post is logged, and the turn is still skipped.
        """
        logger.warning("thread %s skips a turn through %d: %s", thread_id, through, refused.message)
        await workspace.save_cursor(_taken(thread_id), through)
        await _notify(workspace, thread_id, NOT_TAKEN)

    def _namer_after(self) -> bool:
        """Whether naming waits for the turn's answer to end (``Naming.after_answer``)."""
        assert self._namer is not None, "only asked of a Runner that names"
        return self._namer.naming.after_answer

    def _naming_of(
        self, workspace: Workspace, thread_id: ThreadId, turn: "_Turn", caller: SpanContext
    ) -> Callable[[], None] | None:
        """What starts naming the chat, if this turn may: a message's turn, and not a resume.

        The agent is told nothing, and the turn waits for nothing: it is a job beside the turn,
        which asks the chat whether it is still unnamed (ADR-0123).
        """
        namer = self._namer
        if namer is None or turn.trigger != "message":
            return None
        author = turn.on_behalf_of
        runner = _runner(workspace, thread_id)

        def start() -> None:
            namer.start(runner, thread_id, author, caller)

        return start

    async def _run(
        self,
        claim: contextlib.AsyncExitStack,
        lost: asyncio.Event,
        session: Session[AppDepsT],
        turn: "_Turn",
        caller: SpanContext,
        named: Callable[[], None] | None = None,
        after: bool = False,
    ) -> AgentRunResult[Any]:
        run = asyncio.current_task()
        assert run is not None, "a run is a task"
        try:
            async with claim:
                stopping = asyncio.create_task(_cancel_when_lost(lost, run))
                self.live.open(session.run_id)  # a resumed run's turn streams again
                try:
                    return await self._turn(session, turn, caller)
                finally:
                    self.live.close(session.run_id)
                    stopping.cancel()
                    await asyncio.gather(stopping, return_exceptions=True)
        finally:
            # Once the answer has ended, however it ended, where it waited for it. Where it began
            # with the turn, again if a message joined the turn meanwhile, which the job that
            # began may not have read: "hi", and then what the chat is about.
            if named is not None and (after or session.delivered.joined):
                named()
            self._hand_over(
                _runner(session.workspace, session.thread_id),
                session.thread_id,
                taken=turn.taken,
                asked=turn.asked,
                cancelled=run.cancelling() > 0,
            )

    def _hand_over(
        self,
        workspace: Workspace,
        thread_id: ThreadId,
        *,
        taken: int,
        asked: int,
        cancelled: bool,
    ) -> None:
        """Once a claimant has released its thread, take the turn it was asked for meanwhile.

        ``taken`` and ``asked`` are what the claimant read before it held the thread. It runs in
        the background, in a context of its own, so the claimant's end does not wait for it and
        the turn it starts links to what it carries out.
        """
        if self._closed:
            return  # the thread's next claimant, in any process, carries it out
        handover = asyncio.create_task(
            self._take_over(workspace, thread_id, taken=taken, asked=asked, cancelled=cancelled),
            context=contextvars.Context(),
        )
        self._handovers.add(handover)
        handover.add_done_callback(self._handovers.discard)

    async def _take_over(
        self,
        workspace: Workspace,
        thread_id: ThreadId,
        *,
        taken: int,
        asked: int,
        cancelled: bool,
    ) -> None:
        """Take the thread's next turn, for what was asked and not taken, read after the release.

        A claimant whose task was cancelled, or a run that was stopped, hands over whatever was
        asked and not taken, since a command it refused may have asked before it read. One that
        failed and took nothing, even with a CancelledError no one asked for, hands over only
        what was asked after it read, so a failure that persists makes one turn per new command;
        a claimant that failed before it read hands nothing over. Neither can spin: only
        :meth:`aclose` cancels a hand-over, and it closes the runner first.
        """
        try:
            if self._approvals is not None:  # a run that paused on approvals waits for the store
                for run in await workspace.runs(thread_id=thread_id, status="paused"):
                    self._follow(workspace, run)
            took = await _taken_seq(workspace, thread_id) > taken
            if cancelled or took or await workspace.cursor(_asked(thread_id)) > asked:
                await self._take(workspace, thread_id, None)
        except Exception:
            logger.exception(
                "handing thread %s over failed; its next turn carries out what was sent",
                thread_id,
            )

    def _retake(self, workspace: Workspace, thread_id: ThreadId) -> None:
        """Look at a thread again once the claim that refused this claimant could have lapsed.

        ``look_again_after`` on, ``claim_ttl`` by default, a claim that refused this claimant has
        lapsed if its holder was dead by then. Otherwise the look is refused, as by a live holder
        or one with a longer ``claim_ttl``, and waits again, until what was asked is taken. A
        thread has one wait at a time in this process; :meth:`aclose` cancels every look.
        """
        key = (workspace.tenant_id, workspace.workspace_id, thread_id)
        if self._closed or key in self._waiting:
            return
        self._waiting.add(key)
        look = asyncio.create_task(
            self._take_again(workspace, thread_id, key), context=contextvars.Context()
        )
        self._looks.add(look)
        look.add_done_callback(self._looks.discard)

    async def _take_again(self, workspace: Workspace, thread_id: ThreadId, key: _ThreadKey) -> None:
        try:
            await asyncio.sleep(self._look_again_after.total_seconds())
        finally:
            self._waiting.discard(key)  # a refusal from here on waits again
        await self._take_or_log(workspace, thread_id)

    async def _take_or_log(self, workspace: Workspace, thread_id: ThreadId) -> RunHandle | None:
        """Take the thread's turn as the Runner's own work: no caller hears a failure, so log it."""
        try:
            return await self._take(workspace, thread_id, None)
        except Exception:
            logger.exception("taking thread %s's turn failed; its next command takes it", thread_id)
            return None

    async def _turn(
        self,
        session: Session[AppDepsT],
        turn: "_Turn",
        caller: SpanContext,
    ) -> AgentRunResult[Any]:
        """Run the agent once, as a turn: its own trace, linked to what started it."""
        workspace = session.workspace
        tenancy = {TENANT_ID: workspace.tenant_id, WORKSPACE_ID: workspace.workspace_id}
        attributes = {
            GEN_AI_OPERATION_NAME: "invoke_workflow",
            GEN_AI_WORKFLOW_NAME: "turn",
            LANGFUSE_OBSERVATION_TYPE: "chain",
            TURN_TRIGGER: session.trigger,
            **attribution(
                tenant_id=workspace.tenant_id,
                workspace_id=workspace.workspace_id,
                thread_id=session.thread_id,
                run_id=session.run_id,
                actor=session.on_behalf_of,
            ),
        }
        started = time.perf_counter()
        outcome: TurnOutcome = "failed"
        # The failed series is there before its first failure, at zero, so an increase over a
        # window counts that failure too: a series' first sample is no increase to Prometheus.
        failing = {**tenancy, TURN_TRIGGER: session.trigger, TURN_OUTCOME: "failed"}
        self._telemetry.add(TURNS, 0, failing)
        # A turn is its own trace (ADR-0035), so it starts from an empty context: nothing its
        # caller propagated, such as the Langfuse attributes of a run that sent its message,
        # reaches its spans.
        detached = otel_context.attach(otel_context.Context())
        try:
            with self._telemetry.tracer.start_as_current_span(
                "invoke_workflow turn",
                links=[Link(caller)] if caller.is_valid else None,
                attributes=attributes,
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                token = otel_context.attach(baggage.set_baggage(SESSION_ID, session.thread_id))
                try:
                    async with contextlib.AsyncExitStack() as scope:
                        if self._turn_context is not None:
                            await scope.enter_async_context(self._turn_context(session))
                        history = await load_history(workspace, session.thread_id)
                        if turn.deferred is None:  # a new run: close the calls left open
                            history = repair_messages(history)
                        assert session.turn_requests is not None, "the Runner gives each turn one"
                        left = max(session.turn_requests - session.requests_used, 0)
                        result = await self._agent.run(
                            turn.prompt,
                            usage_limits=TurnLimits(
                                request_limit=left, limit=session.turn_requests
                            ),
                            model=turn.resolved,
                            deps=session,
                            message_history=history,
                            deferred_tool_results=turn.deferred,
                            event_stream_handler=watched(forward_live(self.live), self._liveness),
                            conversation_id=session.thread_id,
                        )
                except asyncio.CancelledError:
                    outcome = "stopped"
                    await self._withdraw(session, _STOPPED)
                    raise
                except TurnRequestsReached:
                    # Stopped with its work kept, which is neither a failure, that raises an
                    # alert, nor a completion, that is judged (ADR-0119).
                    outcome = "stopped"
                    span.set_attribute(TURN_REASON, TURN_REQUESTS)
                    await self._withdraw(session, _LIMITED)
                    raise
                except Exception as error:
                    span.record_exception(error)
                    span.set_status(StatusCode.ERROR, str(error))
                    span.set_attribute(ERROR_TYPE, type(error).__qualname__)
                    await self._withdraw(session, _FAILED)
                    raise
                else:
                    paused = isinstance(result.output, DeferredToolRequests)
                    outcome = "paused" if paused else "completed"
                    return result
                finally:
                    otel_context.detach(token)
                    span.set_attribute(TURN_OUTCOME, outcome)
                    counted = {**tenancy, TURN_TRIGGER: session.trigger, TURN_OUTCOME: outcome}
                    self._telemetry.add(TURNS, 1, counted)
                    self._telemetry.record(TURN_DURATION, time.perf_counter() - started, counted)
                    self._submit(EndedTurn(session, outcome, span.get_span_context()), span)
        finally:
            otel_context.detach(detached)

    async def _withdraw(self, session: Session[Any], reason: str) -> None:
        """Withdraw each approval a run segment asked and won't pause on, as it stopped or failed.

        Nothing would take one, so it is withdrawn from the store rather than left for an
        approver to answer (lattice RFC-0011, ADR-0102). One settled already, as answered on
        another surface meanwhile, or that the store doesn't know, is left as it is; one the
        store fails to withdraw is logged, and expires at its deadline.
        """
        store = self._approvals
        if store is None:
            return
        for approval in sorted(session.asked):
            try:
                await store.withdraw(approval, reason)
            except (NotPending, UnknownApproval):
                pass
            except Exception:
                logger.exception(
                    "withdrawing approval %s of run %s failed; it expires at its deadline",
                    approval,
                    session.run_id,
                )

    def _submit(self, turn: EndedTurn, span: Span) -> None:
        """Hand an ended turn to each evaluator; a failing one is recorded, never raised."""
        for evaluator in self._evaluators:
            try:
                evaluator.submit(turn)
            except Exception as error:
                span.record_exception(error)

    def _finished(self, handle: RunHandle) -> None:
        if self._runs.get(handle.run_id) is handle:  # not if the run resumed in a new task
            del self._runs[handle.run_id]
        if not handle.task.cancelled():
            handle.task.exception()  # the capability recorded any failure; mark it retrieved


async def _abandon(workspace: Workspace, thread_id: ThreadId) -> None:
    """Record each run still ``running`` in a thread just claimed as failed, ``abandoned``.

    A run the Runner starts holds its thread's claim until it records its end, so a run still
    ``running`` when the thread is claimed again was left by a process that stopped.
    ``workspace`` acts as the Runner, which records it.
    """
    for run in await workspace.runs(thread_id=thread_id, status="running"):
        abandoned = RunEnded(
            run_id=run.id,
            thread_id=thread_id,
            status="failed",
            error=_ABANDONED,
            reason="abandoned",
        )
        with contextlib.suppress(InvalidState):  # it ended meanwhile
            await workspace.record(abandoned)


async def _cancel_when_lost(lost: asyncio.Event, run: "asyncio.Task[Any]") -> None:
    """Cancel a run once its thread claim is lost, before the claim's next holder abandons it."""
    await lost.wait()
    run.cancel()


async def _notify(
    workspace: Workspace, thread_id: ThreadId, notice: str, *, message_id: MessageId | None = None
) -> None:
    """Post a notice in a thread as the Runner; one it may not post is logged, not raised.

    With a ``message_id`` already used, the notice was posted before, so it is not posted again.
    """
    try:
        await workspace.post_message(thread_id, notice, kind="notice", message_id=message_id)
    except Rejection as rejection:
        if message_id is not None and isinstance(rejection, InvalidState):
            return  # its id is used: it was posted before
        logger.warning("thread %s: a notice was refused: %s", thread_id, rejection.message)


def _starting(thread_id: ThreadId) -> Access:
    """What starting a turn asks, as its agent acting for its author: to record ``run_started``."""
    return Access(action="artifactr:record", thread_id=thread_id)


async def _check_starting(workspace: Workspace, thread_id: ThreadId) -> None:
    """Ask whether the handle's actor may start the thread's turn, as the agent acting for it.

    Raises:
        Forbidden: If ``authorize`` refuses it.
    """
    acting = AgentActor(thread_id=thread_id, on_behalf_of=acting_for(workspace.actor))
    await workspace.acting_in(acting, thread_id).check(_starting(thread_id))


def _runner(workspace: Workspace, thread_id: ThreadId) -> Workspace:
    """A handle on the same workspace for the Runner's own work in a thread, checked as it."""
    return workspace.acting_in(_RUNNER, thread_id)


async def _naming(workspace: Workspace, thread_id: ThreadId) -> dict[ArtifactId, Collection[str]]:
    """The artifacts hidden from whom a summary is written for, each with the ids that name it.

    A call that proposed one returned the proposal's id alone, and who may not see the artifact
    can't see that the proposal is about it. So which are is asked as the Runner; where the
    application lets it read neither, an artifact is known by its own id.
    """
    hidden = (await workspace.hidden()).artifacts
    if not hidden:
        return {}
    try:
        ids = await known(_runner(workspace, thread_id))
    except Forbidden:
        logger.warning(
            "the runner may not read the artifacts and proposals of workspace %s, so a summary "
            "may not say that it leaves out one it knows only by a proposal",
            workspace.workspace_id,
        )
        ids = dict[ArtifactId, set[str]]()
    return {artifact: ids.get(artifact, {artifact}) for artifact in hidden}


def _sent(recorded: Recorded, run: RunHandle | None) -> Sent:
    """What a message or an answer did, with the run it started or resumed in its outcome."""
    run_id = None if run is None else run.run_id
    return Sent(recorded.model_copy(update={"run_id": run_id}), run)


@dataclass(frozen=True)
class _Turn:
    """A turn the log calls for: what to run, and from where in the thread's log."""

    run_id: RunId
    trigger: Trigger
    prompt: str | list[str] | None
    deferred: DeferredToolResults | None
    watch_after: int
    """The log up to this ``seq`` is the turn's input; its watcher delivers what follows."""
    taken: int
    """How far the thread's messages were taken before the turn."""
    asked: int
    """How far messages and answers had asked for a turn as it was planned."""
    on_behalf_of: UserActor | ExternalAgentActor | None
    """Whom the turn acts for: the author of the message or answer it carries out."""
    traceparent: str | None
    """Where the message or answer it carries out was committed."""
    message_ids: tuple[MessageId, ...]
    """The messages it carries out as it starts."""
    model: str | None = None
    """The model it asks for, by the host's name for it: its first message's, or, resumed, the
    reply's or else the run's. ``None`` for the agent's own (ADR-0097)."""
    resolved: Model | None = None
    """``model``, as the host's ``model_for`` gave it, once its author may use it."""
    inherited: bool = False
    """Whether ``model`` is the resumed run's own, its reply naming none."""


async def _resumed_for(workspace: Workspace, run: Run, by: Envelope | None) -> Actor | None:
    """Whose work a run whose requests are all answered goes on with (ADR-0107).

    The author of ``by``, the last answer or the message it carries out. But an answer to an
    approval lattice's enforcer asked only decides a call, which stays that of whom the run
    acted for as it asked, and the enforcer lets it through for no one else. So a run that
    paused on one goes on for whoever answered its other requests last, or, with none, for whom
    it acted for as it paused.
    """
    approvals = {r.tool_call_id for r in run.pending if r.approval is not None}
    if not approvals:
        return None if by is None else by.actor
    paused, *since = await _since_pause(workspace, run)
    others = [
        e.actor
        for e in since
        if isinstance(e.event, DeferredAnswered) and e.event.tool_call_id not in approvals
    ]
    return others[-1] if others else paused.actor


def _person_of(acting: UserActor | ExternalAgentActor | None) -> str | None:
    """The person a turn acts for, whose settings it goes by: the person, or their client's."""
    if isinstance(acting, ExternalAgentActor):
        acting = acting.on_behalf_of
    return None if acting is None else acting.id


async def _requests_used(workspace: Workspace, thread_id: ThreadId, run_id: RunId) -> int:
    """The requests a run's earlier segments made, as their ``run_paused`` events count them.

    Each segment counts from its resumption (ADR-0096), so the turn's total is their sum. It is
    read back from the thread's end to the run's first start.
    """
    used = 0
    before: int | None = None
    while True:
        page = await workspace.read(threads={thread_id}, before_seq=before, last=_LOOK_BACK)
        for envelope in reversed(page):
            event = envelope.event
            if not isinstance(event, RunPaused | RunStarted) or event.run_id != run_id:
                continue
            if isinstance(event, RunPaused):
                used += 0 if event.usage is None else event.usage.requests
            elif event.trigger != "resume":
                return used
        if len(page) < _LOOK_BACK:
            return used
        before = page[0].seq


async def _since_pause(workspace: Workspace, run: Run) -> list[Envelope]:
    """A paused run's latest ``run_paused``, and what its thread's log holds after it.

    It is read back from the thread's end, and found: the log holds one for every paused run.
    """
    since: list[Envelope] = []
    before: int | None = None
    while True:
        page = await workspace.read(threads={run.thread_id}, before_seq=before, last=_LOOK_BACK)
        since = [*page, *since]
        for at in reversed(range(len(page))):
            event = page[at].event
            if isinstance(event, RunPaused) and event.run_id == run.id:
                return since[at:]
        before = page[0].seq


def _resume(
    run: Run,
    taken: int,
    asked: int,
    through: int,
    untaken: list[Envelope],
    by: Envelope | None,
    author: Actor | None,
) -> _Turn:
    """The turn that resumes a paused run whose requests are all answered.

    It carries out ``by``, and acts for ``author``. The messages no turn has taken are its
    prompt, beside the answers, so they reach the model as the run resumes: up to the first from
    someone it does not act for, which the thread's next turn takes. Otherwise it takes the log
    through ``through``. The messages it carries out are its prompt's, or, with no prompt,
    ``by``, when that is the message that answered the run.
    """
    ours = (
        list(itertools.takewhile(lambda e: same_principal(e.actor, author), untaken))
        if author is not None
        else []
    )
    rest = untaken[len(ours) :]
    deferred = DeferredToolResults(
        calls={
            r.tool_call_id: _for_model(r, run.answers[r.tool_call_id].answer)
            for r in run.pending
            if r.kind == "question"
        },
        approvals={
            r.tool_call_id: _approval(run, r.tool_call_id)
            for r in run.pending
            if r.kind == "approval"
        },
        # The call resumed on an enforcer's approval names it, as lattice's bridge reads it back.
        metadata={r.tool_call_id: {APPROVAL: r.approval} for r in run.pending if r.approval},
    )
    messages = [e.event for e in ours if isinstance(e.event, MessagePosted)]
    carried = [by.event] if not ours and by is not None else messages
    chosen = by.event.model if by is not None and isinstance(by.event, MessagePosted) else None
    return _Turn(
        run_id=run.id,
        trigger="resume",
        prompt=[message.content for message in messages] or None,
        deferred=deferred,
        watch_after=rest[0].seq - 1 if rest else through,
        taken=taken,
        asked=asked,
        on_behalf_of=None if author is None else acting_for(author),
        traceparent=None if by is None else by.traceparent,
        message_ids=tuple(e.message_id for e in carried if isinstance(e, MessagePosted)),
        model=chosen or run.model,
        inherited=chosen is None and run.model is not None,
    )


async def _reply(
    workspace: Workspace,
    run: Run,
    message: Envelope,
    *,
    cursor: tuple[str, int],
    claim: tuple[ThreadId, str],
) -> bool:
    """Answer a paused run's open questions with a message, and decline its open approvals.

    A form is left open, and so is an approval the enforcer asked: only its own answer answers
    it, and the store says who may give one. Each answer takes the message, in its
    own transaction, fenced by the thread's ``claim``. A request refused, as when another answer
    came first, is left as it was answered. Returns whether the message answered any.

    Raises:
        ThreadBusy: If the claim was lost to another holder, which plans the thread's turn.
    """
    assert isinstance(message.event, MessagePosted)
    content = message.event.content
    answered = False
    for request in run.pending:
        if request.tool_call_id in run.answers or request.tool_name == _FORM or request.approval:
            continue
        declined = request.kind == "approval"
        answer = AnswerDeferred(
            run_id=run.id,
            tool_call_id=request.tool_call_id,
            answer={"reply": content} if request.tool_name == ASK_USER else content,
            approved=False if declined else None,
            by_message=True,
        )
        try:
            await workspace.commit(answer, cursor=cursor, claim=claim)
        except ThreadBusy:
            raise  # an InvalidState too, but the claim's: its new holder plans the turn
        except InvalidState:
            continue  # answered first
        answered = True
    return answered


def _for_model(request: DeferredRequest, answer: JsonValue) -> JsonValue:
    """What a question's call returns: ``ask_user``'s questions beside their answers."""
    return answer_for_model(request.args, answer) if request.tool_name == ASK_USER else answer


def _from_others(envelope: Envelope, thread_id: ThreadId) -> bool:
    """Whether an envelope is a message for the thread's agent: one it did not post itself."""
    event = envelope.event
    return (
        isinstance(event, MessagePosted)
        and event.kind == "message"
        and envelope.actor.participant != AgentActor(thread_id=thread_id).participant
    )


_LOOK_BACK = 100
"""How many envelopes of a thread a look for a run's latest pause reads at a time."""


def _taken(thread_id: ThreadId) -> str:
    """The cursor up to which runs have taken a thread's messages: each is carried out."""
    return f"artifactr.runner/{thread_id}/taken"


def _tried(thread: Thread) -> str:
    """The cursor at the newest chunk that had grown old when a summary was last asked for.

    Only one that nobody asked for moves it (ADR-0114).
    """
    return f"artifactr.runner/{thread.id}/tried{_since_undone(thread)}"


def _unkept(thread: Thread) -> str:
    """The cursor at the newest chunk a summary was last needed for, asked for and not kept.

    One is needed where someone asks for it, or where the thread is too full for a message
    (ADR-0115).
    """
    return f"artifactr.runner/{thread.id}/unkept{_since_undone(thread)}"


def _since_undone(thread: Thread) -> str:
    """What sets a cursor over a thread's chunks apart from the one before a compaction was undone.

    A cursor only moves forward, and the chunks an undo puts back are behind it (ADR-0117).
    """
    undone = None if thread.compaction is None else thread.compaction.undone_at
    return "" if undone is None else f"/{undone}"


def _asked(thread_id: ThreadId) -> str:
    """The cursor up to which messages and answers asked runners for a turn in a thread."""
    return f"artifactr.runner/{thread_id}/asked"


_UPGRADED = "artifactr.runner/upgraded"
"""The cursor at which a workspace's log stood when it was upgraded to ADR-0055's turns.

SQL migration 0005 records it, for each workspace that existed then.
"""


async def _taken_seq(workspace: Workspace, thread_id: ThreadId) -> int:
    """How far runs have taken a thread's messages: never before the upgrade to ADR-0055.

    Migration 0005 records the upgrade point, again after a downgrade and a second upgrade, so
    what an older release carried out meanwhile is not carried out again. A thread no run has
    recorded a position for starts from the upgrade, or from what its agent was last told, as
    by a run without the runner, whichever is later. A brand-new thread starts from its
    beginning.
    """
    taken, upgraded = await workspace.cursor(_taken(thread_id)), await workspace.cursor(_UPGRADED)
    if taken:
        return max(taken, upgraded)  # after a downgrade and a second upgrade, the later point
    return max(upgraded, await last_seen(workspace, thread_id))


def _open(run: Run, tool_call_id: str) -> DeferredRequest | None:
    """The request of a paused run that a call waits on, while it is unanswered."""
    if run.status != "paused" or tool_call_id in run.answers:
        return None
    return next((r for r in run.pending if r.tool_call_id == tool_call_id), None)


def _settled(approval: Approval) -> str | None:
    """What the thread is told of how the store settled an approval: why, if anyone said."""
    if approval.answer is not None:
        return approval.answer.reason
    return f"{approval.state}: {approval.reason}"


def _person(caller: Caller) -> str | None:
    """The id of the person a caller is or acts for, if any."""
    return caller.id if isinstance(caller, PersonCaller) else caller.on_behalf_of


def _approval(run: Run, tool_call_id: str) -> bool | ToolDenied:
    answer = run.answers[tool_call_id]
    if answer.approved:
        return True
    return ToolDenied(message=str(answer.answer)) if answer.answer else False
