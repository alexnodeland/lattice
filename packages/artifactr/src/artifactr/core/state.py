"""The state core reads, the changes it returns, and the outcomes it reports.

Core is sans-IO (ADR-0001). A host asks :func:`artifactr.core.needs` what to load for a
command, loads it into a :class:`State`, calls :func:`artifactr.core.commit`, and persists the
:class:`CommitResult`: the entities to save and the events to append, in one transaction.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue

from artifactr.core.actors import Actor, UserActor
from artifactr.core.artifacts import Artifact, Versioned
from artifactr.core.commands import ProposedChange, ThreadMode
from artifactr.core.events import (
    AddedLine,
    AutomaticCompaction,
    Carried,
    DeferredRequest,
    DroppedLine,
    KnownEvent,
    StepUsage,
    SummaryChange,
    SummaryLine,
)
from artifactr.core.ids import (
    ArtifactId,
    CompactionId,
    MessageId,
    ProposalId,
    RunId,
    ThreadId,
    TraceId,
)
from artifactr.core.limits import ThreadSettings
from artifactr.core.patches import Patch
from artifactr.core.said import Said
from artifactr.core.tagged import tag_required

# ─── entities ─────────────────────────────────────────────────────────────────


EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
"""``clears_to`` of a compaction that cleared nothing: no result is as old."""


class Compaction(BaseModel):
    """A compaction of a thread: where its old tool results end, as the log recorded it.

    It is the cut, worked out once and then read by every request (ADR-0110); what a request
    does with it is :func:`artifactr.agent.cleared`'s.
    """

    model_config = ConfigDict(frozen=True)

    compaction_id: CompactionId
    clears_to: AwareDatetime
    """The timestamp of the last tool result cleared."""
    form: int = 1
    """Which wording replaces a result."""
    tokens_before: int = Field(default=0, ge=0)
    tokens_after: int = Field(default=0, ge=0)
    note: str = ""
    summarizes_to: str | None = None
    """The ``run_id`` pydantic-ai stamped on the first message that is not summarized (ADR-0112)."""

    lines: tuple[SummaryLine, ...] = ()
    """Every line, of which those that have ``faded`` aren't sent."""

    words_from: str | None = None
    """The ``run_id`` from which people's own words, of what is summarized, are sent as they wrote
    them; ``None`` where none are (ADR-0116)."""

    how: str | None = None
    """The strategy it was compacted by, or ``None`` for the newest two turns whole."""

    carries: tuple[Carried, ...] = ()
    left_out: tuple[ArtifactId, ...] = ()
    """The artifacts the summarized turns show that were hidden from whom they were summarized
    for, as its reader may see them (ADR-0112's amendment)."""

    dropped: tuple[DroppedLine, ...] = ()
    reason: str = ""
    model: str | None = None
    usage: StepUsage | None = None
    automatic: AutomaticCompaction | None = None
    """What it went by, where nobody asked for it (ADR-0114)."""

    added: tuple[AddedLine, ...] = ()
    """What people added to the summary in their own words (ADR-0117)."""

    change: SummaryChange | None = None
    """What a person did to ``made_from`` to make this version, or ``None`` for a compaction."""

    made_from: CompactionId | None = None
    undone_at: CompactionId | None = None
    told_under: CompactionId | None = None

    @property
    def whole(self) -> bool:
        """Whether nothing is left out by it: the last compaction was undone (ADR-0117)."""
        return self.summarizes_to is None and self.clears_to == EPOCH

    @property
    def mark(self) -> CompactionId | None:
        """What it is told of an artifact is marked with; under another, it is told again.

        ``None`` marks what was told before any compaction, which holds again once the messages
        are whole.
        """
        return None if self.whole else self.told_under or self.compaction_id


