"""Events: facts appended to a workspace's log.

Core events form a closed union (ADR-0005): code that handles them can ``match`` exhaustively,
and pyright checks it. Applications record their own facts through the one open family,
:class:`AppEvent`. Events from a newer protocol version that this version does not know
validate as :class:`UnknownEvent` instead of failing, so old clients keep working.

Each stored event travels in an :class:`Envelope` that adds its sequence number, id,
timestamp, scope, actor and trace context. The envelope's shape is also the wire shape.
"""

from collections.abc import Collection
from datetime import datetime
from typing import Annotated, Final, Literal, cast, get_args

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    JsonValue,
    StrictBool,
    StrictInt,
    StrictStr,
    Tag,
)

from artifactr.core.actors import Actor, UserActor
from artifactr.core.commands import MessageKind, ProposedChange, ThreadMode
from artifactr.core.feedback import FeedbackTarget
from artifactr.core.ids import (
    ArtifactId,
    CompactionId,
    LineId,
    MessageId,
    ProposalId,
    RunId,
    ThreadId,
    TraceId,
    WorkspaceId,
)
from artifactr.core.patches import Patch
from artifactr.core.tagged import tag_required


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_extra=tag_required)


# ─── threads and messages ─────────────────────────────────────────────────────


class ThreadCreated(_Event):
    """A thread was created."""

    type: Literal["thread_created"] = "thread_created"
    thread_id: ThreadId
    title: str
    stand_in: bool = False
    """Whether the title only stands in until the chat is named (ADR-0123). A log written before
    this holds no such thread."""


class ThreadModeChanged(_Event):
    """A thread switched between ``edit`` and ``suggest`` mode."""

    type: Literal["thread_mode_changed"] = "thread_mode_changed"
    thread_id: ThreadId
    mode: ThreadMode


class ThreadRenamed(_Event):
    """A thread was given another name. The envelope says who, and when."""

    type: Literal["thread_renamed"] = "thread_renamed"
    thread_id: ThreadId
    title: str
    previous: str
    """The name it had, so the log reads what was changed without looking back for it."""


class ThreadSettingChanged(_Event):
    """One of a thread's own limits was set, or follows the settings again (ADR-0113).

    A chat's settings are everyone's in it, so it says to what, as a person's own never does.
    """

    type: Literal["thread_setting_changed"] = "thread_setting_changed"
    thread_id: ThreadId
    key: str
    """The setting's key: a ``compact:`` one, or ``context-max``. Any string, since a later
    version may have more, and a log that holds one must still be read by this."""

    model: str | None = None
    """Whose maximum ``context-max`` set; ``None`` for the others."""

    value: StrictBool | StrictInt | StrictStr | None
    """What it was set to, or ``None``: it follows the settings again. Any string, as the key."""


class FocusChanged(_Event):
    """The set of artifacts a thread is focused on changed."""

    type: Literal["focus_changed"] = "focus_changed"
    thread_id: ThreadId
    artifact_ids: tuple[ArtifactId, ...]


class StepUsage(BaseModel):
    """Token counts of one model request, a step of a run, as the provider reported them."""

    model_config = ConfigDict(frozen=True)

    model: str | None = None
    """The model that answered, as its response names it: what a gateway routed to, which may
    not be the name asked for; ``None`` where the response doesn't say."""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    """Of the input tokens, those read from the provider's prompt cache."""
    cache_write_tokens: int = 0
    """Of the input tokens, those written to the provider's prompt cache."""
    reasoning_tokens: int = 0
    """Of the output tokens, those the model spent reasoning, where the provider says."""
    duration_ms: int | None = None
    """How long the request took, from when it was sent to its response's end; ``None`` for the
    part of a request stopped or failed mid-stream."""


Section = Literal["goal", "decided", "limits", "open", "facts", "replies"]
"""A part of a summary (ADR-0112): what the people want, what was decided, what must not be done,
what is unanswered, and exact values; and how the agent's other replies began, which no model
writes (ADR-0116)."""

SECTIONS: Final[tuple[Section, ...]] = get_args(Section)
"""The sections, in the order a summary lists them."""

PEOPLES_SECTIONS: Final[frozenset[str]] = frozenset({"goal", "decided", "limits", "open"})
"""The sections whose lines must quote a person's own words: a message they wrote, or their
answer to a question. Otherwise a fetched page could quote itself into a limit."""

Origin = Literal["person", "agent", "tool"]
"""Whose words a quote is in: a person's, the agent's reply, or a tool's result (and what the
application told the agent of the workspace)."""


