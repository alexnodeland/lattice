"""The agent's dependencies for one run, and its thread history."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic_ai import ModelMessage, ModelMessagesTypeAdapter

from artifactr.core import (
    AgentActor,
    ArtifactId,
    ExternalAgentActor,
    MessageId,
    RunId,
    StepUsage,
    ThreadId,
    UserActor,
    acting_for,
    new_run_id,
)
from artifactr.workspace import Workspace

Trigger = Literal["message", "resume", "api"]
"""What started a run: a posted message, answers to a pause, or a direct call."""


@dataclass
class Delivered:
    """How far a run has taken the log: a handoff between the capability and the Runner.

    The Runner names a cursor for it. The capability then saves it with the run's start, as its
    input, and with the run's end, as far as its watcher delivered: in the same transaction as
    each record, so a message is taken exactly when the write that consumes it is made. The
    Runner names its claim too, which fences the run's start (ADR-0069).
    """

    seq: int = 0
    """Every envelope up to this ``seq`` was delivered, or was not for the agent."""

    cursor: str | None = None
    """The cursor that records ``seq``, when the Runner keeps one."""

    claim: tuple[ThreadId, str] | None = None
    """The thread's claim the run holds, ``(thread_id, holder)``, when the Runner holds one: the
    run's start is recorded only while its holder has the thread."""

    joined: bool = False
    """Whether a message from the run's author joined the turn while it ran: the Runner then asks
    the naming job to read the chat again once the turn has ended (ADR-0123)."""

    def at(self, seq: int) -> tuple[str, int] | None:
        """The cursor to save as taken through ``seq``, with a record, if there is one."""
        return None if self.cursor is None else (self.cursor, seq)


@dataclass(frozen=True)
class Enqueued:
    """What the capability put in a run's queue to reach its next request.

    A message from the person the run acts for, or a note of what changed (ADR-0057).
    """

    id: str
    """The queue's id for it, with which it is taken back out if no request carried it."""

    seq: int | None
    """Its place in the thread's log, or ``None`` for a note told as the run starts."""

    text: str
    steering: bool
    """Whether it is a message from the person the run acts for; else a note."""


