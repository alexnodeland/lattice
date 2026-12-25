"""What a thread's agent has been shown of its workspace, and what to add when it changes.

A provider's prompt cache keeps a request's start: its tools, its instructions, then the thread
from its beginning. A change anywhere in it is a change to everything after it. So the state of
the workspace is told once and then only added to (ADR-0109): each artifact the thread follows is
shown whole, then as the lines that changed, in messages saved with the thread's own.

Each such message carries a mark beside its text, which is saved and never sent: what it shows, of
which version, and the text the agent has of it then. What the agent has been shown is read back
from the marks of the messages a request holds, and from nothing else, so what a message no longer
there had shown is shown again.

A compaction (ADR-0110) leaves each old tool result out, and a piece that tells an artifact as
lines that changed, or as what ``read_artifact`` returned, needs the whole it was told against. So
a mark also names the compaction in effect when its piece was told, and a request leaves out every
artifact piece told under another: its artifacts are then unshown, and each is shown whole again.
"""

import difflib
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace

from pydantic import BaseModel, ConfigDict
from pydantic_ai import (
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    TextContent,
    ToolReturnPart,
    UserPromptPart,
)

from artifactr.core import (
    Artifact,
    ArtifactId,
    CompactionId,
    Proposal,
    ProposalId,
    ThreadMode,
    Versioned,
)


class _Mark(BaseModel):
    """What one message shows: an artifact at a version, the thread's mode, or proposals."""

    model_config = ConfigDict(frozen=True)

    artifact_id: ArtifactId | None = None
    version: int | None = None
    """The artifact's version; ``None`` for one the thread no longer follows."""

    text: str = ""
    """The artifact's text as the agent then has it, which the next change is told against."""

    compaction: CompactionId | None = None
    """The compaction in effect when an artifact's piece was told; ``None`` before the first, and
    in every chat from before compaction existed."""

    mode: ThreadMode | None = None
    proposals: tuple[ProposalId, ...] | None = None


@dataclass
class Shown:
    """What a request's messages have shown the agent."""

    artifacts: dict[ArtifactId, tuple[int, str]] = field(
        default_factory=dict[ArtifactId, tuple[int, str]]
    )
    """The artifacts it follows, as it knows them: each one's version and text."""

    mode: ThreadMode = "edit"
    proposals: tuple[ProposalId, ...] = ()
    """Its own proposals that await review."""


def shown(messages: Iterable[ModelMessage]) -> Shown:
    """Read back what the messages have shown, from their marks."""
    known = Shown()
    for message in messages:
        for part in message.parts if isinstance(message, ModelRequest) else ():
            if (mark := _mark(part)) is None:
                continue
            if mark.artifact_id is not None:
                known.artifacts.pop(mark.artifact_id, None)
                if mark.version is not None:
                    known.artifacts[mark.artifact_id] = (mark.version, mark.text)
            known.mode = mark.mode or known.mode
            known.proposals = known.proposals if mark.proposals is None else mark.proposals
    return known


def without(messages: list[ModelMessage], hidden: Collection[ArtifactId]) -> list[ModelMessage]:
    """The messages without what they show of hidden artifacts.

    A thread's messages are everyone's in it, and an artifact may be hidden from some of them: a
    turn for one of those isn't sent what an earlier turn, for another, was shown (ADR-0062).
    """
    if not hidden:
        return messages
    kept: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            parts = [part for part in message.parts if not _shows(part, hidden)]
            if len(parts) < len(message.parts):
                if parts:
                    kept.append(replace(message, parts=parts))
                continue
        kept.append(message)
    return kept


def mode_told(mode: ThreadMode, words: str) -> UserPromptPart:
    """Tell the thread's mode, in these words."""
    return _told(words, _Mark(mode=mode))


def proposals_told(proposals: Sequence[Proposal]) -> UserPromptPart:
    """Tell which of the agent's proposals await review."""
    listed = ", ".join(f"{p.id} (for {p.artifact_id})" for p in proposals)
    return _told(
        f"Your proposals awaiting review: {listed}."
        if proposals
        else "None of your proposals awaits review now.",
        _Mark(proposals=tuple(p.id for p in proposals)),
    )


def unfollowed_told(
    artifact_id: ArtifactId, *, compaction: CompactionId | None = None
) -> UserPromptPart:
    """Tell that the thread no longer follows an artifact."""
    return _told(
        f"This thread no longer follows {artifact_id}: what you were shown of it may be out of "
        "date.",
        _Mark(artifact_id=artifact_id, compaction=compaction),
    )


def artifact_told(
    artifact: Versioned[Artifact],
    text: str,
    *,
    before: tuple[int, str] | None = None,
    just_read: bool = False,
    compaction: CompactionId | None = None,
) -> UserPromptPart:
    """Show an artifact the thread follows.

    Args:
        artifact: The artifact, as it is now.
        text: Its text for the agent, as much of it as is shown.
        before: The version the agent was last shown, if it was, and its text then: the lines that
            changed are shown, where they are shorter than the whole.
        just_read: Whether the request already holds the text, as ``read_artifact`` returned it.
        compaction: The compaction in effect, which the piece is marked with.
    """
    body = text
    if just_read:
        body = "As read_artifact returned it to you."
    elif before is not None:
        version, was = before
        # The first two lines name the files compared.
        lines = list(difflib.unified_diff(was.splitlines(), text.splitlines(), n=0, lineterm=""))
        changed = "\n".join([f"The lines that changed since version {version}:", *lines[2:]])
        if not lines:
            body = f"What is shown of it is as it was in version {version}."
        elif len(changed) < len(text):
            body = changed
    archived = " archived" if artifact.archived else ""
    return _told(
        f'<artifact id="{artifact.id}" kind="{artifact.kind}" version="{artifact.version}"'
        f"{archived}>\n{body}\n</artifact>",
        _Mark(artifact_id=artifact.id, version=artifact.version, text=text, compaction=compaction),
    )


def told_before(part: ModelRequestPart, compaction: CompactionId | None) -> bool:
    """Whether a part tells of an artifact as of another compaction than the one in effect."""
    mark = _mark(part)
    return mark is not None and mark.artifact_id is not None and mark.compaction != compaction


def returned(messages: Iterable[ModelMessage], tool: str, text: str) -> bool:
    """Whether the messages hold this very text as a tool's result."""
    return any(
        isinstance(part, ToolReturnPart) and part.tool_name == tool and part.content == text
        for message in messages
        for part in message.parts
    )


def _told(text: str, mark: _Mark) -> UserPromptPart:
    given = mark.model_dump(mode="json", exclude_defaults=True)
    text = f"<workspace-state>\n{text}\n</workspace-state>"
    return UserPromptPart([TextContent(text, metadata={"artifactr.shown": given})])


def _mark(part: ModelRequestPart) -> _Mark | None:
    match part:
        case UserPromptPart(content=[TextContent(metadata={"artifactr.shown": given})]):
            return _Mark.model_validate(given)
        case _:
            return None


def _shows(part: ModelRequestPart, artifacts: Collection[ArtifactId]) -> bool:
    mark = _mark(part)
    return mark is not None and mark.artifact_id in artifacts