class SummaryLine(BaseModel):
    """One line of a summary: a statement, and the quote from the conversation it rests on.

    A line is data and is never rewritten (ADR-0112), though a person may take it out (ADR-0117).
    Someone from whom one of ``artifacts`` is
    hidden doesn't read the line, and someone from whom one of ``read`` is hidden reads its quote
    alone: the model that wrote the statement had read it.
    """

    model_config = ConfigDict(frozen=True)

    section: Section
    text: str
    """What the model says of the quote; ``""`` for a reader who may read the quote alone."""

    quote: str
    """Copied from a message, letter for letter once white space is normalized."""

    origin: Origin
    artifacts: tuple[ArtifactId, ...] = ()
    """The artifacts the quote is of: none where a message that shows none holds it too."""

    read: tuple[ArtifactId, ...] = ()
    """The artifacts that what the model had read shows, any of which its statement may be of."""

    looked_up: bool = False
    """Whether the model that wrote it had read a lookup of the chat, which may be of anything:
    a reader with any artifact hidden reads its quote alone, as if it were tied to all of them
    (ADR-0121)."""

    faded: bool = False
    """Whether it is no longer sent to the model, since the lines had outgrown their share as a
    later compaction was made (ADR-0116). It stays here, for people."""

    id: LineId = ""
    """What a person names it by to take it out, which the model isn't sent; ``""`` for a line from
    before lines had one, until the thread is compacted again."""

    written_in: CompactionId | None = None
    """The compaction it was written for, which each later one keeps; ``None`` as for ``id``."""


class AddedLine(BaseModel):
    """A line a person added to a summary, in their own words (ADR-0117).

    It is kept apart from what a model wrote, stays through later compactions, and never fades.
    Everyone in the thread reads it, as they read a message.
    """

    model_config = ConfigDict(frozen=True)

    id: LineId
    text: str
    by: UserActor
    at: AwareDatetime


SummaryChange = Literal["edited", "redone", "undone"]
"""What a person did to a compaction to make this version of it (ADR-0117)."""


class DroppedLine(BaseModel):
    """A line of a summary that was not kept, and why."""

    model_config = ConfigDict(frozen=True)

    text: str
    """As the model wrote it; ``""`` for a reader from whom one of ``read`` is hidden."""

    reason: str
    read: tuple[ArtifactId, ...] = ()
    """The artifacts that what the model had read shows, any of which the line may be of."""

    looked_up: bool = False
    """As for :attr:`SummaryLine.looked_up`."""


class Carried(BaseModel):
    """One open item a summary carries by id, read from the log when it was written."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["proposal", "approval", "question", "artifact"]
    id: str
    """The proposal's id, the deferred call's id, or the artifact's."""

    artifacts: tuple[ArtifactId, ...] = ()
    """The artifacts it is about: someone from whom one is hidden doesn't read the item."""

    tool: str | None = None


class AutomaticCompaction(BaseModel):
    """What a compaction nobody asked for went by, as a turn was about to start (ADR-0114).

    A later change of the thread's limits doesn't change what this says.
    """

    model_config = ConfigDict(frozen=True)

    run_id: RunId
    """The run whose turn it made room for. It was done for whom that run acts for, who is not
    the event's actor: that is the Runner."""

    used_tokens: int
    """What the thread used, its new message included, as :class:`~artifactr.core.ThreadContext`
    says it."""

    start_tokens: int
    """The fewest tokens it was to be compacted at."""

    maximum_tokens: int
    """The most it may use."""


