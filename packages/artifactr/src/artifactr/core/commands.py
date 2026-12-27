"""Commands: intents to change a workspace.

Commands are the only way anything changes (ADR-0002). Every surface, from agent tools to
REST, WebSocket and MCP, turns its input into one of these and submits it through
``Workspace.commit``. Commands carry the identifiers of anything they create, so core stays
deterministic.
"""

from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictInt,
    model_validator,
)

from artifactr.core.feedback import FeedbackTarget
from artifactr.core.ids import (
    ArtifactId,
    CompactionId,
    LineId,
    MessageId,
    ProposalId,
    RunId,
    ThreadId,
    new_artifact_id,
    new_compaction_id,
    new_message_id,
    new_proposal_id,
    new_thread_id,
)
from artifactr.core.limits import Strategy, ThreadSettingKey
from artifactr.core.patches import Patch
from artifactr.core.tagged import tag_required

ThreadMode = Literal["edit", "suggest"]
"""How agents change artifacts in a thread: directly, or always through proposals."""

MODEL_NAME: Final = r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$"
"""How a gateway names a model: letters, digits and ``._:/@+-``, starting with a letter or digit."""

MessageKind = Literal["message", "notice"]
"""What a message is for: the thread's agent acts on a ``message``, while a ``notice`` informs
people and starts or steers no turn (ADR-0051)."""


def _not_empty(value: str) -> str:
    if not value:
        raise ValueError("an id is never empty")
    return value


_NOT_EMPTY: Final = AfterValidator(_not_empty)
"""What an id a command gives a new item must be: not empty, so the item's route reaches it
(ADR-0063). It is checked, not documented, so the id keeps its schema."""


