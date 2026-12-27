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
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from pydantic import BaseModel, ConfigDict
from pydantic_ai import (
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    ModelResponsePart,
    RetryFeedbackPart,
    TextContent,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from artifactr.core import (
    SEARCH_TOOLS,
    Artifact,
    ArtifactId,
    CompactionId,
    Proposal,
    ProposalId,
    ThreadMode,
    Versioned,
)
from lattice_core.text import names

CHANGES: Final = "<workspace-changes>"
"""How a message of notes on what others changed starts."""

_PROPOSAL = re.compile(r"\bprp_\w+")
"""A proposal's id, as artifactr makes one."""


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


def without(
    messages: list[ModelMessage],
    hidden: Collection[str],
    *,
    run_id: str | None = None,
) -> list[ModelMessage]:
    """The messages without what names something hidden from whom the turn acts for.

    A thread's messages are everyone's in it, and an artifact may be hidden from some of them: a
    turn for one of those isn't sent what an earlier turn, for another, was shown or read of it
    (ADR-0062). Left out are:

    - what the agent was told of a hidden artifact, or of a proposal about one, and the notes of
      what changed that name one;
    - a tool call that names one, in its arguments or in what it returned. The call and its result
      both go, so nothing says there was something to leave out;
    - from there on, what a model thought in an earlier run, which it may have thought of that.

    What people and the agent said stays: everyone in the thread reads it.

    Args:
        messages: The messages a request would send.
        hidden: The ids of what is hidden: artifacts, and proposals about them.
        run_id: The run the request is of, by pydantic-ai's id. Its own calls stay, and what they
            returned: they were carried out as whom the turn acts for. A run that paused and goes
            on has a new id, so its earlier segments are a turn's before it.
            Every message of it has the id until pydantic-ai merges neighbours to send them,
            which it does after its hooks.
    """
    runs: frozenset[str] = frozenset[str]() if run_id is None else frozenset({run_id})
    dropped, emptied = _withheld(messages, hidden, runs)
    if not dropped and not emptied:
        return messages
    first = min(dropped | emptied)[0]
    kept = messages[:first]
    for i, message in enumerate(messages[first:], first):
        if isinstance(message, ModelRequest):
            told = [part for j, part in enumerate(message.parts) if (i, j) not in dropped]
            if told:
                kept.append(replace(message, parts=told))
        elif _own(message, runs):
            kept.append(message)
        else:
            said = [
                _unlinked(part, emptied=(i, j) in emptied)
                for j, part in enumerate(message.parts)
                if (i, j) not in dropped and not isinstance(part, ThinkingPart)
            ]
            if said:
                kept.append(replace(message, parts=said, provider_response_id=None))
    return kept


type _Place = tuple[int, int]
"""Where a part is: its message's index, and its own in it."""


def _withheld(
    messages: Sequence[ModelMessage],
    hidden: Collection[str],
    runs: frozenset[str],
    *,
    lookups: bool = True,
) -> tuple[set[_Place], set[_Place]]:
    """The parts to leave out, and the calls to leave without their arguments.

    A call an earlier run paused on, and this one was given the answer to, must stay for the
    answer to be one: only its arguments go.

    A lookup of the chat is left out for anyone with something hidden, whatever it says, and is
    tied to no artifact: ``lookups=False`` leaves them out of what is looked at (ADR-0121).
    """
    dropped: set[_Place] = set()
    emptied: set[_Place] = set()
    calls: dict[str, tuple[_Place, bool]] = {}  # by the call's id: an earlier run's, and if named
    for i, message in enumerate(messages if hidden else ()):
        own = _own(message, runs)
        for j, part in enumerate(message.parts):
            if not lookups and getattr(part, "tool_name", None) in SEARCH_TOOLS:
                continue
            if isinstance(part, ToolCallPart):
                calls.pop(part.tool_call_id, None)  # a local server may use an id again
                if not own:
                    # What a lookup of the chat found may be of what is hidden, whatever its
                    # text says: an earlier run's lookups go (artifactr ADR-0121).
                    named = part.tool_name in SEARCH_TOOLS or names(part.args_as_dict(), hidden)
                    calls[part.tool_call_id] = ((i, j), named)
                    if named:
                        dropped.add((i, j))
            elif isinstance(part, ToolReturnPart):
                call, named = calls.get(part.tool_call_id, (None, False))
                if own:
                    if call in dropped:
                        dropped.discard(call)
                        emptied.add(call)
                elif named or names(part.model_response_str(), hidden):
                    dropped.add((i, j))
                    if call is not None:
                        dropped.add(call)
            elif isinstance(part, RetryFeedbackPart):
                # It answers no call, and quotes the answer of the model's that couldn't be used.
                if not own and names(part.model_response(), hidden):
                    dropped.add((i, j))
            elif isinstance(part, UserPromptPart) and _tells(part, hidden, own=own):
                dropped.add((i, j))
    return dropped, emptied


def ties(
    messages: Sequence[ModelMessage], known: Mapping[ArtifactId, Collection[str]]
) -> dict[tuple[int, int], set[ArtifactId]]:
    """The artifacts each part shows: those it is left out for when they are hidden.

    It is :func:`without`'s own rule, asked of one artifact at a time, so the two can't differ,
    except that a lookup of the chat is tied to none: what a line rests on one of is marked
    ``looked_up``, and counts as tied to anything hidden from its reader (ADR-0121).

    Args:
        messages: The messages.
        known: The artifacts to look for, each with the ids that name it: its own, and those of
            the proposals about it.

    Returns:
        For each part that shows any, by its message's index and its own in it, which.
    """
    found: dict[_Place, set[ArtifactId]] = {}
    for artifact, ids in known.items():
        for place in _withheld(messages, ids, frozenset(), lookups=False)[0]:
            found.setdefault(place, set()).add(artifact)
    return found


def _own(message: ModelMessage, runs: frozenset[str]) -> bool:
    return message.run_id in runs


def _tells(part: UserPromptPart, hidden: Collection[str], *, own: bool) -> bool:
    """Whether a message is one artifactr told the agent, of something hidden."""
    if (mark := _mark(part)) is not None:
        return mark.artifact_id in hidden or any(p in hidden for p in mark.proposals or ())
    text = part.content
    return (
        not own  # a run's own notes are of what whom it acts for may see
        and isinstance(text, str)
        and text.startswith(CHANGES)
        and names(text, hidden)
    )


def _unlinked(part: ModelResponsePart, *, emptied: bool) -> ModelResponsePart:
    """A part without its provider's id for it, which would ask for the thoughts left out."""
    if isinstance(part, ToolCallPart):
        return replace(part, id=None, args={} if emptied else part.args)
    return replace(part, id=None) if isinstance(part, TextPart) else part


def proposals_in(messages: Iterable[ModelMessage]) -> set[ProposalId]:
    """The proposals the messages name: those the agent was told of, and those its calls made.

    A call that proposed a new artifact returned the proposal's id alone, so whether what it says
    is hidden is known only by the proposal.
    """
    found: set[ProposalId] = set()
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolReturnPart):
                found.update(_PROPOSAL.findall(part.model_response_str()))
            elif isinstance(part, UserPromptPart) and (mark := _mark(part)) is not None:
                found.update(mark.proposals or ())
    return found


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