class Cut(BaseModel):
    """Where to cut a thread's history: what a command needs that core can't read for itself.

    Only the thread's history says it, and core doesn't read the history (ADR-0110), so the
    runner that carries a compaction out works it out and hands it to the workspace.
    """

    model_config = ConfigDict(frozen=True)

    in_effect: CompactionId | None = None
    """The compaction in effect when the cut was worked out; the thread's must still be it when
    the cut is committed, since a summary is asked of a model outside any transaction."""

    clears_to: AwareDatetime | None = None
    """The timestamp of the last result to clear, or ``None`` where none is left to clear."""

    tokens_before: int = Field(ge=0)
    tokens_after: int = Field(ge=0)
    summarizes_to: str | None = None
    """Where the new summary ends, when one was asked for and kept lines."""

    lines: tuple[SummaryLine, ...] = ()
    """The lines it adds to those in effect."""

    lines_most: int | None = Field(default=None, ge=0)
    """The most tokens the lines may take once these are added, or ``None`` for no such limit. Those
    that don't fit fade. Which do is for core to say: whoever worked the cut out may not see every
    line."""

    words_from: str | None = None
    how: str | None = None

    carries: tuple[Carried, ...] = ()
    left_out: tuple[ArtifactId, ...] = ()
    """The artifacts it adds to those the summary leaves out."""

    dropped: tuple[DroppedLine, ...] = ()
    reason: str = ""
    model: str | None = None
    usage: StepUsage | None = None
    automatic: AutomaticCompaction | None = None

    at: AwareDatetime | None = None
    """When a person's lines are added, for an edit (ADR-0117): core has no clock."""

    room: bool = True
    """Whether the thread could take another message and answer it afterwards, as far as is known.
    An edit or an undo that makes it longer is refused where it couldn't."""

    compacts: bool = False
    """Whether the thread would then be compacted by itself before its next turn (ADR-0114), as far
    as is known: an undo that makes it longer is refused where it would."""

    busy: bool = False
    """Whether a turn is under way, whose size isn't counted until it ends: an undo that makes the
    thread longer is refused then."""

    puts_back: Compaction | None = None
    """The version an undo names, as the log has it: the workspace reads it as it commits."""


class Thread(BaseModel):
    """A chat, with its mode and the artifacts it is focused on."""

    model_config = ConfigDict(frozen=True)

    id: ThreadId
    title: str = ""
    stand_in: bool = False
    """Whether the title only stands in until the chat is named (ADR-0123): any rename ends it.
    A thread from before this was kept has it off, and is left as it is named."""

    mode: ThreadMode = "edit"
    focus: tuple[ArtifactId, ...] = ()
    compaction: Compaction | None = None
    """The compaction in effect, the latest, or ``None`` before the first."""

    settings: ThreadSettings = ThreadSettings()
    """Its own limits, where it has any. Which are in effect is
    :class:`~artifactr.core.ThreadLimits`' to say."""

    started_by: UserActor | None = None
    """The person who started it, whose settings it follows where it has none of its own
    (ADR-0113); ``None`` for one an agent, a rule or the application started, which follows its
    workspace's, and for one from before this was kept whose starter wasn't found."""

    @property
    def standing_in(self) -> bool:
        """Whether its name is one nobody chose: a stand-in, or none (ADR-0123)."""
        return self.stand_in or not self.title


class DeferredAnswer(BaseModel):
    """The answer to one deferred request of a paused run."""

    model_config = ConfigDict(frozen=True)

    answer: JsonValue = None
    approved: bool | None = None


RunStatus = Literal["running", "paused", "completed", "stopped", "failed"]


class Run(BaseModel):
    """An agent run, which may pause for deferred requests and resume."""

    model_config = ConfigDict(frozen=True)

    id: RunId
    thread_id: ThreadId
    status: RunStatus = "running"
    pending: tuple[DeferredRequest, ...] = ()
    answers: dict[str, DeferredAnswer] = {}
    trace_ids: tuple[TraceId, ...] = ()
    """The OpenTelemetry trace of each traced attempt, oldest first: a run that pauses and
    resumes runs once per attempt, each in its own trace."""
    model: str | None = None
    """The model its latest attempt asked for, as its ``run_started`` says: what a resume
    answered by no message, or by one that names none, asks for again (ADR-0097)."""

    @property
    def all_answered(self) -> bool:
        """Whether every pending request of a paused run has been answered."""
        return self.status == "paused" and all(
            request.tool_call_id in self.answers for request in self.pending
        )


class Proposal(BaseModel):
    """A change proposed by one participant for another to accept or reject."""

    model_config = ConfigDict(frozen=True)

    id: ProposalId
    change: ProposedChange
    proposed_by: Actor
    rationale: str | None = None
    status: Literal["pending", "accepted", "rejected"] = "pending"
    thread_id: ThreadId | None = None

    @property
    def artifact_id(self) -> ArtifactId:
        """The artifact the proposal creates, changes or archives."""
        return self.change.artifact_id