@dataclass(frozen=True)
class Session[AppDepsT]:
    """The pydantic-ai ``deps`` of one agent run.

    Tools receive it as ``ctx.deps``. Its workspace handle acts as the thread's agent, for
    whoever started the run segment, so everything a tool commits is attributed to the agent
    and this run, and checked as done for them.

    Create it with :meth:`start` rather than directly.
    """

    workspace: Workspace
    thread_id: ThreadId
    run_id: RunId
    app: AppDepsT
    """The application's own dependencies."""

    trigger: Trigger = "api"
    watch_after: int | None = None
    """Watch the log for others' changes after this ``seq``; None means from the run's start."""

    message_ids: tuple[MessageId, ...] = ()
    """The messages the run segment's start carries out, which its ``run_started`` names."""

    model: str | None = None
    """The model the run segment asked for, by the host's name for it, which its
    ``run_started`` names; ``None`` for the agent's own (ADR-0097)."""

    summary: bool = False
    """Whether this is the request for a thread's summary (ADR-0112), not a run: nothing is
    recorded for it, and no tool is carried out."""

    make_room: "Callable[[Session[AppDepsT]], Awaitable[None]] | None" = field(
        default=None, repr=False, compare=False
    )
    """What is awaited once the run is on the log and before its first request: the Runner
    compacts the thread there, if it is due (ADR-0114). It never fails the run."""

    turn_requests: int | None = None
    """The turn's limit of requests to the model, whole (ADR-0119), which the Runner resolves as
    the turn starts; ``None`` where the run is no turn of a Runner, and has pydantic-ai's own."""

    requests_used: int = 0
    """What the turn's earlier segments, before the pauses it resumed from, used of it."""

    delivered: Delivered = field(default_factory=Delivered, init=False, repr=False, compare=False)
    """How far the run has taken the log: to ``watch_after`` once it has started, then as far as
    its watcher delivers. The capability records it with the run's start and its end."""

    steps: list[StepUsage] = field(
        default_factory=list[StepUsage], init=False, repr=False, compare=False
    )
    """What each of the run segment's model requests used, oldest first, as the capability
    counts them: recorded with the segment's end, however it ends (ADR-0096)."""

    enqueued: list[Enqueued] = field(
        default_factory=list[Enqueued], init=False, repr=False, compare=False
    )
    """What the capability queued for the run's next request, oldest first: a turn that reaches
    its limit takes back what no request carried (ADR-0119)."""

    made: set[ArtifactId] = field(
        default_factory=set[ArtifactId], init=False, repr=False, compare=False
    )
    """The artifacts the run segment's tools made as the person it acts for, which its watcher
    doesn't tell it of as the person's: a tool adds an id before it commits."""

    asked: set[str] = field(default_factory=set[str], init=False, repr=False, compare=False)
    """The approvals lattice's enforcer asked for the run segment's calls, by id, as its bridge
    deferred them: a segment stopped or failed before it paused on them withdraws them
    (ADR-0102)."""

    offered: set[str] = field(default_factory=set[str], init=False, repr=False, compare=False)
    """The tools that look the chat up which this run segment's requests offer, decided as it
    starts, before the chat is compacted for the turn: all three once the chat has been
    compacted, and none before (ADR-0121). The same in every request of the segment."""

    @property
    def on_behalf_of(self) -> UserActor | ExternalAgentActor | None:
        """Whom the run segment acts for: its agent's ``on_behalf_of``.

        Spans record a person here as the user.
        """
        return acting_for(self.workspace.actor)

    @classmethod
    def start(
        cls,
        workspace: Workspace,
        thread_id: ThreadId,
        *,
        app: AppDepsT,
        run_id: RunId | None = None,
        agent_name: str = "assistant",
        trigger: Trigger = "api",
        watch_after: int | None = None,
        on_behalf_of: UserActor | ExternalAgentActor | None = None,
        message_ids: tuple[MessageId, ...] = (),
        model: str | None = None,
        summary: bool = False,
        make_room: "Callable[[Session[AppDepsT]], Awaitable[None]] | None" = None,
        turn_requests: int | None = None,
        requests_used: int = 0,
    ) -> "Session[AppDepsT]":
        """Return a session for a new (or resuming) run of the thread's agent.

        Args:
            workspace: A handle on the workspace; the session derives the agent's handle.
            thread_id: The thread the agent runs in.
            app: The application's own dependencies, available to tools as ``ctx.deps.app``.
            run_id: The run's id; a new one is generated when omitted.
            agent_name: How the agent is named in change notes and messages.
            trigger: What started the run.
            watch_after: The ``seq`` after which others' changes are delivered into the run.
            on_behalf_of: Whom the run segment acts for: the person, or the person's client,
                whose message or answer started it.
            message_ids: The messages its start carries out.
            model: The model it asks for, by the host's name for it; ``None`` for the agent's.
            summary: Whether it is the request for a summary (ADR-0112).
            make_room: What to await before the run's first request (ADR-0114).
            turn_requests: The turn's limit of requests to the model (ADR-0119).
            requests_used: What the turn's earlier segments used of it.
        """
        run_id = run_id or new_run_id()
        actor = AgentActor(
            thread_id=thread_id, run_id=run_id, name=agent_name, on_behalf_of=on_behalf_of
        )
        return cls(
            workspace=workspace.acting_in(actor, thread_id),
            thread_id=thread_id,
            run_id=run_id,
            app=app,
            trigger=trigger,
            watch_after=watch_after,
            message_ids=message_ids,
            model=model,
            summary=summary,
            make_room=make_room,
            turn_requests=turn_requests,
            requests_used=requests_used,
        )


async def history_chunks(workspace: Workspace, thread_id: ThreadId) -> list[list[ModelMessage]]:
    """Return a thread's model history as it was saved: the messages of each run segment."""
    return [
        ModelMessagesTypeAdapter.validate_json(chunk.messages)
        for chunk in await workspace.history(thread_id)
    ]


async def load_history(workspace: Workspace, thread_id: ThreadId) -> list[ModelMessage]:
    """Return a thread's model history, to pass as ``message_history``.

    It is whole: a compaction leaves nothing out of it. What a request is sent is that history
    after :func:`artifactr.agent.cleared` (ADR-0110).
    """
    return [message for chunk in await history_chunks(workspace, thread_id) for message in chunk]


async def last_seen(workspace: Workspace, thread_id: ThreadId) -> int:
    """Return the ``seq`` up to which the thread's agent has been told what happened."""
    chunks = await workspace.history(thread_id)
    return chunks[-1].seq if chunks else 0