class _Command(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", json_schema_extra=tag_required)


class CreateArtifact(_Command):
    """Create an artifact.

    If the artifact type's write policy (or the thread's mode) requires an agent to propose,
    the command is recorded as a proposal with ``proposal_id`` instead.
    """

    type: Literal["create_artifact"] = "create_artifact"
    artifact_id: Annotated[ArtifactId, _NOT_EMPTY] = Field(default_factory=new_artifact_id)
    kind: str
    data: dict[str, JsonValue]
    thread_id: ThreadId | None = None
    proposal_id: Annotated[ProposalId, _NOT_EMPTY] = Field(default_factory=new_proposal_id)


class EditArtifact(_Command):
    """Apply a patch to an artifact, based on a specific version.

    If the artifact type's write policy (or the thread's mode) requires an agent to propose,
    the command is recorded as a proposal with ``proposal_id`` instead.
    """

    type: Literal["edit_artifact"] = "edit_artifact"
    artifact_id: ArtifactId
    base_version: int = Field(ge=1)
    patch: Patch
    summary: str | None = None
    thread_id: ThreadId | None = None
    proposal_id: Annotated[ProposalId, _NOT_EMPTY] = Field(default_factory=new_proposal_id)


class ArchiveArtifact(_Command):
    """Archive an artifact. Archived artifacts can be read but not changed."""

    type: Literal["archive_artifact"] = "archive_artifact"
    artifact_id: ArtifactId
    base_version: int = Field(ge=1)
    thread_id: ThreadId | None = None
    proposal_id: Annotated[ProposalId, _NOT_EMPTY] = Field(default_factory=new_proposal_id)


ProposedChange = Annotated[
    CreateArtifact | EditArtifact | ArchiveArtifact, Field(discriminator="type")
]
"""A change that a proposal would make when accepted."""


class ProposeChange(_Command):
    """Propose a change for someone else to accept, whatever the write policy."""

    type: Literal["propose_change"] = "propose_change"
    proposal_id: Annotated[ProposalId, _NOT_EMPTY] = Field(default_factory=new_proposal_id)
    change: ProposedChange
    rationale: str | None = None


class RespondToProposal(_Command):
    """Accept or reject a pending proposal.

    ``changes`` is an optional patch applied on top of the proposed result when accepting, so a
    person can accept a proposal with their own edits.
    """

    type: Literal["respond_to_proposal"] = "respond_to_proposal"
    proposal_id: ProposalId
    decision: Literal["accept", "reject"]
    changes: Patch | None = None
    reason: str | None = None


class CreateThread(_Command):
    """Create a thread."""

    type: Literal["create_thread"] = "create_thread"
    thread_id: Annotated[ThreadId, _NOT_EMPTY] = Field(default_factory=new_thread_id)
    title: str = ""
    stand_in: bool = False
    """Whether ``title`` only stands in until the chat is named (ADR-0123): the first line of what
    started it, which a name the application works out from the message, or a person's own,
    replaces. A chat with no title stands in too. A chat started with a name that someone chose,
    by an automation, an incident or a connected app, is not."""


class PostMessage(_Command):
    """Post a message, or a notice, in a thread, attributed to the actor who commits it."""

    type: Literal["post_message"] = "post_message"
    thread_id: ThreadId
    message_id: Annotated[MessageId, _NOT_EMPTY] = Field(default_factory=new_message_id)
    content: str = Field(min_length=1)
    kind: MessageKind = "message"
    model: str | None = Field(default=None, min_length=1, max_length=128, pattern=MODEL_NAME)
    """The model to answer with, by the name the host's ``model_for`` knows (ADR-0097), or the
    thread's default when ``None``. It applies when this message starts a new turn: one that
    joins a running turn, through its watcher, is answered by the turn's model. A notice
    starts no turn, so it names none. A name is up to 128 letters, digits and ``._:/@+-``,
    starting with a letter or digit, as gateways name models; the events that record it read
    any string, as logs written before hold."""

    @model_validator(mode="after")
    def _no_model_on_notice(self) -> Self:
        if self.kind == "notice" and self.model is not None:
            raise ValueError("a notice starts no turn, so it names no model")
        return self


class SetFocus(_Command):
    """Set the artifacts a thread is focused on."""

    type: Literal["set_focus"] = "set_focus"
    thread_id: ThreadId
    artifact_ids: tuple[ArtifactId, ...]


class SetThreadMode(_Command):
    """Switch a thread between ``edit`` and ``suggest`` mode."""

    type: Literal["set_thread_mode"] = "set_thread_mode"
    thread_id: ThreadId
    mode: ThreadMode


THREAD_TITLE_MAX: Final = 80
"""The most characters of a chat's name, the length the portal cuts the first line of a chat's
first message to."""


def _one_line(value: str) -> str:
    """A name as it is kept: one line, its whitespace folded to single spaces, never empty."""
    title = " ".join(value.split())
    if not title:
        raise ValueError("a name has words in it")
    return title


ThreadTitle = Annotated[str, Field(max_length=THREAD_TITLE_MAX), AfterValidator(_one_line)]
"""A name a person gives a chat: up to :data:`THREAD_TITLE_MAX` characters as written, kept as one
line with its whitespace folded, never empty. The catalog's arguments count the same."""


class RenameThread(_Command):
    """Change a thread's name. Whoever may post in it may."""

    type: Literal["rename_thread"] = "rename_thread"
    thread_id: ThreadId
    title: ThreadTitle
    only_if_standing_in: bool = False
    """Rename it only if its name is still standing in for one (ADR-0123), decided where the
    rename is carried out, so that a name a person gave meanwhile is never replaced. A thread that
    is named records nothing. Every rename, this one's included, ends the standing in."""


class SetThreadSetting(_Command):
    """Set one of a thread's own limits, or let it follow the settings again (ADR-0113).

    One at a time, so that two people who change different ones don't undo each other's. It is
    bounded by what the workspace allows, and a maximum by what its model can read too; a value
    past either is refused with the most that may be set. How it is compacted is a preference,
    which the workspace doesn't bound (ADR-0116).
    """

    type: Literal["set_thread_setting"] = "set_thread_setting"
    thread_id: ThreadId
    key: ThreadSettingKey
    """``compact:auto``, whether it is compacted by itself; ``compact:at``, at what percent of
    its maximum; ``compact:how``, by which strategy; ``compact:keep``, how much of its messages
    stays, in percent; or ``context-max``, the most tokens it may use with ``model``."""

    model: str | None = Field(default=None, min_length=1, max_length=128, pattern=MODEL_NAME)
    """Whose maximum ``context-max`` sets: a model the application offers, by its name. Given
    for ``context-max``, and for nothing else."""

    value: StrictBool | StrictInt | Strategy | None
    """On or off for ``compact:auto``, a strategy for ``compact:how``, a whole number for the
    others, or ``None`` to follow the settings again. It is always given, so that leaving it out
    unsets nothing."""

    @model_validator(mode="after")
    def _fits_its_key(self) -> Self:
        if (self.model is not None) != (self.key == "context-max"):
            raise ValueError("context-max is set for a model, and no other setting names one")
        wanted = {"compact:auto": bool, "compact:how": str}.get(self.key, int)
        if self.value is not None and type(self.value) is not wanted:
            raise ValueError(
                "compact:auto is on or off, compact:how is a strategy, and the others are whole"
                " numbers"
            )
        return self


class CompactThread(_Command):
    """Compact a thread: leave old tool results out and summarize older turns (ADR-0110, 0112).

    Nothing is deleted: the thread's history stays whole, and only each request's messages are
    shorter. What the cut is, and so how much is left out, is worked out from the thread's
    history by whoever carries the command out, which core doesn't read. The summary is asked of
    a model there, too, and checked.
    """

    type: Literal["compact_thread"] = "compact_thread"
    thread_id: ThreadId
    compaction_id: Annotated[CompactionId, _NOT_EMPTY] = Field(default_factory=new_compaction_id)
    note: str = ""
    """What the person asked to keep. Recorded with the compaction, and passed on to the model
    that summarizes the older turns."""


ADDED_TAG: Final = "people-added"
"""The tag around what people added to a summary, in what its agent is sent."""

MOST_ADDED: Final = 20
"""The most lines of people's own a summary may have."""


def _own_words(text: str) -> str:
    """A person's line as it is kept: one line, that can't end the block it is sent in."""
    line = " ".join(text.split())
    if not line:
        raise ValueError("a line has words in it")
    if ADDED_TAG in line.lower():
        raise ValueError(f"a line can't have {ADDED_TAG!r} in it")
    return line


OwnWords = Annotated[str, Field(max_length=400), AfterValidator(_own_words)]
"""A line a person adds to a summary."""


class EditSummary(_Command):
    """Take lines out of a thread's summary, and add lines in a person's own words (ADR-0117).

    Only a person may. A line with a quote is never reworded: it is taken out, and another may be
    added. All of it is one change, so that a thread's start changes once however many lines it is
    of. The version before is kept in the log, and the thread's history is as it was.
    """

    type: Literal["edit_summary"] = "edit_summary"
    thread_id: ThreadId
    of: CompactionId
    """The version whose lines these are. It is refused if another is in effect by then: whoever
    edits would change what they haven't read."""

    compaction_id: Annotated[CompactionId, _NOT_EMPTY] = Field(default_factory=new_compaction_id)
    takes_out: tuple[Annotated[LineId, _NOT_EMPTY], ...] = Field(default=(), max_length=500)
    """The lines to take out, by id: the summary's, and those people added."""

    adds: tuple[OwnWords, ...] = Field(default=(), max_length=MOST_ADDED)

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if not self.takes_out and not self.adds:
            raise ValueError("an edit takes a line out or adds one")
        return self


class UndoCompaction(_Command):
    """Put back what a thread's agent read before a compaction, or a change of one (ADR-0117).

    Only a person may. It names an earlier version, or none for the messages whole, and is itself
    undone by naming the version it replaced. What people added to the summary since goes with it.
    """

    type: Literal["undo_compaction"] = "undo_compaction"
    thread_id: ThreadId
    of: CompactionId
    """The version in effect as whoever undoes it read it. It is refused if another is by then."""

    to: Annotated[CompactionId, _NOT_EMPTY] | None = None
    """The version to put back, or ``None`` for the messages whole."""

    compaction_id: Annotated[CompactionId, _NOT_EMPTY] = Field(default_factory=new_compaction_id)


class AnswerDeferred(_Command):
    """Answer a paused run's question, or approve or deny one of its tool calls."""

    type: Literal["answer_deferred"] = "answer_deferred"
    run_id: RunId
    tool_call_id: str
    answer: JsonValue = None
    approved: bool | None = None
    by_message: bool = False
    """Whether the answer is a message the person posted in the thread, which search finds as
    that message and not again as an answer (ADR-0121)."""


class GiveFeedback(_Command):
    """Give feedback of a registered type on an artifact version, a thread, a turn or a message.

    ``value`` holds the feedback type's fields; core validates it against the type, checks the
    type can be given on the target, and checks the target exists.
    """

    type: Literal["give_feedback"] = "give_feedback"
    feedback_type: str
    target: FeedbackTarget
    value: dict[str, JsonValue] = {}


Command = Annotated[
    CreateArtifact
    | EditArtifact
    | ArchiveArtifact
    | ProposeChange
    | RespondToProposal
    | CreateThread
    | PostMessage
    | SetFocus
    | SetThreadMode
    | RenameThread
    | SetThreadSetting
    | CompactThread
    | EditSummary
    | UndoCompaction
    | AnswerDeferred
    | GiveFeedback,
    Field(discriminator="type"),
]
"""Any command, discriminated by ``type``."""
