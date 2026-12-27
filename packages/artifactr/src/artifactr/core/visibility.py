"""What an actor may not see in a workspace, and how what it reads looks without it.

A thread or artifact is visible to the workspace unless the application restricts it (lattice
RFC-0001). The application's ``hidden`` hook answers with the exceptions for one actor, and
every read leaves them out: a hidden item is missing, an envelope about one is dropped, and an
artifact event committed from a hidden thread keeps its artifact's history whole but loses the
thread and run it came from.
"""

from collections.abc import Set as AbstractSet
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from artifactr.core.actors import Actor, AgentActor
from artifactr.core.artifacts import Artifact, Versioned
from artifactr.core.events import (
    WORKSPACE_SCOPED,
    ArtifactArchived,
    ArtifactChanged,
    ArtifactCreated,
    DeferredRequest,
    DroppedLine,
    Envelope,
    Event,
    FeedbackGiven,
    FocusChanged,
    ProposalCreated,
    ProposalResolved,
    RunPaused,
    SummaryLine,
    ThreadCompacted,
    ToolCalled,
    ToolReturned,
)
from artifactr.core.feedback import ArtifactTarget
from artifactr.core.ids import ArtifactId, ThreadId
from artifactr.core.said import SEARCH_TOOLS
from artifactr.core.state import Compaction, Proposal, Revision, Run, Thread
from lattice_core.text import names


class Hides(Protocol):
    """The threads and artifacts an actor may not see in one workspace.

    :class:`Visibility` is one; so is any object with these two sets, such as an access
    library's own answer.
    """

    @property
    def threads(self) -> AbstractSet[ThreadId]:
        """The threads hidden from the actor."""
        ...

    @property
    def artifacts(self) -> AbstractSet[ArtifactId]:
        """The artifacts hidden from the actor."""
        ...


class Visibility(BaseModel):
    """The threads and artifacts an actor may not see in one workspace: nothing by default."""

    model_config = ConfigDict(frozen=True)

    threads: frozenset[ThreadId] = frozenset()
    artifacts: frozenset[ArtifactId] = frozenset()


def hides_nothing(hidden: Hides) -> bool:
    """Whether nothing is hidden, so every read is as stored."""
    return not hidden.threads and not hidden.artifacts


def artifact_of(envelope: Envelope) -> ArtifactId | None:
    """The artifact an envelope's event is about, if it is about one."""
    match envelope.event:
        case ArtifactCreated() | ArtifactChanged() | ArtifactArchived() | ProposalResolved():
            return envelope.event.artifact_id
        case ProposalCreated(change=change):
            return change.artifact_id
        case FeedbackGiven(target=ArtifactTarget(artifact_id=artifact_id)):
            return artifact_id
        case ToolCalled() | ToolReturned():
            return envelope.event.artifact_id
        case _:
            return None


def seen(envelope: Envelope, hidden: Hides) -> Envelope | None:
    """An envelope as an actor who may not see ``hidden`` reads it, or None if they don't.

    An envelope about a hidden artifact, or in a hidden thread, is dropped, but for an artifact
    or proposal event from a hidden thread: it is kept, without the thread, run and trace it
    came from, so a visible artifact's history stays whole. Nothing kept names a hidden thread
    or artifact: a hidden thread's agent is named without its thread, a focus without hidden
    artifacts, a tool call, its result or a request to approve one without its text where that
    names one, and a summary without what it says of one.
    """
    if hides_nothing(hidden):
        return envelope
    if artifact_of(envelope) in hidden.artifacts:
        return None
    from_hidden = envelope.thread_id in hidden.threads
    if from_hidden and envelope.event.type not in WORKSPACE_SCOPED:
        return None
    update: dict[str, object] = {
        "actor": seen_actor(envelope.actor, hidden),
        "event": _seen_event(envelope.event, hidden),
    }
    if from_hidden:
        update |= {"thread_id": None, "run_id": None, "traceparent": None}
    return envelope.model_copy(update=update)


def _seen_event(event: Event, hidden: Hides) -> Event:
    """An event kept for an actor, without the hidden threads and artifacts it names."""
    update: dict[str, object] = {}
    if getattr(event, "thread_id", None) in hidden.threads:
        update |= {"thread_id": None, "run_id": None}
    match event:
        case FocusChanged(artifact_ids=focus):
            update["artifact_ids"] = _shown_of(focus, hidden)
        case ProposalCreated(change=change) if change.thread_id in hidden.threads:
            update["change"] = change.model_copy(update={"thread_id": None})
        case ProposalResolved(proposed_by=proposer):
            update["proposed_by"] = seen_actor(proposer, hidden)
        case ToolCalled(tool_name=tool) if tool in SEARCH_TOOLS and hidden.artifacts:
            # What a lookup of the chat found may be of what is hidden, whatever the text says:
            # it is left out for anyone who has something hidden (artifactr ADR-0121).
            update |= {"args_summary": "", "args_truncated": True}
        case ToolReturned(tool_name=tool) if tool in SEARCH_TOOLS and hidden.artifacts:
            update |= {"summary": "", "truncated": True}
        case ToolCalled(args_summary=args) if names(args, hidden.artifacts):
            update |= {"args_summary": "", "args_truncated": True}
        case ToolReturned(summary=summary) if names(summary, hidden.artifacts):
            update |= {"summary": "", "truncated": True}
        case RunPaused(requests=requests):
            update["requests"] = tuple(seen_request(r, hidden) for r in requests)
        case ThreadCompacted():
            update |= _seen_summary(event, hidden)
        case _:
            pass
    return event.model_copy(update=update) if update else event