class ThreadCompacted(_Event):
    """A thread's old tool results are left out of what its agent is sent, from now on.

    Nothing is deleted. Who asked is the envelope's actor (ADR-0110); where nobody did, that is
    the Runner, and ``automatic`` says why (ADR-0114).
    """

    type: Literal["thread_compacted"] = "thread_compacted"
    thread_id: ThreadId
    compaction_id: CompactionId
    clears_to: AwareDatetime
    """The timestamp of the last tool result cleared: each result is saved with its own, and
    every one at or before this is left out."""

    form: int = 1
    """Which wording replaces a result. It is part of the cut, so that a later wording never
    rewrites an old chat's start."""

    tokens_before: int = Field(ge=0)
    tokens_after: int = Field(ge=0)
    """Estimates of the thread's messages, as sent before and after (lattice-core's
    ``estimate_tokens``); never a provider's count."""

    note: str = ""

    summarizes_to: str | None = None
    """The pydantic-ai ``run_id`` of the first message that is not in the summary: every message
    before it is, in what the model is sent (ADR-0112). ``None`` where nothing is summarized."""

    lines: tuple[SummaryLine, ...] = ()
    """Every line in effect, the earlier compactions' first and unchanged, so the latest
    compaction holds them all; the later win. Those that have ``faded`` aren't sent."""

    words_from: str | None = None
    """The ``run_id`` of the first message from which people's own words are sent as they wrote
    them, up to where the summary ends (ADR-0116). ``None`` where none are."""

    how: str | None = None
    """The strategy it was compacted by (ADR-0116), or ``None`` for the newest two turns whole.
    Any string, since a later version may have more, and this one must still read its log."""

    carries: tuple[Carried, ...] = ()
    left_out: tuple[ArtifactId, ...] = ()
    """The artifacts the summarized turns show that no line may be of, since each was hidden from
    whom the summary of its turn was written for; the earlier compactions' too. A reader has
    those they may see, and nothing says that there are others (ADR-0112's amendment)."""

    dropped: tuple[DroppedLine, ...] = ()
    """The lines the model wrote that were not kept."""

    reason: str = ""
    """Why no line of the model's was kept where a summary was asked for, or ``""``. How the
    replies began may be there all the same, which needs no model."""

    model: str | None = None
    usage: StepUsage | None = None
    """What the request for the summary used, as a run's step does."""

    automatic: AutomaticCompaction | None = None
    """What it went by, where nobody asked for it; ``None`` where someone did."""

    added: tuple[AddedLine, ...] = ()
    """What people added to the summary in their own words, oldest first (ADR-0117)."""

    change: SummaryChange | None = None
    """What was done to ``made_from`` to make this version, or ``None`` for a compaction: a reader
    that asks when a thread was compacted goes by it."""

    made_from: CompactionId | None = None
    """The version that was edited or written again, or the one an undo puts back: ``None`` where
    that is the messages whole."""

    undone_at: CompactionId | None = None
    """The last time a compaction of the thread was undone, by the id of the version that made,
    or ``None`` where none was: when a summary was last asked for is kept apart from then on,
    since what it covered is back (ADR-0117)."""

    told_under: CompactionId | None = None
    """The compaction by whose id what the agent was told of an artifact is still its latest
    (ADR-0110), where that isn't this one: an edit clears nothing, so nothing is told again."""


class MessagePosted(_Event):
    """A message, or a notice, was posted in a thread. Its author is the envelope's actor."""

    type: Literal["message_posted"] = "message_posted"
    thread_id: ThreadId
    message_id: MessageId
    content: str
    run_id: RunId | None = None
    kind: MessageKind = "message"
    model: str | None = None
    """The model its sender asked to answer with, if any (ADR-0097). It applies when the message
    starts a turn; the run's ``run_started`` says which model the turn asked for."""


# ─── artifacts and proposals ──────────────────────────────────────────────────


class ArtifactCreated(_Event):
    """An artifact was created at version 1."""

    type: Literal["artifact_created"] = "artifact_created"
    thread_id: ThreadId | None = None
    run_id: RunId | None = None
    artifact_id: ArtifactId
    kind: str
    version: int
    data: dict[str, JsonValue]
    proposal_id: ProposalId | None = None


class ArtifactChanged(_Event):
    """An artifact was changed by a patch."""

    type: Literal["artifact_changed"] = "artifact_changed"
    thread_id: ThreadId | None = None
    run_id: RunId | None = None
    artifact_id: ArtifactId
    kind: str
    version: int
    patch: Patch
    summary: str
    proposal_id: ProposalId | None = None


class ArtifactArchived(_Event):
    """An artifact was archived."""

    type: Literal["artifact_archived"] = "artifact_archived"
    thread_id: ThreadId | None = None
    run_id: RunId | None = None
    artifact_id: ArtifactId
    kind: str
    version: int
    proposal_id: ProposalId | None = None


class ProposalCreated(_Event):
    """A change was proposed."""

    type: Literal["proposal_created"] = "proposal_created"
    thread_id: ThreadId | None = None
    run_id: RunId | None = None
    proposal_id: ProposalId
    change: ProposedChange
    rationale: str | None = None


class ProposalResolved(_Event):
    """A proposal was accepted or rejected."""

    type: Literal["proposal_resolved"] = "proposal_resolved"
    thread_id: ThreadId | None = None
    run_id: RunId | None = None
    proposal_id: ProposalId
    decision: Literal["accept", "reject"]
    proposed_by: Actor
    artifact_id: ArtifactId
    changes: Patch | None = None
    reason: str | None = None
    version: int | None = None


