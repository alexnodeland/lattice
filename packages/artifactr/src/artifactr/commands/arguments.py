"""Each of artifactr's commands' arguments: what its JSON Schema says, and what a provider reads.

The catalog's input schemas are these models' (lattice RFC-0014). A provider bound to the
application's workspaces validates a call's arguments with the model its command names
(:data:`artifactr.commands.ARGUMENTS`) before it carries the command out, as
:class:`artifactr.capabilities.ArtifactrCatalogProvider` does. Each refuses a field it doesn't
know.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

__all__ = [
    "Arguments",
    "ArtifactArguments",
    "CompactArguments",
    "CreateArguments",
    "DeferredArguments",
    "EditArguments",
    "EditSummaryArguments",
    "EditTextArguments",
    "EventsArguments",
    "FeedbackArguments",
    "FeedbackTarget",
    "FileArguments",
    "FocusArguments",
    "ListArguments",
    "ModeArguments",
    "NewThreadArguments",
    "NoArguments",
    "OnArtifact",
    "OnMessage",
    "OnThread",
    "OnTurn",
    "PageArguments",
    "PostArguments",
    "ProposalArguments",
    "ProposeTextArguments",
    "ReadThreadArguments",
    "RenameArguments",
    "RunArguments",
    "SearchArguments",
    "SettingArguments",
    "ThreadArguments",
    "UndoCompactionArguments",
]


class Arguments(BaseModel):
    """A command's arguments: frozen, and refusing a field they don't know."""

    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)


class PageArguments(Arguments):
    """A page of a list ordered by id."""

    after: str | None = None
    """Read after this id, from the last page."""
    limit: int = Field(default=100, ge=1, le=500)
    """How many to read."""


class NoArguments(Arguments):
    """No arguments: the command reads its workspace."""


class ThreadArguments(Arguments):
    """One thread."""

    thread_id: str
    """The thread."""


class ReadThreadArguments(ThreadArguments):
    """A thread, and its events after a sequence number."""

    after_seq: int = Field(default=0, ge=0)
    """Read the thread's events after this sequence number, to read what came since."""


class SearchArguments(ThreadArguments):
    """Words to look for in what was said in a thread."""

    query: str = Field(min_length=1, max_length=500)
    """What to look for: words, in any case, of which the last may be only a beginning. It is
    text, never syntax; where no one said the words, it is looked for as typed."""
    limit: int = Field(default=10, ge=1, le=50)
    """At most this many hits."""
    before: str | None = None
    """The ``next`` of the page before, to read the page after it."""


class NewThreadArguments(Arguments):
    """A new thread."""

    title: str | None = None
    """Its title; one is made from its first message if omitted."""


class PostArguments(Arguments):
    """A message to post."""

    text: str = Field(min_length=1)
    """The message."""
    thread_id: str | None = None
    """The thread to post in; a new one is started if omitted."""


class RunArguments(Arguments):
    """One run."""

    run_id: str
    """The run."""


class EventsArguments(Arguments):
    """The workspace's events after a sequence number."""

    after_seq: int = Field(default=0, ge=0)
    """Read the workspace's events after this sequence number."""
    limit: int = Field(default=100, ge=1, le=1000)
    """How many to read."""


class ListArguments(Arguments):
    """The workspace's artifacts, optionally of one kind."""

    kind: str | None = None
    """Only list artifacts of this kind."""


class ArtifactArguments(Arguments):
    """One artifact."""

    artifact_id: str
    """The artifact."""


class CreateArguments(Arguments):
    """A new artifact."""

    kind: str
    """The kind of artifact to create: one the application registers."""
    data: dict[str, Any]
    """Its data, which must match its kind's JSON Schema."""


class EditTextArguments(ArtifactArguments):
    """A passage of an artifact's text field to replace."""

    old: str
    """Text that occurs exactly once in the field now; an empty string writes an empty field."""
    new: str
    """The replacement text."""
    field: str = "text"
    """The text field to edit."""
    summary: str | None = None
    """A short description of the change, shown to others."""


class ProposeTextArguments(EditTextArguments):
    """A passage of an artifact's text field to propose replacing."""

    rationale: str | None = None
    """Why you propose it, shown to the person who reviews it."""


