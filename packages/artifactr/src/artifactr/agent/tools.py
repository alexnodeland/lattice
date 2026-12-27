"""The generic tools every artifact-aware agent gets.

They cover what works for any artifact type: listing, reading, creating, editing text, and
archiving. Structured edits (adding a task to a plan) belong in the application's own tools,
which call ``ctx.deps.workspace.commit`` the same way.

Tools raise :class:`~artifactr.core.Rejection` as-is; :class:`ArtifactWorkspace` turns
rejections into retries with the rejection's message.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Final

from pydantic import Field, JsonValue
from pydantic_ai import CallDeferred, FunctionToolset, RunContext, ToolDefinition

from artifactr.agent.conversation import read_text, search_text, summaries_text
from artifactr.agent.enforced import own_capability
from artifactr.agent.session import Session
from artifactr.core import (
    Applied,
    ArchiveArtifact,
    Artifact,
    ArtifactId,
    CreateArtifact,
    EditArtifact,
    Outcome,
    ProposeChange,
    Proposed,
    Question,
    Resolved,
    SetFocus,
    Versioned,
)
from artifactr.telemetry import annotate
from artifactr.telemetry.attributes import ARTIFACT_ID
from artifactr.workspace import Workspace
from lattice_core.capabilities import Capability

ARTIFACT_TOOLS: Final[Mapping[str, str]] = {
    "list_artifacts": "artifactr.list_artifacts",
    "read_artifact": "artifactr.read_artifact",
    "create_artifact": "artifactr.create_artifact",
    "edit_text": "artifactr.edit_text",
    "archive_artifact": "artifactr.archive_artifact",
    "ask_user": "artifactr.ask_user",
    "search_conversation": "artifactr.search_conversation",
    "read_conversation": "artifactr.read_conversation",
    "read_summaries": "artifactr.read_summaries",
}
"""Each of :func:`artifact_tools`' tools, named as the capability it is, for lattice-core's
``Enforced``. All but ``ask_user`` are :class:`~artifactr.capabilities.ArtifactrProvider`'s
capabilities: a call is checked as the capability, and carried out as the thread's agent, in its
run, which an outside agent's ``artifactr.edit_text`` is not."""

ASK_USER: Final[Capability] = own_capability(
    "artifactr.ask_user",
    "Ask the people in this thread one to four questions, and wait for their answers.",
    tier="read",
    action="artifactr:post_message",
)
"""``ask_user`` as a capability, for lattice-core's ``OwnTools``: it asks the thread's own
person, reads nothing and changes nothing, and so is a read that needs no approval."""

SEARCH_CAPABILITIES: Final[tuple[Capability, ...]] = tuple(
    own_capability(name, description, tier="read", action="artifactr:read_history")
    for name, description in (
        (
            "artifactr.search_conversation",
            "Find words anywhere in this conversation, even in tool results that were left out.",
        ),
        (
            "artifactr.read_conversation",
            "Read what was said around one thing in this conversation.",
        ),
        ("artifactr.read_summaries", "Read this conversation's summary and its earlier versions."),
    )
)
"""The tools that look the agent's own chat up, as capabilities, for lattice-core's ``OwnTools``.

Each is a read of the thread's own history as its person may read it, and reads nothing else:
the chat already carries what it read, so a search of it needs no mark (RFC-0018)."""

ARTIFACT_ARGUMENT: Final = "artifactr.artifact"
"""The key of a tool's metadata that says which argument names the artifact a call is about.

``artifact_id`` is taken where a tool doesn't say. A call is recorded with its artifact, so a
reader who may not see the one doesn't see the other (ADR-0084).
"""

# Tools annotate their context as RunContext[...] literally: pydantic-ai detects context-taking
# tools by that annotation, and a type alias would hide it.
Context = RunContext[Session[Any]]