class Revision(BaseModel):
    """One immutable version of an artifact (ADR-0004)."""

    model_config = ConfigDict(frozen=True)

    artifact_id: ArtifactId
    version: int
    kind: str
    data: dict[str, JsonValue]
    patch: Patch | None = None
    actor: Actor
    proposal_id: ProposalId | None = None
    archived: bool = False
    trace_id: TraceId | None = None
    """The OpenTelemetry trace the change was committed in, if it was traced; set by the
    workspace (ADR-0033)."""
    at: datetime | None = None
    """When it was committed: its events' ``ts``, set by the storage that saves it. A revision
    saved before artifactr stamped one has none."""


# ─── outcomes ─────────────────────────────────────────────────────────────────


class _Outcome(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_extra=tag_required)

    seq: int | None = None
    """The sequence number of the last event the command appended, set by the workspace."""


class Applied(_Outcome):
    """The change was applied: the artifact is now at ``version``."""

    type: Literal["applied"] = "applied"
    artifact_id: ArtifactId
    version: int


class Proposed(_Outcome):
    """The change was recorded as a proposal instead of being applied."""

    type: Literal["proposed"] = "proposed"
    proposal_id: ProposalId


class Resolved(_Outcome):
    """A proposal was accepted (the artifact is now at ``version``) or rejected."""

    type: Literal["resolved"] = "resolved"
    proposal_id: ProposalId
    decision: Literal["accept", "reject"]
    version: int | None = None


class Recorded(_Outcome):
    """The command was recorded; it changed no artifact."""

    type: Literal["recorded"] = "recorded"
    run_id: RunId | None = None
    """The run a message or an answer started or resumed, or ``None`` if it started none.

    Only the runner that carries the command out knows it, so the runner sets it, and core
    never does (ADR-0048).
    """


Outcome = Annotated[Applied | Proposed | Resolved | Recorded, Field(discriminator="type")]
"""What a command did, discriminated by ``type``."""


# ─── state in, changes out ────────────────────────────────────────────────────

_EMPTY: Mapping[Any, Any] = MappingProxyType({})


@dataclass(frozen=True)
class State:
    """The slice of a workspace that core needs to decide one command.

    Each mapping holds what the host loaded, keyed by id. A key whose value is ``None`` was
    looked up and does not exist; a missing key was not loaded (see :func:`needs`).
    """

    artifacts: Mapping[ArtifactId, Versioned[Artifact] | None] = field(default=_EMPTY)
    proposals: Mapping[ProposalId, Proposal | None] = field(default=_EMPTY)
    threads: Mapping[ThreadId, Thread | None] = field(default=_EMPTY)
    runs: Mapping[RunId, Run | None] = field(default=_EMPTY)
    messages: Mapping[MessageId, bool] = field(default=_EMPTY)
    """Whether each message id is already used in the workspace (ADR-0045)."""


@dataclass(frozen=True)
class Needs:
    """Ids a host must load into :class:`State` before core can decide a command."""

    artifacts: frozenset[ArtifactId] = frozenset()
    proposals: frozenset[ProposalId] = frozenset()
    threads: frozenset[ThreadId] = frozenset()
    runs: frozenset[RunId] = frozenset()
    messages: frozenset[MessageId] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.artifacts or self.proposals or self.threads or self.runs or self.messages)


@dataclass(frozen=True)
class CommitResult:
    """Everything a host persists after a command, in one transaction.

    ``artifacts``, ``proposals``, ``threads`` and ``runs`` are entities to insert or replace;
    ``revisions`` are appended; ``messages`` are message ids to record as used; ``events`` are
    appended to the log in order; ``said`` is the text of those that say something, kept for search
    in the same transaction (ADR-0121).
    """

    outcome: Applied | Proposed | Resolved | Recorded
    events: tuple[KnownEvent, ...] = ()
    artifacts: tuple[Versioned[Artifact], ...] = ()
    revisions: tuple[Revision, ...] = ()
    proposals: tuple[Proposal, ...] = ()
    threads: tuple[Thread, ...] = ()
    runs: tuple[Run, ...] = ()
    messages: tuple[MessageId, ...] = ()
    said: tuple[Said, ...] = ()