def seen_request(request: DeferredRequest, hidden: Hides) -> DeferredRequest:
    """What a paused run waits on, as the actor reads it.

    A call to approve that names a hidden artifact loses what it says, and says so. A question is
    the agent's to everyone in the thread, as its messages are, and stays.
    """
    said = [request.args, request.review]
    if request.kind == "approval" and any(names(of, hidden.artifacts) for of in said):
        return request.model_copy(update={"args": {}, "review": {}, "withheld": True})
    return request


def seen_run(run: Run, hidden: Hides) -> Run:
    """A visible thread's run as the actor reads it: what it waits on as the log shows it."""
    return run.model_copy(update={"pending": tuple(seen_request(r, hidden) for r in run.pending)})


def seen_actor(actor: Actor, hidden: Hides) -> Actor:
    """An actor as one who may not see ``hidden`` reads it.

    A hidden thread's agent names no thread or run.
    """
    if isinstance(actor, AgentActor) and actor.thread_id in hidden.threads:
        return actor.model_copy(update={"thread_id": "", "run_id": None})
    return actor


def seen_artifact[A: Artifact](artifact: Versioned[A], hidden: Hides) -> Versioned[A]:
    """A visible artifact as the actor reads it: a hidden thread's agent names no thread."""
    return artifact.model_copy(update={"updated_by": seen_actor(artifact.updated_by, hidden)})


def seen_revision(revision: Revision, hidden: Hides) -> Revision:
    """A visible artifact's revision as the actor reads it.

    One made by a hidden thread's agent names neither its thread nor the trace it ran in.
    """
    actor = seen_actor(revision.actor, hidden)
    if actor == revision.actor:
        return revision
    return revision.model_copy(update={"actor": actor, "trace_id": None})


def seen_thread(thread: Thread, hidden: Hides) -> Thread:
    """A visible thread as the actor reads it.

    Its focus is without hidden artifacts, and so is its compaction: a request sent for the actor
    is built from this one, so what a summary says is hidden here alone (ADR-0112).
    """
    if not hidden.artifacts:
        return thread
    update: dict[str, object] = {"focus": _shown_of(thread.focus, hidden)}
    if (compaction := thread.compaction) is not None:
        update["compaction"] = compaction.model_copy(update=_seen_summary(compaction, hidden))
    return thread.model_copy(update=update)


def _seen_summary(of: Compaction | ThreadCompacted, hidden: Hides) -> dict[str, object]:
    """What a compaction says, as the actor reads it: the fields that differ.

    A line whose quote is of a hidden artifact goes, and so does an open item about one. What the
    model wrote after it had read one may be of it, whatever it quotes: of such a line the quote
    alone is left, which the actor may read where it was said, and of one that wasn't kept, only
    why. The artifacts the summary leaves out are those the actor may see, and nothing says that
    there were others.
    """
    lines = [line for line in of.lines if hidden.artifacts.isdisjoint(line.artifacts)]
    return {
        "lines": tuple(_unsaid(line, hidden) for line in lines),
        "dropped": tuple(_unsaid(line, hidden) for line in of.dropped),
        "carries": tuple(c for c in of.carries if hidden.artifacts.isdisjoint(c.artifacts)),
        "left_out": _shown_of(of.left_out, hidden),
    }


def _unsaid[L: (SummaryLine, DroppedLine)](line: L, hidden: Hides) -> L:
    """A line without its model's words, where the model had read a hidden artifact."""
    if hidden.artifacts.isdisjoint(line.read) and not (line.looked_up and hidden.artifacts):
        return line
    return line.model_copy(update={"text": "", "read": _shown_of(line.read, hidden)})


def _shown_of(artifacts: tuple[ArtifactId, ...], hidden: Hides) -> tuple[ArtifactId, ...]:
    return tuple(a for a in artifacts if a not in hidden.artifacts)


def seen_proposal(proposal: Proposal, hidden: Hides) -> Proposal | None:
    """A proposal as the actor reads it, or None if its artifact is hidden.

    A proposal from a hidden thread is kept, without the thread or its agent's.
    """
    if proposal.artifact_id in hidden.artifacts:
        return None
    thread, change = proposal.thread_id, proposal.change
    return proposal.model_copy(
        update={
            "proposed_by": seen_actor(proposal.proposed_by, hidden),
            "thread_id": None if thread in hidden.threads else thread,
            "change": (
                change.model_copy(update={"thread_id": None})
                if change.thread_id in hidden.threads
                else change
            ),
        }
    )