def artifact_tools(
    types: Sequence[type[Artifact]], *, ask: bool = False
) -> FunctionToolset[Session[Any]]:
    """Build the generic toolset for the given artifact types.

    Args:
        types: The artifact types the agent may create; their JSON Schemas are described to
            the model once, so tool definitions never change between requests.
        ask: Whether to include ``ask_user``, which asks questions and pauses the run until
            someone answers them (ADR-0083).
            The agent's ``output_type`` must then include ``DeferredToolRequests``.
    """
    # A refusal says what to fix, and a small model may miss an edit's text more than once. The
    # count starts again with each success.
    toolset = FunctionToolset[Session[Any]](max_retries=3)
    schemas = "\n".join(
        f"- {t.kind}: {json.dumps(t.model_json_schema(), separators=(',', ':'))}" for t in types
    )

    @toolset.tool
    async def list_artifacts(ctx: RunContext[Session[Any]], kind: str | None = None) -> str:
        """List the artifacts in the workspace, optionally of one kind.

        Args:
            kind: Only list artifacts of this kind.
        """
        return await list_artifacts_text(ctx.deps.workspace, kind)

    @toolset.tool
    async def read_artifact(ctx: RunContext[Session[Any]], artifact_id: str) -> str:
        """Read an artifact's current version. You will then be told when others change it.

        Args:
            artifact_id: The artifact to read.
        """
        artifact = await ctx.deps.workspace.artifact(artifact_id)
        await follow(ctx, artifact.id)
        return artifact_text(artifact, as_tool_result=True)

    @toolset.tool(
        description=f"Create an artifact of one of these kinds, whose data must match its "
        f"JSON Schema:\n{schemas}"
    )
    async def create_artifact(
        ctx: RunContext[Session[Any]], kind: str, data: dict[str, Any]
    ) -> str:
        command = CreateArtifact(kind=kind, data=data, thread_id=ctx.deps.thread_id)
        annotate({ARTIFACT_ID: command.artifact_id})  # the tool's span; it has no artifact_id
        outcome = await ctx.deps.workspace.commit(command)
        if isinstance(outcome, Applied):
            await follow(ctx, outcome.artifact_id)
        return describe_outcome(outcome)

    @toolset.tool
    async def edit_text(
        ctx: RunContext[Session[Any]],
        artifact_id: str,
        old: str,
        new: str,
        field: str = "text",
        summary: str | None = None,
        propose: bool = False,
        rationale: str | None = None,
    ) -> str:
        """Replace one exact passage of an artifact's text field.

        Args:
            artifact_id: The artifact to edit.
            old: Text that occurs exactly once in the field now. Include enough context to make
                it unique. Use an empty string only to write into an empty field.
            new: The replacement text.
            field: The text field to edit.
            summary: A short description of the change, shown to others.
            propose: Propose the change for someone to review instead of applying it.
            rationale: Why you propose it; used with ``propose``.
        """
        artifact = await ctx.deps.workspace.artifact(artifact_id)
        edit = artifact.edit_text(
            old, new, field=field, summary=summary, thread_id=ctx.deps.thread_id
        )
        outcome = await submit(ctx.deps.workspace, edit, propose=propose, rationale=rationale)
        await follow(ctx, artifact.id)
        return describe_outcome(outcome)

    @toolset.tool
    async def archive_artifact(ctx: RunContext[Session[Any]], artifact_id: str) -> str:
        """Archive an artifact that is no longer needed. It stays readable.

        Args:
            artifact_id: The artifact to archive.
        """
        artifact = await ctx.deps.workspace.artifact(artifact_id)
        command = artifact.archive(thread_id=ctx.deps.thread_id)
        return describe_outcome(await ctx.deps.workspace.commit(command))

    @toolset.tool(prepare=_offered)
    async def search_conversation(
        ctx: RunContext[Session[Any]], query: str, limit: int = 10, before: str | None = None
    ) -> str:
        """Find words anywhere in this conversation, even in tool results left out of it.

        Words in any case, the last may be a beginning.

        Args:
            query: The words to look for, up to 500 characters.
            limit: How many hits, up to 50.
            before: The page's ``before`` that an earlier search gave, for the page after it.
        """
        found = await ctx.deps.workspace.search(
            ctx.deps.thread_id, query, limit=limit, before=before
        )
        return search_text(found, query)

    @toolset.tool(prepare=_offered)
    async def read_conversation(
        ctx: RunContext[Session[Any]], around: int, limit: int = 10, start: int = 0
    ) -> str:
        """Read what was said around a hit of search_conversation, in order.

        It says where to go on if it is cut; a long one is read on from a character.

        Args:
            around: The number of the hit.
            limit: How many things in all, up to 50.
            start: The character of the hit to start from, counting from 0.
        """
        lines = await ctx.deps.workspace.said(ctx.deps.thread_id, around=around, limit=limit)
        return read_text(lines, around, start, limit)

    @toolset.tool(prepare=_offered)
    async def read_summaries(ctx: RunContext[Session[Any]]) -> str:
        """Read this conversation's summary in effect and the versions before it."""
        return await summaries_text(ctx.deps.workspace, ctx.deps.thread_id)

    if ask:

        @toolset.tool_plain
        async def ask_user(
            questions: Annotated[list[Question], Field(min_length=1, max_length=4)],
        ) -> JsonValue:
            """Ask the people in this thread one to four questions, and wait for their answers.

            Ask only what you can't decide yourself, and ask together what you need at once.
            Each question offers two to four options, each a short label and what choosing it
            means. Mark the option you would choose ``recommended``. Set ``multiple`` where more
            than one may apply, and ``other`` where a person may need to answer in their own
            words. You get each question back with the labels chosen and any words of their
            own, or, if they replied in a message instead, their reply.

            Args:
                questions: The questions, each with a short header such as ``Due date``.
            """
            del questions  # validated: the request carries them, as its arguments
            raise CallDeferred(metadata={"kind": "question"})

    return toolset