# ─── agent runs ───────────────────────────────────────────────────────────────


class ReadCause(BaseModel):
    """What an agent had read that may have steered it, as an approval's card says it.

    A capability whose result it read, or an event whose untrusted content it read, and when.
    Never the content, nor the hosts it reached (ADR-0111). Exactly one of ``capability`` and
    ``event`` is set, as lattice-core's ``Cause`` has it.
    """

    model_config = ConfigDict(frozen=True)

    capability: str | None = None
    """The name of the capability whose result was read."""
    event: str | None = None
    """The id of the event whose untrusted content was read."""
    at: datetime
    """When it was read."""


class DeferredRequest(BaseModel):
    """A tool call a paused run is waiting on: a question to answer or a call to approve."""

    model_config = ConfigDict(frozen=True)

    tool_call_id: str
    tool_name: str
    kind: Literal["question", "approval"]
    args: dict[str, JsonValue] = {}
    review: dict[str, JsonValue] = {}
    """What the tool tells the person who answers, beside the call's arguments: for a connected
    app's code, the app, what running it means, and what a scan found in it (ADR-0085)."""
    approval: str | None = None
    """The id of the approval an approval waits on, in the application's store of approvals,
    when lattice's enforcer asked it (lattice RFC-0011): it is answered there, and given back to
    the call as the run resumes (ADR-0101). ``None`` for one artifactr's own tools asked."""
    read: tuple[ReadCause, ...] = ()
    """What the agent had read before it asked, for an approval lattice's enforcer asked of a call
    whose thread had read untrusted content: each distinct cause once, as the approval's own page
    lists them (ADR-0111). Empty for a clean thread, for a question, and in events stored before."""
    withheld: bool = False
    """Whether what the call says was left out, as it is about an artifact hidden from the reader,
    who may decline it and not approve it (ADR-0062). Set as it is read, and never stored."""


class RunUsage(BaseModel):
    """Token and request counts for a run (ADR-0096).

    Every field has a default, so an event recorded before a field was counted reads as 0,
    ``None``, or no steps.
    """

    model_config = ConfigDict(frozen=True)

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    """Of the input tokens, those read from the provider's prompt cache; 0 where the provider
    doesn't say, as in events recorded before it was counted."""
    cache_write_tokens: int = 0
    """Of the input tokens, those written to the provider's prompt cache; 0 where it doesn't
    say."""
    reasoning_tokens: int = 0
    """Of the output tokens, those the model spent reasoning; 0 where the provider doesn't say."""
    model: str | None = None
    """The model that answered the run's last request, as its response names it."""
    steps: tuple[StepUsage, ...] = ()
    """Each model request of the run segment whose response ended, oldest first, the token sums
    being theirs; for a run stopped or failed mid-request, then a last step without a model or a
    duration for what pydantic-ai counted that no ended response did, which is no request of
    its own, so there may be one more step than ``requests``. A resumed run is a new segment:
    its steps, and its ``run_ended``'s usage, count from its resumption. Empty in events from
    earlier versions, and in a live ``usage`` frame's total, whose step comes beside it."""


class RunStarted(_Event):
    """An agent run started, or resumed after a pause."""

    type: Literal["run_started"] = "run_started"
    run_id: RunId
    thread_id: ThreadId
    trigger: Literal["message", "resume", "api"] = "message"
    trace_id: TraceId | None = None
    """The OpenTelemetry trace this attempt runs in, when it is traced."""

    message_ids: tuple[MessageId, ...] = ()
    """The messages this start carries out, oldest first (ADR-0065): the one that starts the
    run, or the reply and the messages a resumed run takes as its prompt. Messages that reach
    the run later, through its watcher, are not named."""

    model: str | None = None
    """The model this attempt asked for, by the name the host's ``model_for`` knows (ADR-0097),
    or ``None`` for the agent's own. A model its sender asked for and may not use is not named:
    the run asks for the default, and a notice says so. Which model answered each request, as
    when a gateway falls back to another, is each step's ``StepUsage.model``."""


class ToolCalled(_Event):
    """The agent called a tool."""

    type: Literal["tool_called"] = "tool_called"
    run_id: RunId
    thread_id: ThreadId
    tool_call_id: str
    tool_name: str
    args_summary: str = ""
    args_truncated: bool = False
    """Whether ``args_summary`` was cut short, at the capability's limit."""
    artifact_id: ArtifactId | None = None
    """The artifact the call names, if its arguments name one: a reader who may not see it
    doesn't see the call."""