class EditArguments(ArtifactArguments):
    """JSON Patch operations on an artifact's data, at the version they were made against."""

    base_version: int = Field(ge=1)
    """The version you read: the edit is refused if the artifact has changed since."""
    operations: list[dict[str, Any]] = Field(min_length=1)
    """JSON Patch operations on the artifact's data."""
    summary: str | None = None
    """A short description of the change, shown to others."""


class ProposalArguments(Arguments):
    """An answer to a proposal."""

    proposal_id: str
    """The proposal."""
    accept: bool
    """Whether to accept it, applying its change, or reject it."""
    reason: str | None = None
    """Why, shown to whoever proposed it."""


class OnArtifact(Arguments):
    """Feedback on one version of an artifact."""

    kind: Literal["artifact"]
    artifact_id: str
    """The artifact."""
    version: int = Field(ge=1)
    """Its version the feedback is on."""


class OnThread(Arguments):
    """Feedback on a whole thread."""

    kind: Literal["thread"]
    thread_id: str
    """The thread."""


class OnTurn(Arguments):
    """Feedback on an agent's turn: its run."""

    kind: Literal["turn"]
    run_id: str
    """The run."""


class OnMessage(Arguments):
    """Feedback on one message in a thread."""

    kind: Literal["message"]
    message_id: str
    """The message."""
    thread_id: str
    """The thread it was posted in."""
    run_id: str | None = None
    """For an agent's message, the run that posted it."""


type FeedbackTarget = Annotated[
    OnArtifact | OnThread | OnTurn | OnMessage, Field(discriminator="kind")
]
"""What feedback is on, by ``kind``: core's targets, as a call names them."""


class FeedbackArguments(Arguments):
    """Feedback of a type the application registers."""

    feedback_type: str = Field(min_length=1)
    """The feedback type: one the application registers."""
    target: FeedbackTarget
    """What the feedback is on: an artifact's version, a thread, a turn or a message."""
    value: dict[str, Any] = Field(default_factory=dict[str, Any])
    """The feedback type's fields."""


class DeferredArguments(Arguments):
    """An answer to a deferred tool's call."""

    call_id: str
    """The deferred call."""
    approved: bool
    """Whether to let it go ahead."""


class FocusArguments(Arguments):
    """What is open beside a thread."""

    artifact_id: str | None
    """What is open; none if omitted."""


class ModeArguments(ThreadArguments):
    """A thread's mode."""

    mode: Literal["edit", "suggest"]
    """``edit`` changes artifacts directly; ``suggest`` proposes changes for people to accept."""


class RenameArguments(ThreadArguments):
    """A thread's new name."""

    title: str = Field(min_length=1, max_length=80)
    """The new name: one line of up to 80 characters. Whitespace is folded to single spaces."""


class SettingArguments(ThreadArguments):
    """One of a thread's own limits."""

    key: Literal["compact:auto", "compact:at", "compact:how", "compact:keep", "context-max"]
    """``compact:auto``: whether it is compacted by itself, ``true`` or ``false``.
    ``compact:at``: how much of its maximum it may use before that, in percent. ``compact:how``:
    by which strategy, ``newest``, ``fade`` or ``words``. ``compact:keep``: how much of its
    messages stays, in percent. ``context-max``: the most tokens it may use with ``model``."""
    model: str | None = Field(default=None, min_length=1, max_length=128)
    """The model ``context-max`` is for, by the name the application offers it under; given for
    ``context-max`` and for nothing else."""
    value: StrictBool | StrictInt | Literal["newest", "fade", "words"] | None
    """What to set it to, or ``null`` to follow the settings of whoever started the thread
    again."""


class CompactArguments(ThreadArguments):
    """A thread to compact."""

    note: str = ""
    """What to keep, in a few words. It is recorded with the compaction, and the model that
    summarizes the older turns is asked to keep it."""


class EditSummaryArguments(ThreadArguments):
    """What to change in a thread's summary."""

    of: str
    """The version of the summary that was read: another in effect by then refuses the edit."""

    takes_out: tuple[str, ...] = ()
    """The lines to take out, by id."""

    adds: tuple[str, ...] = ()
    """Lines to add, in the person's own words."""


class UndoCompactionArguments(ThreadArguments):
    """Which compaction of a thread to undo, or change of its summary, and to what."""

    of: str
    """The version in effect that was read: another by then refuses it."""

    to: str | None = None
    """The version to put back, or none for the messages whole."""


class FileArguments(ArtifactArguments):
    """A page of a native file's text."""

    page: int = Field(default=1, ge=1)
    """The page to read, of a file read a page at a time."""