async def _offered(ctx: Context, tool: ToolDefinition) -> ToolDefinition | None:
    """Offer a tool that looks the chat up only to a run segment that was started offering it."""
    return tool if tool.name in ctx.deps.offered else None


async def follow(ctx: RunContext[Session[Any]], artifact_id: ArtifactId) -> None:
    """Add an artifact to the thread's focus, so the agent hears about changes to it.

    A tool of an application's, or of a package's, that makes an artifact calls it too.
    """
    workspace = ctx.deps.workspace
    thread = await workspace.thread(ctx.deps.thread_id)
    if artifact_id not in thread.focus:
        await workspace.commit(
            SetFocus(thread_id=thread.id, artifact_ids=(*thread.focus, artifact_id))
        )


async def list_artifacts_text(
    workspace: Workspace, kind: str | None = None, *, include_archived: bool = False
) -> str:
    """List a workspace's artifacts as text, one per line.

    Args:
        workspace: The workspace to list.
        kind: Only list artifacts of this kind.
        include_archived: List archived artifacts too, marked as archived.
    """
    artifacts = await workspace.artifacts(kind=kind, include_archived=include_archived)
    if not artifacts:
        return "There are no artifacts yet."
    return "\n".join(
        f"- {a.id} ({a.kind}, v{a.version}{', archived' if a.archived else ''})" for a in artifacts
    )


def artifact_text(artifact: Versioned[Artifact], *, as_tool_result: bool = False) -> str:
    """Render an artifact for a model: a header line, then its text.

    Args:
        artifact: The artifact.
        as_tool_result: Whether the text is an agent's tool result, which the gateway's
            guardrails read: its ``render_for_tool`` text rather than its ``render_for_agent``.
    """
    state = " (archived)" if artifact.archived else ""
    header = f"{artifact.id} ({artifact.kind}, v{artifact.version}){state}"
    data = artifact.data
    return f"{header}\n\n{data.render_for_tool() if as_tool_result else data.render_for_agent()}"


async def submit(
    workspace: Workspace,
    change: EditArtifact | ArchiveArtifact | CreateArtifact,
    *,
    propose: bool = False,
    rationale: str | None = None,
) -> Applied | Proposed:
    """Commit a change, or propose it for review when ``propose`` is set."""
    if propose:
        return await workspace.commit(ProposeChange(change=change, rationale=rationale))
    return await workspace.commit(change)


def describe_outcome(outcome: Outcome) -> str:
    """Tell a model what its command did, whatever the outcome."""
    match outcome:
        case Applied():
            return f"Done: {outcome.artifact_id} is now at version {outcome.version}."
        case Proposed():
            return (
                f"Proposed as {outcome.proposal_id}. A person will review it; you will be told "
                "whether it was accepted."
            )
        case Resolved(decision="reject"):
            return f"Rejected {outcome.proposal_id}."
        case Resolved():
            return (
                f"Accepted {outcome.proposal_id}: the artifact is now at version {outcome.version}."
            )
        case _:  # recorded: a command that changed no artifact
            return "Done."