class ToolReturned(_Event):
    """A tool call finished."""

    type: Literal["tool_returned"] = "tool_returned"
    run_id: RunId
    thread_id: ThreadId
    tool_call_id: str
    status: Literal["ok", "error", "retry"]
    summary: str = ""
    truncated: bool = False
    """Whether ``summary`` was cut short, at the capability's limit."""
    tool_name: str = ""
    """The tool's name, as in its ``tool_called``; empty in events from earlier versions."""
    artifact_id: ArtifactId | None = None
    """The artifact the call names, as in its ``tool_called``: what it returned is as hidden."""


class RunPaused(_Event):
    """A run paused until the listed requests are answered."""

    type: Literal["run_paused"] = "run_paused"
    run_id: RunId
    thread_id: ThreadId
    requests: tuple[DeferredRequest, ...] = Field(min_length=1)
    usage: RunUsage | None = None
    """What the run used up to the pause."""


class DeferredAnswered(_Event):
    """A paused run's request was answered."""

    type: Literal["deferred_answered"] = "deferred_answered"
    run_id: RunId
    thread_id: ThreadId
    tool_call_id: str
    tool_name: str | None = None
    """The tool whose call was answered, copied from its request; ``None`` only in events
    recorded before answers carried it."""
    answer: JsonValue = None
    approved: bool | None = None
    by_message: bool = False
    """Whether the answer is a message the person posted in the thread (ADR-0121)."""


TURN_REQUESTS: Final = "turn_requests"
"""The reason of a ``run_ended`` whose turn reached its limit of requests to the model: it is
stopped, and its messages are kept (ADR-0119)."""


class RunEnded(_Event):
    """An agent run ended."""

    type: Literal["run_ended"] = "run_ended"
    run_id: RunId
    thread_id: ThreadId
    status: Literal["completed", "stopped", "failed"]
    usage: RunUsage | None = None
    """What the run used: whole for a completed run, and so far for one stopped or failed; left
    out by earlier versions for those, and for a run abandoned by a process that died, whose
    usage went with it."""
    error: str | None = None
    reason: str | None = None
    """Why a failed run failed, when a capability or the runner said, such as
    ``guardrail_blocked``, ``model_stalled`` for a model that sent nothing for too long, or
    ``abandoned`` for a run whose claim lapsed. For a run that was stopped: ``turn_requests``, a
    turn that reached its limit of requests to the model, whose work is kept (ADR-0119)."""
    limit: int | None = None
    """For ``turn_requests``, the limit the turn reached: the setting's value as the turn began,
    which the setting may since have left. ``None`` for every other end, and in events recorded
    before."""

    @property
    def kept(self) -> bool:
        """Whether the thread's history keeps this run's messages.

        It does if the run completed, or reached its limit of requests. A run stopped or failed
        otherwise loses them.
        """
        return self.status == "completed" or (
            self.status == "stopped" and self.reason == TURN_REQUESTS
        )


# ─── feedback ─────────────────────────────────────────────────────────────────


class FeedbackGiven(_Event):
    """A person or an evaluator gave feedback. Who gave it is the envelope's actor.

    It is thread-scoped when its target belongs to a thread (a thread, a turn or a message),
    and workspace-scoped for an artifact version.
    """

    type: Literal["feedback_given"] = "feedback_given"
    feedback_type: str
    target: FeedbackTarget
    value: dict[str, JsonValue]
    """The feedback's fields, as validated against its registered type."""
    thread_id: ThreadId | None = None
    run_id: RunId | None = None


# ─── extension ────────────────────────────────────────────────────────────────


class AppEvent(_Event):
    """An application-defined fact. ``name`` identifies it; ``data`` is free-form JSON."""

    type: Literal["app_event"] = "app_event"
    thread_id: ThreadId | None = None
    run_id: RunId | None = None
    name: str
    data: JsonValue = None


def _unknown_type(schema: dict[str, JsonValue]) -> None:
    """Say an unknown event's ``type`` is none of the known ones, so no event matches two."""
    properties = cast("dict[str, dict[str, JsonValue]]", schema["properties"])
    properties["type"]["not"] = {"enum": sorted(_KNOWN_TAGS)}


class UnknownEvent(BaseModel):
    """An event type this version does not know, kept as-is so it round-trips."""

    model_config = ConfigDict(frozen=True, extra="allow", json_schema_extra=_unknown_type)

    type: str


KnownEvent = (
    ThreadCreated
    | ThreadModeChanged
    | ThreadRenamed
    | ThreadSettingChanged
    | ThreadCompacted
    | FocusChanged
    | MessagePosted
    | ArtifactCreated
    | ArtifactChanged
    | ArtifactArchived
    | ProposalCreated
    | ProposalResolved
    | RunStarted
    | ToolCalled
    | ToolReturned
    | RunPaused
    | DeferredAnswered
    | RunEnded
    | FeedbackGiven
    | AppEvent
)
"""Every event type this version defines."""

RunEvent = RunStarted | ToolCalled | ToolReturned | RunPaused | RunEnded
"""Facts about agent runs, recorded by the agent layer rather than commanded."""

_KNOWN_TAGS = frozenset(
    event_type.model_fields["type"].default for event_type in get_args(KnownEvent)
)


def _event_tag(value: object) -> str:
    if isinstance(value, dict):
        tag = cast("dict[str, object]", value).get("type")
    else:
        tag = getattr(value, "type", None)
    return tag if isinstance(tag, str) and tag in _KNOWN_TAGS else "unknown"


def scope_of(event: KnownEvent) -> tuple[ThreadId | None, RunId | None]:
    """Return the thread and run an event belongs to, for its envelope."""
    return getattr(event, "thread_id", None), getattr(event, "run_id", None)


Event = Annotated[
    Annotated[ThreadCreated, Tag("thread_created")]
    | Annotated[ThreadModeChanged, Tag("thread_mode_changed")]
    | Annotated[ThreadRenamed, Tag("thread_renamed")]
    | Annotated[ThreadSettingChanged, Tag("thread_setting_changed")]
    | Annotated[ThreadCompacted, Tag("thread_compacted")]
    | Annotated[FocusChanged, Tag("focus_changed")]
    | Annotated[MessagePosted, Tag("message_posted")]
    | Annotated[ArtifactCreated, Tag("artifact_created")]
    | Annotated[ArtifactChanged, Tag("artifact_changed")]
    | Annotated[ArtifactArchived, Tag("artifact_archived")]
    | Annotated[ProposalCreated, Tag("proposal_created")]
    | Annotated[ProposalResolved, Tag("proposal_resolved")]
    | Annotated[RunStarted, Tag("run_started")]
    | Annotated[ToolCalled, Tag("tool_called")]
    | Annotated[ToolReturned, Tag("tool_returned")]
    | Annotated[RunPaused, Tag("run_paused")]
    | Annotated[DeferredAnswered, Tag("deferred_answered")]
    | Annotated[RunEnded, Tag("run_ended")]
    | Annotated[FeedbackGiven, Tag("feedback_given")]
    | Annotated[AppEvent, Tag("app_event")]
    | Annotated[UnknownEvent, Tag("unknown")],
    Discriminator(_event_tag),
]
"""Any event, discriminated by ``type``; unknown types validate as :class:`UnknownEvent`."""


class Envelope(BaseModel):
    """A stored event with its position and attribution. Its shape is also the wire shape."""

    model_config = ConfigDict(frozen=True, json_schema_extra=tag_required)

    seq: int = Field(ge=1)
    """The event's position in its workspace's log, gap-free from 1."""

    id: str
    ts: datetime
    workspace_id: WorkspaceId
    thread_id: ThreadId | None = None
    run_id: RunId | None = None
    actor: Actor
    traceparent: str | None = None
    """The W3C trace context of the span that committed the event, so what it causes can link
    back to it."""

    event: Event


WORKSPACE_SCOPED: Final = frozenset(
    {
        "artifact_created",
        "artifact_changed",
        "artifact_archived",
        "proposal_created",
        "proposal_resolved",
    }
)
"""The types of the events every subscriber receives, whichever thread they originated in."""


def delivered_to(envelope: Envelope, threads: Collection[ThreadId] | None) -> bool:
    """Return whether a subscriber following ``threads`` receives ``envelope``.

    Workspace-scoped events (artifacts and proposals, whose types are in
    :data:`WORKSPACE_SCOPED`) reach every subscriber, whichever thread they originated in.
    Thread-scoped events reach subscribers that follow their thread. ``None`` follows every
    thread. Storage applies the same rule when it reads the log for some threads.
    """
    if threads is None or envelope.thread_id is None:
        return True
    return envelope.event.type in WORKSPACE_SCOPED or envelope.thread_id in threads
