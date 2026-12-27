"""Workspaces: tenant-scoped handles over artifacts, threads and the log (ADR-0011).

Every read and write goes through a :class:`Workspace`, each of whose methods asks the application's
``authorize`` hook first, with the action it takes (ADR-0056). Every write goes through
:meth:`Workspace.commit` or :meth:`Workspace.record`, which run core's rules inside one storage
transaction (ADR-0002, ADR-0018); a command passes the application's ``checks`` of its type first
(ADR-0073). Each commit is traced as an ``artifactr.commit {type}`` span, and what commits and facts
do is counted in artifactr's metrics. Every envelope records the W3C trace context of the span it
was committed in, and every revision that span's trace (ADR-0033).
"""

import asyncio
import contextlib
import dataclasses
import functools
import logging
import math
import time
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from datetime import datetime, timedelta
from typing import Final, Literal, Protocol, cast, overload

from opentelemetry.metrics import MeterProvider
from opentelemetry.trace import StatusCode, TracerProvider
from pydantic import BaseModel, ConfigDict

from artifactr.core import (
    MAX_QUERY,
    MAX_SAID,
    MOST_HITS,
    PAGE,
    Actor,
    Applied,
    ArchiveArtifact,
    Artifact,
    ArtifactId,
    ArtifactTarget,
    Ceiling,
    Command,
    CommitResult,
    Compaction,
    CreateArtifact,
    CreateThread,
    Cut,
    EditArtifact,
    Envelope,
    Fact,
    Forbidden,
    GiveFeedback,
    Hit,
    InvalidState,
    JsonPatch,
    Line,
    MessageId,
    MessageKind,
    MessageTarget,
    Note,
    NotFound,
    Outcome,
    PostMessage,
    Proposal,
    ProposalId,
    ProposeChange,
    Proposed,
    Recorded,
    Rejection,
    Resolved,
    RespondToProposal,
    Revision,
    Run,
    RunId,
    RunStarted,
    RunStatus,
    Search,
    Searched,
    SetThreadSetting,
    State,
    SummaryUnchanged,
    SystemActor,
    TenantId,
    Thread,
    ThreadCompacted,
    ThreadContext,
    ThreadCreated,
    ThreadId,
    ThreadTarget,
    ThreadUsage,
    ToolReturned,
    TurnTarget,
    ValidationFailed,
    Versioned,
    WorkspaceId,
    change_notes,
    commit,
    create_artifact,
    delivered_to,
    extract_of,
    is_agent,
    needs,
    new_message_id,
    record,
    search_of,
    thread_context,
    thread_usage,
)
from artifactr.core.commands import (
    AnswerDeferred,
    CompactionId,
    CompactThread,
    EditSummary,
    RenameThread,
    SetFocus,
    SetThreadMode,
    UndoCompaction,
)
from artifactr.core.visibility import (
    Hides,
    Visibility,
    hides_nothing,
    seen,
    seen_artifact,
    seen_proposal,
    seen_revision,
    seen_run,
    seen_thread,
)
from artifactr.telemetry import (
    Telemetry,
    command_attributes,
    current_trace_id,
    current_traceparent,
    outcome_attributes,
    record_events,
)
from artifactr.telemetry.attributes import (
    ACTOR_KIND,
    COMMAND_TYPE,
    ERROR_TYPE,
    OUTCOME,
    REJECTION,
    TENANT_ID,
    WORKSPACE_ID,
)
from artifactr.telemetry.metrics import COMMANDS, COMMIT_DURATION
from artifactr.telemetry.traces import untraced
from artifactr.workspace.limits import Limits, WindowOf
from artifactr.workspace.reader import EVERYONE, NOBODY, Reader, reader_of
from artifactr.workspace.storage import Heard, HistoryChunk, Scope, Storage
from lattice_core.text import holds_nul, names

logger = logging.getLogger("artifactr.workspace")

ACTIONS: Final = frozenset(
    {
        "artifactr:open",
        "artifactr:read_workspaces",
        # commands, by their type
        "artifactr:create_artifact",
        "artifactr:edit_artifact",
        "artifactr:archive_artifact",
        "artifactr:propose_change",
        "artifactr:respond_to_proposal",
        "artifactr:create_thread",
        "artifactr:post_message",
        "artifactr:set_focus",
        "artifactr:set_thread_mode",
        "artifactr:set_thread_setting",
        "artifactr:compact_thread",
        "artifactr:answer_deferred",
        "artifactr:give_feedback",
        "artifactr:stop_run",
        # what a turn a message starts asks as its author: answering with the model it names
        "artifactr:use_model",
        # what a person does beside the workspace's commands: a native file's upload over HTTP
        "artifactr:create_native_file",
        # what the agent does beside the workspace, for the person it acts for
        "artifactr:run_connected_code",
        # the agent's runs, and consumers of the log
        "artifactr:record",
        "artifactr:claim_thread",
        "artifactr:save_cursor",
        # reads
        "artifactr:read_artifacts",
        "artifactr:read_threads",
        "artifactr:read_proposals",
        "artifactr:read_runs",
        "artifactr:read_history",
        "artifactr:read_events",
        "artifactr:read_cursors",
    }
)
"""Every action a :class:`Workspace` asks ``authorize`` about: the complete catalog.

An action is ``artifactr:`` and a name. A command's is its ``type``, except a compaction nobody
asked for, which is recorded as a step of its turn (ADR-0114). A read's is ``read_`` and what it
reads, and opening a workspace is ``artifactr:open``. ``artifactr:read_workspaces``, listing a
tenant's workspaces, is the one asked with no workspace.
"""


MAX_COUNT: Final = 2**63 - 1
"""The largest ``seq`` or count a read takes: what PostgreSQL's ``bigint`` holds."""


class Access(BaseModel):
    """What an actor is about to do in a workspace, as ``authorize`` hears it."""

    model_config = ConfigDict(frozen=True)

    action: str
    """One of :data:`ACTIONS`."""

    thread_id: ThreadId | None = None
    """The thread it is about, when it names one."""

    artifact_id: ArtifactId | None = None
    """The artifact it is about, when it names one."""

    model: str | None = None
    """The model it is about: ``artifactr:use_model``'s, the name a message asked to answer with
    (ADR-0097). It is not a workspace item, so an ``authorize`` that scopes by item, as grantr's
    does, asks it of the thread; one that limits models reads it here."""


Authorize = Callable[[TenantId, WorkspaceId | None, Actor, Access], Awaitable[bool]]
"""Decides whether an actor may take an action in a workspace of its tenant.

:class:`Workspaces` holds it, and every :class:`Workspace` it opens asks it in each method,
before anything is read or written: so every REST request, WebSocket command, MCP tool call
and in-process call is checked alike. A refusal raises :class:`~artifactr.core.Forbidden`.
The workspace is ``None`` only for listing a tenant's workspaces, which spans the tenant.
"""

Hidden = Callable[[TenantId, WorkspaceId, Actor], Awaitable[Hides]]
"""The threads and artifacts an actor may not see in a workspace (lattice RFC-0001).

:class:`Workspaces` holds it, and every read leaves out what it returns: a listing skips a
hidden item, a single read of one raises :class:`~artifactr.core.NotFound` as a missing one
does, and the log drops the envelopes about one. An open subscription asks again every
``hidden_refresh``. It answers with a :class:`~artifactr.core.Visibility`, or any object with
its ``threads`` and ``artifacts``.
"""

Changes = Versioned[Artifact] | CreateArtifact | None
"""The data a command makes or changes, as a :data:`Gate` hears it (ADR-0081).

It is the artifact an edit, or an accepted proposal, changes, as storage holds it; or the
:class:`~artifactr.core.CreateArtifact` that makes one, a proposal's among them. It is ``None``
for a command that changes no artifact's data, such as an archive or a rejected proposal, and
for one on an artifact that doesn't exist.
"""

Gate = Callable[["Workspace", Command, Changes], Awaitable[None]]
"""Refuses a command while an integration it needs is off in the workspace (ADR-0081).

:class:`Workspaces` holds it, and :meth:`Workspace.commit` calls it once the command's targets
pass ``hidden`` and before ``authorize`` hears the command, so a refusal says nothing about the
actor's grants, and nothing about a hidden artifact. It is given the committing handle, the
command, and the :data:`Changes` it makes, read without asking ``authorize``. It refuses with
:class:`~artifactr.core.NotEnabled`; anything else it raises fails the command as an error.
Reads and facts are never gated.
"""

OnOpen = Callable[[TenantId, WorkspaceId], Awaitable[None]]
"""Called each time :meth:`Workspaces.open` opens a workspace, after ``authorize`` allows it.

It starts a workspace's background work, such as a feedback mirror, so it must be idempotent:
a permission check has no side effects.
"""

DirectWrites = Callable[[TenantId, WorkspaceId], Awaitable[frozenset[str]]]
"""The kinds whose agents' writes apply directly in a thread in Auto, in a tenant's workspace."""

Check = Callable[["Workspace", Command], Awaitable[None]]
"""Refuses a command before it commits, for what the application knows and core doesn't.

:class:`Workspaces` holds them by command ``type``, and :meth:`Workspace.commit` calls the one
for a command's type once ``authorize`` allows the command and core's own checks of what it
names pass, and before its transaction, with the committing handle: so a check reads the
workspace as the command's actor, ``workspace.actor``. A ``propose_change`` is checked under
``"propose_change"``, whatever change it wraps. A check refuses with a
:class:`~artifactr.core.Rejection`, such as :class:`~artifactr.core.ValidationFailed` or
:class:`~artifactr.core.InvalidState`; anything else it raises fails the command as an error.
It reads before the commit and holds nothing, so what it read may change before the command
commits. Facts are recorded unchecked: they are the runner's, not people's (ADR-0073).
"""


_OPEN: Final = Access(action="artifactr:open")

_NOTHING: Final = Visibility()

_WORKSPACES_PAGE: Final = 500
"""How many workspace ids :meth:`Workspaces.list` reads from storage at a time, whatever its
``limit``: a database can't take any number as a page's size."""


class _ReadsPage(Protocol):
    """Reads the newest page of a thread's log, before a ``seq`` if one is given."""

    async def __call__(
        self, *, threads: Collection[ThreadId], before_seq: int | None, last: int
    ) -> list[Envelope]: ...


class ThreadBusy(InvalidState):
    """Another run holds the thread."""


@dataclasses.dataclass(frozen=True)
class ArtifactLease:
    """A lease on an artifact: who holds it, and until when (ADR-0071)."""

    artifact_id: ArtifactId
    holder: str
    expires_at: datetime


class ArtifactBusy(InvalidState):
    """Another holder has the artifact's lease (ADR-0071).

    Attributes:
        lease: The lease that refused it, so a caller can say who has the artifact, or None if
            it ended between the refusal and the read: then the artifact may be free already.
    """

    def __init__(self, artifact_id: ArtifactId, lease: ArtifactLease | None) -> None:
        if lease is None:
            message = f"artifact {artifact_id} is busy, and its lease ended before it was read"
        else:
            message = (
                f"artifact {artifact_id} is held by {lease.holder} until "
                f"{lease.expires_at.isoformat()}"
            )
        super().__init__(message)
        self.lease = lease


class Workspaces:
    """Opens scoped :class:`Workspace` handles over one storage.

    Args:
        storage: Where workspaces are kept.
        types: The artifact types this application accepts. Others are rejected even if they
            are registered, so clients cannot create arbitrary types. ``None`` accepts every
            registered type.
        checks: The application's checks of commands, by command ``type``, each called before
            a command of that type commits; none if omitted.
        authorize: Whether an actor may take an action, asked by every handle in each of its
            methods; allows everything if omitted.
        on_open: Called each time a workspace is opened, once ``authorize`` allows it.
        hidden: The threads and artifacts an actor may not see, which every read leaves out;
            hides nothing if omitted.
        gate: Refuses a command while an integration it needs is off, before ``authorize``
            hears it; gates nothing if omitted.
        direct_writes: The kinds whose agents' writes apply directly in a thread in Auto, in a
            workspace, asked on each agent's write (ADR-0009); without it, those whose
            ``write_policy`` is ``"direct"``. Give it
            :func:`~artifactr.workspace.direct_writes_from`.
        limits: Where a chat's limits come from: the settings that bound them, and what each
            model can read (ADR-0113). Without it, lattice-core's defaults, and no maximum.
        hidden_refresh: How often an open subscription asks ``hidden`` again.
        tracer_provider: Where commit spans go. Defaults to the global tracer provider.
        meter_provider: Where artifactr's metrics go. Defaults to the global meter provider.
    """

    def __init__(
        self,
        storage: Storage,
        *,
        types: Iterable[type[Artifact]] | None = None,
        checks: Mapping[str, Check] | None = None,
        authorize: Authorize | None = None,
        on_open: OnOpen | None = None,
        hidden: Hidden | None = None,
        gate: Gate | None = None,
        direct_writes: DirectWrites | None = None,
        limits: Limits | None = None,
        hidden_refresh: timedelta = timedelta(seconds=30),
        tracer_provider: TracerProvider | None = None,
        meter_provider: MeterProvider | None = None,
    ) -> None:
        self._context = _Context(
            storage=storage,
            kinds=None if types is None else frozenset(t.kind for t in types),
            checks=dict(checks or {}),
            authorize=authorize,
            hidden=hidden,
            gate=gate,
            direct_writes=direct_writes,
            limits=limits or Limits(),
            hidden_refresh=hidden_refresh.total_seconds(),
            telemetry=Telemetry(tracer_provider=tracer_provider, meter_provider=meter_provider),
        )
        self._on_open = on_open

    async def open(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, *, actor: Actor
    ) -> "Workspace":
        """Return a handle on a tenant's workspace, acting as ``actor``.

        This and :meth:`keeper` are the only places a tenant id enters; nothing on the handle can
        reach another tenant. Opening asks ``authorize`` for ``artifactr:open``, then calls
        ``on_open``.

        Raises:
            Forbidden: If ``authorize`` refuses the actor this workspace.
        """
        return await self._opened(tenant_id, workspace_id, actor, reader_of(actor))

    async def keeper(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, *, actor: SystemActor
    ) -> "Workspace":
        """Return a handle for the application's own jobs, which reads what is private too.

        It is opened as :meth:`open` opens one, and acts as ``actor``. What differs is what it
        reads: everybody's private chats and files (ADR-0122). A job that works on a whole
        workspace needs it: taking up the turns a dead process left
        (:meth:`~artifactr.agent.Runner.recover`), and deleting what nothing names any more, which
        would otherwise take what only a private chat names for unused. Never give it to a person,
        an agent or a client: a handle for one comes from :meth:`open`.

        Raises:
            Forbidden: If ``authorize`` refuses the actor this workspace.
        """
        return await self._opened(tenant_id, workspace_id, actor, EVERYONE)

    async def _opened(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, actor: Actor, reader: Reader
    ) -> "Workspace":
        _check_text(tenant_id, workspace_id, actor)
        workspace = Workspace(self._context, Scope(tenant_id, workspace_id), actor, reader)
        await workspace.check(_OPEN)
        if self._on_open is not None:
            await self._on_open(tenant_id, workspace_id)
        return workspace

    # Last in the class: below it, ``list`` in an annotation would name this method.
    async def list(
        self,
        tenant_id: TenantId,
        *,
        actor: Actor,
        after: WorkspaceId | None = None,
        limit: int = 100,
    ) -> list[WorkspaceId]:
        """Return a page of the tenant's workspaces that ``actor`` may open, ordered by id.

        A workspace is listed once its log has an event. Listing spans the tenant, so it asks
        ``authorize`` for ``artifactr:read_workspaces`` with no workspace, then for
        ``artifactr:open`` in each workspace it finds, and leaves out those refused (ADR-0058).
        It opens none of them, so ``on_open`` is not called. A page is full unless the list
        has ended; pass its last id as ``after`` for the next.

        Raises:
            Forbidden: If ``authorize`` refuses the actor the list.
            ValidationFailed: If ``limit`` is below 1.
        """
        _check_text(tenant_id, actor, after)
        context = self._context
        await context.check(tenant_id, None, actor, Access(action="artifactr:read_workspaces"))
        if limit < 1:
            raise ValidationFailed("limit must be at least 1", [])
        found: list[WorkspaceId] = []
        while len(found) < limit:
            wanted = min(limit - len(found), _WORKSPACES_PAGE)
            page = await context.storage.workspaces(
                tenant_id, reader=reader_of(actor), after=after, limit=wanted
            )
            found += [w for w in page if await context.allows(tenant_id, w, actor, _OPEN)]
            if len(page) < wanted:
                break
            after = page[-1]
        return found


@dataclasses.dataclass(frozen=True)
class _Context:
    """What every handle of one :class:`Workspaces` shares."""

    storage: Storage
    kinds: frozenset[str] | None
    checks: Mapping[str, Check]
    authorize: Authorize | None
    hidden: Hidden | None
    gate: Gate | None
    direct_writes: DirectWrites | None
    limits: Limits
    hidden_refresh: float
    telemetry: Telemetry

    async def allows(
        self, tenant_id: TenantId, workspace_id: WorkspaceId | None, actor: Actor, access: Access
    ) -> bool:
        """Whether ``authorize`` lets an actor take an action; true without a hook."""
        return self.authorize is None or await self.authorize(
            tenant_id, workspace_id, actor, access
        )

    async def check(
        self, tenant_id: TenantId, workspace_id: WorkspaceId | None, actor: Actor, access: Access
    ) -> None:
        """Ask ``authorize`` whether an actor may take an action, as every check does.

        Raises:
            Forbidden: If ``authorize`` refuses it.
        """
        if not await self.allows(tenant_id, workspace_id, actor, access):
            where = "tenant" if workspace_id is None else "workspace"
            raise Forbidden(f"{access.action} is refused in this {where}")


class Workspace:
    """A handle on one tenant's workspace, bound to the actor it acts as.

    Create handles with :meth:`Workspaces.open`, and derive handles for other actors (such as
    the agent) with :meth:`acting_in`, for work in a thread, or :meth:`as_actor`. Each method asks
    the ``authorize`` hook first, as the handle's actor, with the action it takes; a refusal raises
    :class:`~artifactr.core.Forbidden`.
    """

    def __init__(
        self, context: _Context, scope: Scope, actor: Actor, reader: Reader = NOBODY
    ) -> None:
        self._context = context
        self._storage = context.storage
        self._scope = scope
        self._actor = actor
        self._reader = reader
        self._kinds = context.kinds
        self._telemetry = context.telemetry
        self._tenancy = {TENANT_ID: scope.tenant_id, WORKSPACE_ID: scope.workspace_id}
        self._hides: tuple[float, Hides] | None = None

    @property
    def tenant_id(self) -> TenantId:
        """The id of the tenant the workspace belongs to."""
        return self._scope.tenant_id

    @property
    def workspace_id(self) -> WorkspaceId:
        """The workspace's id."""
        return self._scope.workspace_id

    @property
    def actor(self) -> Actor:
        """Who this handle acts as."""
        return self._actor

    @property
    def reader(self) -> Reader:
        """Whose private chats and files this handle reads, apart from whom it acts as (ADR-0122).

        Nothing can be made private yet, so it changes nothing that a handle reads.
        """
        return self._reader

    def as_actor(self, actor: Actor) -> "Workspace":
        """Return a handle on the same workspace that acts as ``actor``, checked as it.

        It reads nothing private, unless ``actor`` is the person whose private chats and files this
        handle reads, and it stays within the threads this one is narrowed to. For an agent, or
        anyone else at work in a thread, use :meth:`acting_in`.
        """
        return self._with(actor, self._reader.by(actor))

    def acting_in(self, actor: Actor, thread_id: ThreadId) -> "Workspace":
        """Return a handle that acts as ``actor`` for work in a thread, checked as it.

        In a private chat of the person this handle reads for, it reads that person's private chats
        and files, whoever acts: the chat's agent, the Runner, or someone answering an approval. In
        any other thread it reads nothing private, so what a shared chat's agent says is never from
        what only one of its people may see.
        """
        _check_text(thread_id)
        return self._with(actor, self._reader.inside(thread_id))

    def lend(self, actor: SystemActor) -> "Workspace":
        """Return a handle that acts as ``actor`` and reads all that this one does.

        For the application's own look-ups before it knows the thread, such as a run by its id.
        Never for an agent: it would carry a person's private chats into any other.
        """
        return self._with(actor, self._reader)

    def _with(self, actor: Actor, reader: Reader) -> "Workspace":
        _check_text(actor)
        made = Workspace(self._context, self._scope, actor, reader)
        if actor == self._actor:
            made._hides = self._hides  # what is hidden is asked of who acts, not of who reads
        return made

    async def check(self, access: Access) -> None:
        """Ask ``authorize`` whether this handle's actor may take an action here.

        Every method asks it first. A surface asks it itself only for what it does beside the
        workspace, as the runner does to stop a run.

        Raises:
            NotFound: If the access names a thread or artifact hidden from the actor, as if it
                were missing, so ids can't be probed.
            Forbidden: If ``authorize`` refuses it.
        """
        if access.thread_id is not None or access.artifact_id is not None:
            _not_hidden(access, await self.hidden())
        await self._authorize(access)

    async def _read(self, access: Access) -> Hides:
        """Check a read as :meth:`check` does, and return what it leaves out."""
        hidden = await self.hidden()
        _not_hidden(access, hidden)
        await self._authorize(access)
        return hidden

    async def _read_of(self, access: Access) -> Hides | None:
        """Check a read of what a thread holds, or None if the thread is hidden.

        A read of a hidden thread's runs or history answers as for a thread that doesn't exist,
        which has none: it is asked of the workspace, and finds nothing.
        """
        hidden = await self.hidden()
        if access.thread_id in hidden.threads:
            await self._authorize(access.model_copy(update={"thread_id": None}))
            return None
        await self._authorize(access)
        return hidden

    async def _authorize(self, access: Access) -> None:
        scope = self._scope
        await self._context.check(scope.tenant_id, scope.workspace_id, self._actor, access)

    async def hidden(self) -> Hides:
        """What this handle's actor may not see here: nothing without a ``hidden`` hook.

        The handle asks the hook once every ``hidden_refresh`` at most, so a request asks it
        once; a handle derived from it for another actor, as by :meth:`as_actor`, asks afresh.
        """
        hook = self._context.hidden
        if hook is None:
            return _NOTHING
        now = time.monotonic()
        if self._hides is None or now - self._hides[0] >= self._context.hidden_refresh:
            hides = await hook(self._scope.tenant_id, self._scope.workspace_id, self._actor)
            self._hides = (now, hides)
        return self._hides[1]

    # ─── writes ───────────────────────────────────────────────────────────────

    @overload
    async def commit(
        self, command: CreateArtifact | EditArtifact | ArchiveArtifact
    ) -> Applied | Proposed: ...

    @overload
    async def commit(self, command: ProposeChange) -> Proposed: ...

    @overload
    async def commit(self, command: RespondToProposal) -> Resolved: ...

    @overload
    async def commit(
        self,
        command: CreateThread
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
        *,
        cursor: tuple[str, int] | None = None,
        claim: tuple[ThreadId, str] | None = None,
        cut: Cut | None = None,
        refusal: Rejection | None = None,
    ) -> Recorded: ...

    async def commit(
        self,
        command: Command,
        *,
        cursor: tuple[str, int] | None = None,
        claim: tuple[ThreadId, str] | None = None,
        cut: Cut | None = None,
        refusal: Rejection | None = None,
    ) -> Outcome:
        """Submit a command.

        Args:
            command: The command.
            cursor: A named cursor, ``(name, seq)``, to save in the same transaction, as with
                :meth:`save_cursor`: it moves only if the command is applied.
            claim: A thread's claim, ``(thread_id, holder)``, that fences the command: it is
                applied only while ``holder`` has the thread (:meth:`claim_thread`).
            cut: For a ``CompactThread``, where to cut the thread's history, which only whoever
                reads it can say: the Runner does (ADR-0110). Without one it is refused. One
                that says it is ``automatic`` is part of the turn it makes room for, so
                ``authorize`` is asked for ``artifactr:record``, as for the turn's other steps,
                and not for ``artifactr:compact_thread`` (ADR-0114). No surface takes a cut.
            refusal: Why the command is refused, for a reason core can't see, such as a thread
                too full for the message (ADR-0115). It is raised only where nothing else refuses
                the command, so whoever may not send it, or sends it again, is told that first.

        Returns:
            What the command did, with the ``seq`` of the last event it appended.

        Raises:
            Rejection: If the command cannot be applied; ThreadBusy, a rejection too, if
                ``claim`` is given and its holder no longer has the thread.
        """
        attributes = command_attributes(
            command,
            tenant_id=self._scope.tenant_id,
            workspace_id=self._scope.workspace_id,
            actor=self._actor,
        )
        started = time.perf_counter()
        with self._telemetry.tracer.start_as_current_span(
            f"artifactr.commit {command.type}",
            attributes=attributes,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                _check_text(command, cursor, claim)
                answered = await self._answered(command)
                command, asked = await self._unhidden(command, answered, cut)
                await self._gate(command, answered)
                for access in asked:
                    await self._authorize(access)
                self._check_kind(command)
                await self._check_lines(command)
                if (check := self._context.checks.get(command.type)) is not None:
                    await check(self, command)
                if isinstance(command, UndoCompaction) and cut is not None:
                    back = await self._saved_version(command)
                    cut = cut.model_copy(update={"puts_back": back})
                direct = await self._direct(command)
                ceiling = await self._ceiling(command)

                def decide(state: State) -> CommitResult:
                    result = commit(
                        command, state, actor=self._actor, direct=direct, cut=cut, ceiling=ceiling
                    )
                    if refusal is not None:
                        raise refusal
                    return result

                outcome = await self._transact(command, decide, cursor=cursor, claim=claim)
            except Rejection as rejection:
                span.set_attributes({OUTCOME: "rejected", REJECTION: rejection.code})
                self._count(command, started, outcome="rejected", rejection=rejection.code)
                raise
            except Exception as error:
                span.record_exception(error)
                span.set_status(StatusCode.ERROR, str(error))
                span.set_attributes({OUTCOME: "error", ERROR_TYPE: type(error).__qualname__})
                self._count(command, started, outcome="error")
                raise
            span.set_attributes(outcome_attributes(outcome))
            self._count(command, started, outcome=outcome.type)
            return outcome

    async def _direct(self, command: Command) -> frozenset[str] | None:
        """The kinds whose agents' writes apply directly here, for an agent's write."""
        hook = self._context.direct_writes
        if hook is None or not is_agent(self._actor):
            return None
        if not isinstance(command, CreateArtifact | EditArtifact | ArchiveArtifact):
            return None
        return await hook(self._scope.tenant_id, self._scope.workspace_id)

    async def _ceiling(self, command: Command) -> Ceiling | None:
        """The most a thread's own limit may be set to here, for a command that sets one.

        A workspace that narrows between this and the commit is not lost: the value is clamped
        as it is read, too.
        """
        if not isinstance(command, SetThreadSetting):
            return None
        scope = self._scope
        return await self._context.limits.ceiling(scope.tenant_id, scope.workspace_id, command)

    async def may_set(self, command: SetThreadSetting) -> bool:
        """Whether this handle's actor may set a thread's own limit to a value; it sets nothing.

        It asks ``authorize`` and what bounds the value (ADR-0113), but not the ``gate``, which may
        ask people.
        """
        _check_text(command)
        try:
            await self.check(_access(command, None))
            ceiling = await self._ceiling(command)
        except Rejection:
            return False
        return ceiling is None or command.value is None or ceiling.allows(command.value)

    def _count(
        self, command: Command, started: float, *, outcome: str, rejection: str | None = None
    ) -> None:
        attributes = {
            **self._tenancy,
            COMMAND_TYPE: command.type,
            OUTCOME: outcome,
            REJECTION: rejection,
            ACTOR_KIND: self._actor.kind,
        }
        self._telemetry.add(COMMANDS, 1, attributes)
        self._telemetry.record(COMMIT_DURATION, time.perf_counter() - started, attributes)

    async def record(
        self,
        fact: Fact,
        *,
        history: bytes | None = None,
        cursor: tuple[str, int] | None = None,
        claim: tuple[ThreadId, str] | None = None,
        whole: str | None = None,
    ) -> Recorded:
        """Record a fact about an agent run, or an application event.

        Args:
            fact: The fact to record.
            history: Serialized model messages to append to the fact's thread history in the
                same transaction, typically with ``RunPaused`` or ``RunEnded``.
            cursor: A named cursor, ``(name, seq)``, to save in the same transaction, as with
                :meth:`save_cursor`: it moves only if the fact is recorded.
            claim: A thread's claim, ``(thread_id, holder)``, that fences the fact: it is
                recorded only while ``holder`` has the thread (:meth:`claim_thread`).
            whole: What a tool returned, all of it, for a ``ToolReturned``: the event keeps a cut
                of it, and what is looked for later is what the tool said (ADR-0121).

        Raises:
            ThreadBusy: If ``claim`` is given and its holder no longer has the thread.
        """
        _check_text(fact, cursor, claim)
        await self.check(Access(action="artifactr:record", thread_id=fact.thread_id))
        outcome = await self._transact(
            fact,
            lambda state: record(fact, state, actor=self._actor, whole=whole),
            history=(fact.thread_id, history) if history is not None and fact.thread_id else None,
            cursor=cursor,
            claim=claim,
        )
        return cast("Recorded", outcome)

    async def create(
        self,
        artifact: Artifact,
        *,
        artifact_id: ArtifactId | None = None,
        thread_id: ThreadId | None = None,
    ) -> Applied | Proposed:
        """Create an artifact from an instance of its type."""
        return await self.commit(
            create_artifact(artifact, artifact_id=artifact_id, thread_id=thread_id)
        )

    async def create_thread(self, title: str = "", *, stand_in: bool = False) -> Thread:
        """Create a thread and return it.

        ``stand_in`` says that ``title`` only stands in until the chat is named (ADR-0123).
        """
        command = CreateThread(title=title, stand_in=stand_in)
        await self.commit(command)
        thread = await self._storage.thread(self._scope, command.thread_id, reader=self._reader)
        assert thread is not None, "a thread is there once it is created"
        return thread

    async def post_message(
        self,
        thread_id: ThreadId,
        content: str,
        *,
        message_id: MessageId | None = None,
        kind: MessageKind = "message",
    ) -> Recorded:
        """Post a message, or a notice, in a thread as this handle's actor.

        Args:
            thread_id: The thread to post in.
            content: What the message says.
            message_id: The message's id; a new one when omitted. An id already used in the
                workspace is refused with :class:`~artifactr.core.InvalidState`.
            kind: ``notice`` for a notice, which is for people and starts no run (ADR-0051).
        """
        message = PostMessage(
            thread_id=thread_id,
            content=content,
            message_id=message_id or new_message_id(),
            kind=kind,
        )
        return await self.commit(message)

    async def _transact(
        self,
        item: Command | Fact,
        decide: Callable[[State], CommitResult],
        *,
        history: tuple[ThreadId, bytes] | None = None,
        cursor: tuple[str, int] | None = None,
        claim: tuple[ThreadId, str] | None = None,
    ) -> Outcome:
        async with self._storage.transaction(self._scope, reader=self._reader) as transaction:
            if claim is not None and not await transaction.holds_lease(
                _thread_key(claim[0]), claim[1]
            ):
                raise ThreadBusy(f"thread {claim[0]} is held by another claim now")
            state = State()
            while missing := needs(item, actor=self._actor, state=state):
                state = _merge(state, await transaction.load(missing))
            result = _traced(decide(state))
            envelopes = await transaction.save(
                result, actor=self._actor, traceparent=current_traceparent()
            )
            if history is not None:
                await transaction.append_history(*history)
            if cursor is not None:
                await transaction.save_cursor(*cursor)
        record_events(self._telemetry, result.events, actor=self._actor, scope=self._tenancy)
        if not envelopes:
            return result.outcome
        return result.outcome.model_copy(update={"seq": envelopes[-1].seq})

    async def _answered(self, command: Command) -> Proposal | None:
        """The proposal a command answers, read without asking ``authorize``, or None."""
        if isinstance(command, RespondToProposal):
            return await self._storage.proposal(
                self._scope, command.proposal_id, reader=self._reader
            )
        return None

    async def _unhidden(
        self, command: Command, answered: Proposal | None, cut: Cut | None
    ) -> tuple[Command, list[Access]]:
        """Refuse a command about what its actor can't see, and return what to ask ``authorize``.

        A command names a thread or artifact, as missing if it is hidden. It may act on more:
        answering a proposal acts on its artifact, and answering a paused run, or giving
        feedback on a turn, on its run's thread, so each is asked about that item too, missing
        as the proposal or run itself if the item is hidden. A focus may name no hidden
        artifact, and keeps those the actor can't see, which it can't have chosen to drop.
        """
        access = _access(command, cut)
        if access.thread_id is not None or access.artifact_id is not None:
            _not_hidden(access, await self.hidden())
        asked = [access]
        match command:
            case RespondToProposal(proposal_id=proposal_id) if answered is not None:
                about = Access(action=access.action, artifact_id=answered.artifact_id)
                asked.append(await self._unhidden_item(about, NotFound("proposal", proposal_id)))
            case (
                AnswerDeferred(run_id=run_id)
                | GiveFeedback(target=TurnTarget(run_id=run_id))
                | GiveFeedback(target=MessageTarget(run_id=str() as run_id))
            ):
                run = await self._storage.run(self._scope, run_id, reader=self._reader)
                if run is not None:
                    about = Access(action=access.action, thread_id=run.thread_id)
                    asked.append(await self._unhidden_item(about, NotFound("run", run_id)))
            case SetFocus(thread_id=thread_id, artifact_ids=artifact_ids):
                hidden = await self.hidden()
                for artifact_id in artifact_ids:
                    _not_hidden(Access(action=access.action, artifact_id=artifact_id), hidden)
                thread = await self._storage.thread(self._scope, thread_id, reader=self._reader)
                kept = (
                    ()
                    if thread is None
                    else tuple(a for a in thread.focus if a in hidden.artifacts)
                )
                if kept:
                    command = command.model_copy(update={"artifact_ids": (*artifact_ids, *kept)})
            case _:
                pass
        return command, asked

    async def _unhidden_item(self, access: Access, missing: NotFound) -> Access:
        """Return an item a command acts on, to ask ``authorize`` about: ``missing`` if hidden."""
        try:
            _not_hidden(access, await self.hidden())
        except NotFound:
            raise missing from None
        return access

    async def _gate(self, command: Command, answered: Proposal | None) -> None:
        """Ask the gate about a command, with what it changes, if there is a gate."""
        gate = self._context.gate
        if gate is not None:
            await gate(self, command, await self._changes(command, answered))

    async def _changes(self, command: Command, answered: Proposal | None) -> Changes:
        """The data a command makes or changes, read only for a command that changes some.

        Accepting a proposal carries its change out, with the reviewer's own ``changes`` on
        top, so accepting a proposed archive changes the artifact as an edit does.
        """
        match command:
            case CreateArtifact():
                return command
            case EditArtifact(artifact_id=artifact_id):
                return await self._storage.artifact(self._scope, artifact_id, reader=self._reader)
            case ProposeChange(change=change):
                return await self._changes(change, None)
            case RespondToProposal(decision="accept") if answered is not None:
                if isinstance(answered.change, CreateArtifact):
                    return answered.change
                return await self._storage.artifact(
                    self._scope, answered.artifact_id, reader=self._reader
                )
            case _:
                return None

    def _check_kind(self, command: Command) -> None:
        if self._kinds is None:
            return
        created = command.change if isinstance(command, ProposeChange) else command
        if isinstance(created, CreateArtifact) and created.kind not in self._kinds:
            raise NotFound("artifact type", created.kind)

    async def _check_lines(self, command: Command) -> None:
        """Refuse to take out of a summary what its actor can't read (ADR-0117).

        A line that is hidden from them is missing to them. One of which they read the quote alone,
        since its model had read something hidden from them, isn't theirs to take out: someone else
        would lose what they don't know of. Of another version than the one in effect, core says
        only that: or what is hidden would be told apart from what isn't there.
        """
        if not isinstance(command, EditSummary):
            return
        thread = await self._storage.thread(self._scope, command.thread_id, reader=self._reader)
        if thread is None or thread.compaction is None:
            return
        if thread.compaction.compaction_id != command.of:
            return
        hidden = await self.hidden()
        for line in thread.compaction.lines:
            if line.id not in command.takes_out:
                continue
            if not hidden.artifacts.isdisjoint(line.artifacts):
                raise NotFound("summary line", line.id)
            if not hidden.artifacts.isdisjoint(line.read) or (line.looked_up and hidden.artifacts):
                raise SummaryUnchanged("withheld")

    async def _saved_version(self, command: UndoCompaction) -> Compaction | None:
        """The version an undo names as it was saved, whatever of it is hidden from its actor.

        A version made of what they may read would lose the rest for everybody (ADR-0117).
        """
        if command.to is None:
            return None
        saved = functools.partial(self._storage.read, self._scope, reader=self._reader)
        return await _version(saved, command.thread_id, command.to)

    # ─── reads ────────────────────────────────────────────────────────────────

    async def get[A: Artifact](
        self, artifact_type: type[A], artifact_id: ArtifactId
    ) -> Versioned[A]:
        """Return an artifact's current version, checked to be of ``artifact_type``.

        Raises:
            NotFound: If there is no such artifact of that type.
        """
        _check_text(artifact_id)
        missing = NotFound(getattr(artifact_type, "kind", "artifact"), artifact_id)
        access = Access(action="artifactr:read_artifacts", artifact_id=artifact_id)
        try:
            hidden = await self._read(access)
        except NotFound:
            raise missing from None  # hidden, and named as a missing one of its type is
        artifact = await self._storage.artifact(self._scope, artifact_id, reader=self._reader)
        if artifact is None or not isinstance(artifact.data, artifact_type):
            raise missing
        return seen_artifact(cast("Versioned[A]", artifact), hidden)

    async def watch(self, artifact_id: ArtifactId) -> Literal["view", "edit"]:
        """Check that this handle's actor may watch an artifact live, and say what they may do.

        A watch is a read: a hidden artifact is missing, as everywhere. While an integration
        that governs it is off, the gate refuses it as it would an edit that changes nothing,
        so presence ends with the integration (lattice RFC-0006, ADR-0093).

        Raises:
            NotFound: If there is no such artifact, or it is hidden from the actor.
            Forbidden: If the actor may not read artifacts.
            NotEnabled: If an integration it needs is off.
        """
        artifact = await self.artifact(artifact_id)
        gate = self._context.gate
        if gate is not None:
            unchanged = EditArtifact(
                artifact_id=artifact_id, base_version=artifact.version, patch=JsonPatch(ops=())
            )
            await gate(self, unchanged, artifact)
        try:
            await self.check(Access(action="artifactr:edit_artifact", artifact_id=artifact_id))
        except Forbidden:
            return "view"
        return "edit"

    async def artifact(self, artifact_id: ArtifactId) -> Versioned[Artifact]:
        """Return an artifact's current version, whatever its type.

        Raises:
            NotFound: If there is no such artifact.
        """
        return await self.get(Artifact, artifact_id)

    async def artifacts[A: Artifact](
        self,
        artifact_type: type[A] = Artifact,
        *,
        kind: str | None = None,
        include_archived: bool = False,
    ) -> list[Versioned[A]]:
        """Return current artifacts that are instances of ``artifact_type``, oldest first.

        Args:
            artifact_type: Only artifacts of this type, or a subclass of it.
            kind: Only artifacts registered under this kind.
            include_archived: Archived artifacts too.
        """
        _check_text(kind)
        hidden = await self._read(Access(action="artifactr:read_artifacts"))
        artifacts = await self._storage.artifacts(
            self._scope, kind=kind, include_archived=include_archived, reader=self._reader
        )
        return [
            seen_artifact(cast("Versioned[A]", artifact), hidden)
            for artifact in artifacts
            if isinstance(artifact.data, artifact_type) and artifact.id not in hidden.artifacts
        ]

    async def revisions(self, artifact_id: ArtifactId) -> list[Revision]:
        """Return an artifact's revisions, oldest first.

        Raises:
            NotFound: If there is no such artifact: every artifact has a revision.
        """
        _check_text(artifact_id)
        access = Access(action="artifactr:read_artifacts", artifact_id=artifact_id)
        hidden = await self._read(access)
        revisions = await self._storage.revisions(self._scope, artifact_id, reader=self._reader)
        if not revisions:
            raise NotFound("artifact", artifact_id)
        return [seen_revision(revision, hidden) for revision in revisions]

    async def thread(self, thread_id: ThreadId) -> Thread:
        """Return a thread.

        Raises:
            NotFound: If there is no such thread.
        """
        _check_text(thread_id)
        hidden = await self._read(Access(action="artifactr:read_threads", thread_id=thread_id))
        thread = await self._storage.thread(self._scope, thread_id, reader=self._reader)
        if thread is None:
            raise NotFound("thread", thread_id)
        return seen_thread(thread, hidden)

    async def threads(self) -> list[Thread]:
        """Return every thread, oldest first."""
        hidden = await self._read(Access(action="artifactr:read_threads"))
        return [
            seen_thread(thread, hidden)
            for thread in await self._storage.threads(self._scope, reader=self._reader)
            if thread.id not in hidden.threads
        ]

    async def proposal(self, proposal_id: ProposalId) -> Proposal:
        """Return a proposal.

        Raises:
            NotFound: If there is no such proposal.
        """
        _check_text(proposal_id)
        hidden = await self._read(Access(action="artifactr:read_proposals"))
        proposal = await self._storage.proposal(self._scope, proposal_id, reader=self._reader)
        shown = None if proposal is None else seen_proposal(proposal, hidden)
        if shown is None:
            raise NotFound("proposal", proposal_id)
        return shown

    async def proposals(
        self, *, status: Literal["pending", "accepted", "rejected"] | None = "pending"
    ) -> list[Proposal]:
        """Return proposals with a status (pending by default; None for all), oldest first."""
        hidden = await self._read(Access(action="artifactr:read_proposals"))
        proposals = await self._storage.proposals(self._scope, status=status, reader=self._reader)
        return [shown for p in proposals if (shown := seen_proposal(p, hidden)) is not None]

    async def run(self, run_id: RunId) -> Run:
        """Return a run.

        Raises:
            NotFound: If there is no such run.
        """
        _check_text(run_id)
        hidden = await self._read(Access(action="artifactr:read_runs"))
        run = await self._storage.run(self._scope, run_id, reader=self._reader)
        if run is None or run.thread_id in hidden.threads:
            raise NotFound("run", run_id)
        return seen_run(run, hidden)

    async def runs(
        self, *, thread_id: ThreadId | None = None, status: RunStatus | None = None
    ) -> list[Run]:
        """Return runs, optionally of one thread and with one status, oldest first.

        A hidden thread has none, as one that doesn't exist has none.
        """
        _check_text(thread_id)
        hidden = await self._read_of(Access(action="artifactr:read_runs", thread_id=thread_id))
        if hidden is None:
            return []
        runs = await self._storage.runs(
            self._scope, thread_id=thread_id, status=status, reader=self._reader
        )
        return [seen_run(run, hidden) for run in runs if run.thread_id not in hidden.threads]

    async def history(self, thread_id: ThreadId) -> Sequence[HistoryChunk]:
        """Return a thread's history: serialized model messages, one chunk per run segment.

        A hidden thread has none, as one that doesn't exist has none.
        """
        _check_text(thread_id)
        access = Access(action="artifactr:read_history", thread_id=thread_id)
        if await self._read_of(access) is None:
            return []
        return await self._storage.history(self._scope, thread_id, reader=self._reader)

    async def search(
        self, thread_id: ThreadId, query: str, *, limit: int = 10, before: str | None = None
    ) -> Searched:
        """Find what was said in a thread by its words, best match first (ADR-0121).

        A thing said is a message, a notice, a tool's result or a person's answer to the agent's
        questions, kept whole. Each is read through
        its envelope as the log is read: one the actor may not see is left out, and so is a tool's
        result whose whole text names an artifact hidden from them, though the log's cut of it may
        not. Nothing says how many were left out, and a page is short only at the end.

        The query is text and never syntax; its words are letters and digits in any case, and the
        last may be only the beginning of one. Where no thing said has the words, the query is
        looked for as it was typed, anywhere in the text. A hidden or missing thread has nothing
        said, as it has no history.

        Args:
            thread_id: The thread.
            query: What to look for: not empty, and at most 500 characters.
            limit: At most this many hits, from 1 to 50.
            before: ``next`` of the page before, for the page after it.

        Raises:
            ValidationFailed: If the query is empty or too long, ``limit`` is out of range, or
                ``before`` is not what a search gave.
        """
        _check_text(thread_id, query, before)
        if not query.strip() or len(query) > MAX_QUERY:
            raise ValidationFailed(f"a query is 1 to {MAX_QUERY} characters", [])
        if not 1 <= limit <= MOST_HITS:
            raise ValidationFailed(f"limit is 1 to {MOST_HITS}", [])
        typed, after = _after(before)
        access = Access(action="artifactr:read_history", thread_id=thread_id)
        if (hidden := await self._read_of(access)) is None:
            return Searched()
        search = search_of(query, as_typed=typed)
        found = await self._visible(thread_id, search, hidden, limit, after)
        if not found and before is None:
            search = search_of(query, as_typed=True)
            found = await self._visible(thread_id, search, hidden, limit, None)
        # Off the event loop, as the names are looked for: 50 long hits hold it for a while.
        hits = await asyncio.to_thread(_hits, found[:limit], search)
        more = len(found) > limit
        last = found[limit - 1] if more else None
        token = None
        if last is not None:
            token = f"{'t' if search.as_typed else 'w'}.{last[2]!r}.{last[1].envelope.seq}"
        return Searched(hits=tuple(hits), next=token)

    async def _visible(
        self,
        thread_id: ThreadId,
        search: Search,
        hidden: Hides,
        limit: int,
        after: tuple[float, int] | None,
    ) -> list[tuple[Envelope, Heard, float]]:
        """The matches the actor may read, as many as ``limit`` and one more, in order.

        Matches left out don't count: it reads on until it has them or the matches end.
        """
        found: list[tuple[Envelope, Heard, float]] = []
        while len(found) <= limit:
            # At least a page of rows a round, so what is hidden costs few reads (ADR-0121).
            size = max(limit + 1, _AT_LEAST)
            page = await self._storage.search(
                self._scope, thread_id, search, limit=size, after=after, reader=self._reader
            )
            found.extend(
                [
                    (shown, match.heard, match.score)
                    for match in page
                    if (shown := await _shown(match.heard, hidden)) is not None
                ]
            )
            if len(page) < size:
                break
            after = (page[-1].score, page[-1].heard.envelope.seq)
        return found

    async def said(self, thread_id: ThreadId, *, around: int, limit: int = 10) -> list[Line]:
        """Return what was said around one thing said, in order, as the actor may read it.

        ``limit`` things in all: those before the one at ``around``, and from it on, half and half,
        each read as :meth:`search` reads it. A hidden or missing thread has nothing said.

        Args:
            thread_id: The thread.
            around: The ``seq`` of a thing said, such as a hit's.
            limit: At most this many, from 1 to 50.

        Raises:
            ValidationFailed: If ``limit`` is out of range, or ``around`` is not a ``seq``.
        """
        _check_text(thread_id)
        _check_count("around", around)
        if not 1 <= limit <= MOST_HITS:
            raise ValidationFailed(f"limit is 1 to {MOST_HITS}", [])
        access = Access(action="artifactr:read_history", thread_id=thread_id)
        if (hidden := await self._read_of(access)) is None:
            return []
        earlier = await self._read_said(
            thread_id, hidden, limit=limit // 2, before_seq=around, last=True
        )
        later = await self._read_said(
            thread_id, hidden, limit=limit - limit // 2, after_seq=max(around - 1, 0)
        )
        return [_line(shown, heard) for shown, heard in (*earlier, *later)]

    async def _read_said(
        self,
        thread_id: ThreadId,
        hidden: Hides,
        *,
        limit: int,
        after_seq: int = 0,
        before_seq: int | None = None,
        last: bool = False,
    ) -> list[tuple[Envelope, Heard]]:
        """What was said in a window, as the actor may read it: a window is full where it can be."""
        found: list[tuple[Envelope, Heard]] = []
        while (missing := limit - len(found)) > 0:
            page = await self._storage.said(
                self._scope,
                thread_id,
                after_seq=after_seq,
                before_seq=before_seq,
                limit=missing,
                last=last,
                reader=self._reader,
            )
            shown = [(e, h) for h in page if (e := await _shown(h, hidden)) is not None]
            found = shown + found if last else found + shown
            if len(page) < missing:
                break
            if last:
                before_seq = page[0].envelope.seq
            else:
                after_seq = page[-1].envelope.seq
        return found

    async def thread_usage(self, thread_id: ThreadId) -> ThreadUsage:
        """Return what a thread's log says of its size: its last counted request, and the rest.

        It reads the thread's log from its end, a page at a time, as far back as the start of the
        last run that counted a request, so a long chat costs that run and what has been said
        since (ADR-0108). The
        reader's own view of the log decides what is counted: a message hidden from them isn't.

        Raises:
            NotFound: If there is no such thread.
        """
        await self.thread(thread_id)
        return await self._usage(thread_id)

    async def turn_requests(self, person: str | None) -> int:
        """Return the most requests to the model one turn for ``person`` may make (ADR-0119).

        The setting ``turn-requests``, as it is for them in this workspace; with no person, as
        it is for the workspace.

        Raises:
            Forbidden: If the handle's actor may not read runs.
            TypeError: If the settings' port answers with something that isn't a number.
        """
        _check_text(person)
        await self.check(Access(action="artifactr:read_runs"))
        scope = self._scope
        return await self._context.limits.turn_requests(scope.tenant_id, scope.workspace_id, person)

    async def names_chats(self, person: str | None) -> bool:
        """Return whether a new chat is named by itself, for ``person`` who started it (ADR-0123).

        The setting ``chat:name``, as it is for them in this workspace; with no person, as it is
        for the workspace.

        Raises:
            Forbidden: If the handle's actor may not read runs.
            TypeError: If the settings' port answers with something that isn't on or off.
        """
        _check_text(person)
        await self.check(Access(action="artifactr:read_runs"))
        scope = self._scope
        return await self._context.limits.names_chats(scope.tenant_id, scope.workspace_id, person)

    async def thread_context(
        self,
        thread_id: ThreadId,
        *,
        model: str | None = None,
        window_of: WindowOf | None = None,
    ) -> ThreadContext:
        """Return how full a thread is for ``model``, and the limits in effect with it (ADR-0113).

        Its limits are the same for everyone who may read the thread: they follow whoever
        started it, never the reader.

        Args:
            thread_id: The thread.
            model: The model that will answer its next message, by the name a message gives it;
                ``None`` for the agent's own.
            window_of: What a model can read, for an application whose ``Workspaces`` wasn't
                given a :class:`~artifactr.workspace.Limits` that says.

        Raises:
            NotFound: If there is no such thread.
        """
        _check_text(thread_id, model)
        thread = await self.thread(thread_id)
        return await self._sized(thread, await self._usage(thread_id), model, window_of)

    async def kept_context(
        self, thread_id: ThreadId, *, model: str | None = None
    ) -> tuple[ThreadUsage, ThreadContext]:
        """Return a thread's size by the last run it kept, and the context it makes (ADR-0115).

        :meth:`thread_context` goes by the last request there was. If its run failed or was
        stopped, the thread kept none of its messages, and the next request may be far shorter: so
        whether a thread is too full for a message is asked of this.

        Raises:
            NotFound: If there is no such thread.
        """
        _check_text(thread_id, model)
        thread = await self.thread(thread_id)
        usage = await self._usage(thread_id, kept=True)
        return usage, await self._sized(thread, usage, model, None)

    async def _sized(
        self, thread: Thread, usage: ThreadUsage, model: str | None, window_of: WindowOf | None
    ) -> ThreadContext:
        """How full a thread of this size is for ``model``, with the limits in effect."""
        limits, scope = self._context.limits, self._scope
        window = await limits.window(model, otherwise=window_of)
        in_effect = await limits.in_effect(
            scope.tenant_id, scope.workspace_id, thread, model=model, window=window
        )
        return thread_context(
            usage, model=model, window=window, limits=in_effect, own_model=limits.own_model
        )

    async def _usage(self, thread_id: ThreadId, *, kept: bool = False) -> ThreadUsage:
        """What a visible thread's log says of its size, for :meth:`thread_usage`."""
        found: list[Envelope] = []
        before: int | None = None
        while True:
            page = await self.read(threads=[thread_id], before_seq=before, last=PAGE)
            found = page + found
            usage = thread_usage(found, kept=kept)
            # Only the run's start names its model, and a long run's is pages before its end.
            starts = {e.event.run_id for e in found if isinstance(e.event, RunStarted)}
            # The log's pages hold every artifact's events too, so a chat with no run stops at
            # its own beginning, not at the workspace's.
            begun = any(
                isinstance(e.event, ThreadCreated) for e in page if e.thread_id == thread_id
            )
            if usage.run_id in starts or begun or len(page) < PAGE:
                return usage
            before = page[0].seq

    async def version(self, thread_id: ThreadId, compaction_id: CompactionId) -> Compaction | None:
        """Return what a compaction of a thread, or a change of one, made its agent read.

        It is as this handle's actor may read it, or ``None`` if the thread has no such version.

        Raises:
            NotFound: If there is no such thread.
        """
        _check_text(thread_id, compaction_id)
        await self.thread(thread_id)
        return await _version(self.read, thread_id, compaction_id)

    # ─── the log ──────────────────────────────────────────────────────────────

    async def head_seq(self) -> int:
        """Return the log's latest ``seq``, or 0 if it is empty."""
        await self.check(Access(action="artifactr:read_events"))
        return await self._storage.head_seq(self._scope, reader=self._reader)

    async def read(
        self,
        *,
        after_seq: int = 0,
        before_seq: int | None = None,
        threads: Collection[ThreadId] | None = None,
        limit: int | None = None,
        last: int | None = None,
    ) -> list[Envelope]:
        """Return logged envelopes in the window ``after_seq < seq < before_seq``, in order.

        Args:
            after_seq: Only envelopes after this ``seq``.
            before_seq: Only envelopes before this ``seq``; ``None`` reads to the head.
            threads: Only thread-scoped events from these threads; workspace-scoped events
                (artifacts, proposals) are always included. ``None`` includes every thread.
            limit: At most this many: the first ones in the window that match.
            last: At most this many: the last ones in the window that match, still in order.
                To page backwards, read ``last=n``, then ``last=n`` before the oldest ``seq``
                returned.

        Raises:
            ValidationFailed: If both ``limit`` and ``last`` are given, or a number is negative
                or more than storage holds.
        """
        _check_text(threads)
        hidden = await self._read(Access(action="artifactr:read_events"))
        _check_page(after_seq=after_seq, before_seq=before_seq, limit=limit, last=last)
        window = functools.partial(
            self._storage.read, self._scope, reader=self._reader, threads=threads
        )
        if hides_nothing(hidden):
            return await window(after_seq=after_seq, before_seq=before_seq, limit=limit, last=last)
        if limit is None and last is None:
            return _seen(await window(after_seq=after_seq, before_seq=before_seq), hidden)
        # Envelopes left out don't count: read on until the page is full or the window ends,
        # so a page is short only at the end, whatever was hidden.
        found: list[Envelope] = []
        if limit is not None:
            while (missing := limit - len(found)) > 0:
                page = await window(after_seq=after_seq, before_seq=before_seq, limit=missing)
                found += _seen(page, hidden)
                if len(page) < missing:
                    break
                after_seq = page[-1].seq
            return found
        assert last is not None, "limit or last is given"
        while (missing := last - len(found)) > 0:
            page = await window(after_seq=after_seq, before_seq=before_seq, last=missing)
            found = _seen(page, hidden) + found
            if len(page) < missing:
                break
            before_seq = page[0].seq
        return found

    async def subscribe(
        self, *, after_seq: int = 0, threads: Collection[ThreadId] | None = None
    ) -> AsyncIterator[Envelope]:
        """Yield envelopes after ``after_seq``: the stored ones, then new ones as they commit.

        Replay and live delivery are the same stream, so nothing falls between them. Reading
        the log is untraced, so a subscription that polls storage makes no trace per poll
        (ADR-0046); what the subscriber does with each envelope is traced as usual.

        It leaves out what ``hidden`` hides from the actor, asking it again every
        ``hidden_refresh``, so an item restricted while it is open is left out from then on.
        """
        _check_text(threads)
        hidden = await self._read(Access(action="artifactr:read_events"))
        stream = self._storage.subscribe(self._scope, after_seq=after_seq, reader=self._reader)
        async with contextlib.aclosing(stream) as envelopes:
            while True:
                with untraced():
                    envelope = await anext(envelopes, None)
                    hidden = await self.hidden()  # asked again every hidden_refresh
                if envelope is None:
                    return
                shown = seen(envelope, hidden)
                if shown is not None and delivered_to(shown, threads):
                    yield shown

    async def change_notes(
        self,
        *,
        after_seq: int,
        before_seq: int | None = None,
        focus: Collection[ArtifactId] | None = None,
        viewer: Actor | None = None,
        notices: bool = False,
    ) -> list[Note]:
        """Return notes about what others did in the window ``after_seq < seq < before_seq``.

        Args:
            after_seq: Only consider envelopes with a greater ``seq``.
            before_seq: Only consider envelopes with a lesser ``seq``; ``None`` reads to the head.
            focus: The artifacts the viewer follows; ``None`` means all.
            viewer: Who the notes are for; defaults to this handle's actor.
            notices: Include the notices others posted in the viewer's thread, when the viewer
                is a thread's agent.
        """
        _check_text(focus, viewer)
        hidden = await self._read(Access(action="artifactr:read_events"))
        envelopes = await self._storage.read(
            self._scope, after_seq=after_seq, before_seq=before_seq, reader=self._reader
        )
        return change_notes(
            _seen(envelopes, hidden), viewer=viewer or self._actor, focus=focus, notices=notices
        )

    async def cursor(self, name: str) -> int:
        """Return how far a named consumer of the log has got: the ``seq`` it saved, or 0.

        A consumer, such as a feedback mirror, saves its cursor with :meth:`save_cursor` and
        carries on after it when it starts again.
        """
        _check_text(name)
        await self.check(Access(action="artifactr:read_cursors"))
        return await self._storage.cursor(self._scope, name, reader=self._reader)

    async def save_cursor(self, name: str, seq: int) -> None:
        """Save how far a named consumer of the log has got: it is done with ``seq``.

        A cursor only moves forward: saving a ``seq`` below the saved one leaves it, so a
        consumer that runs in several processes, each at its own pace, cannot move it back.
        """
        _check_text(name)
        await self.check(Access(action="artifactr:save_cursor"))
        await self._storage.save_cursor(self._scope, name, seq, reader=self._reader)

    # ─── leases ───────────────────────────────────────────────────────────────

    async def lease_artifact(
        self, artifact_id: ArtifactId, *, holder: str, ttl: timedelta
    ) -> ArtifactLease:
        """Take or renew an artifact's lease, which one holder has at a time (ADR-0071).

        The same holder taking it again renews it, for ``ttl`` from now. Another holder may take
        it once it has expired. Nothing renews it in the background. The lease is advisory: core
        doesn't know it, so no command is refused for it, and a holder's writes are guarded by
        their base version and a JSON Patch ``test``, as anyone's are. It asks
        ``artifactr:edit_artifact`` about the artifact.

        A call cut short may still have taken or renewed the lease, as with
        :meth:`claim_thread`; a holder that took it for the first time releases it.

        Raises:
            NotFound: If there is no such artifact, or it is hidden from the actor.
            ArtifactBusy: If another holder has it.
            ValidationFailed: If ``ttl`` is not positive.
        """
        _check_text(artifact_id, holder)
        if ttl <= timedelta(0):
            raise ValidationFailed("a lease's ttl must be positive", [])
        key = await self._leasable("artifactr:edit_artifact", artifact_id)
        if not await self._storage.acquire_lease(
            self._scope, key, holder, ttl, reader=self._reader
        ):
            raise ArtifactBusy(artifact_id, await self._artifact_lease(artifact_id, key))
        lease = await self._artifact_lease(artifact_id, key)
        if lease is None or lease.holder != holder:
            raise ArtifactBusy(artifact_id, lease)  # it lapsed at once, and may have been taken
        return lease

    async def artifact_lease(self, artifact_id: ArtifactId) -> ArtifactLease | None:
        """Return an artifact's lease, or None if no one holds it now.

        It is a read, which asks ``artifactr:read_artifacts``: viewers see who has the artifact.

        Raises:
            NotFound: If there is no such artifact, or it is hidden from the actor.
        """
        _check_text(artifact_id)
        key = await self._leasable("artifactr:read_artifacts", artifact_id)
        return await self._artifact_lease(artifact_id, key)

    async def release_artifact(self, artifact_id: ArtifactId, *, holder: str) -> None:
        """Release an artifact's lease if ``holder`` has it. It asks ``artifactr:edit_artifact``.

        Raises:
            NotFound: If there is no such artifact, or it is hidden from the actor.
        """
        _check_text(artifact_id, holder)
        key = await self._leasable("artifactr:edit_artifact", artifact_id)
        await self._storage.release_lease(self._scope, key, holder, reader=self._reader)

    async def _leasable(self, action: str, artifact_id: ArtifactId) -> str:
        """Ask about a lease on an artifact, which must exist; return the lease's key."""
        await self.check(Access(action=action, artifact_id=artifact_id))
        if await self._storage.artifact(self._scope, artifact_id, reader=self._reader) is None:
            raise NotFound("artifact", artifact_id)
        return _artifact_key(artifact_id)

    async def _artifact_lease(self, artifact_id: ArtifactId, key: str) -> ArtifactLease | None:
        found = await self._storage.lease(self._scope, key, reader=self._reader)
        return None if found is None else ArtifactLease(artifact_id, *found)

    # ─── runs ─────────────────────────────────────────────────────────────────

    @contextlib.asynccontextmanager
    async def claim_thread(
        self, thread_id: ThreadId, *, holder: str, ttl: timedelta = timedelta(seconds=30)
    ) -> AsyncGenerator[asyncio.Event]:
        """Hold a thread exclusively, renewing the claim until the block exits.

        One run is active per thread. The claim is a lease in storage, so it holds across
        processes and lapses by itself if the holder dies. A call cancelled, or failing, as it
        claims releases the lease, which storage may have granted all the same.

        Yields:
            An event set once the claim is lost, as storage says: a renewal found that another
            holder has the thread, or no one has it, or a renewal still in flight a whole
            ``ttl`` after it began, or one that raised once the claim was due to lapse, left it
            unknown. A ``ttl`` after its last renewal began, with no renewal in flight, as when
            the event loop stalled, the claim is renewed at once, and only if no one else has
            had it meanwhile (:meth:`~artifactr.workspace.Storage.renew_lease`): so a holder
            whose loop stalled keeps its claim, and its run, unless storage gave it to another.
            The claim is never renewed once lost, even if storage would allow it. Its lease is
            released only when the block exits, so exit promptly once the event is set.

        Raises:
            ThreadBusy: If another holder has the thread.
        """
        _check_text(thread_id, holder)
        await self.check(Access(action="artifactr:claim_thread", thread_id=thread_id))
        key = _thread_key(thread_id)
        lapses = asyncio.get_running_loop().time() + ttl.total_seconds()
        try:
            acquired = await self._storage.acquire_lease(
                self._scope, key, holder, ttl, reader=self._reader
            )
        except BaseException:
            # A call cut short may still have taken the lease (Storage): no task would release it.
            # A release that fails too leaves it to lapse; the caller hears the first error.
            with contextlib.suppress(Exception):
                await self._storage.release_lease(self._scope, key, holder, reader=self._reader)
            raise
        if not acquired:
            raise ThreadBusy(f"thread {thread_id} is busy with another run")
        lost = asyncio.Event()
        renewal = asyncio.create_task(self._renew(key, holder, ttl, lapses, lost))
        try:
            yield lost
        finally:
            renewal.cancel()
            try:
                await asyncio.gather(renewal, return_exceptions=True)
            finally:
                await self._storage.release_lease(self._scope, key, holder, reader=self._reader)

    async def _renew(
        self, key: str, holder: str, ttl: timedelta, lapses: float, lost: asyncio.Event
    ) -> None:
        # Renewing is bookkeeping, not part of the turn that holds the thread. A timer on the
        # loop's monotonic clock fires a ttl after the last renewal began. With a renewal in
        # flight, storage hangs: the claim is lost. With none, the loop itself was late, as in a
        # stall, and storage decides: the claim is renewed at once, if it is still this holder's.
        loop = asyncio.get_running_loop()
        due = asyncio.Event()
        renewing: float | None = None  # when the renewal in flight began

        def lapse() -> None:
            if renewing is None:
                due.set()
            else:
                _lose(key, lost)

        with untraced():
            timer = loop.call_at(lapses, lapse)
            try:
                while True:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(due.wait(), ttl.total_seconds() / 3)
                    late = due.is_set()
                    due.clear()
                    renewing = loop.time()
                    if late:  # a hang from here on is lost a ttl on
                        timer = loop.call_at(renewing + ttl.total_seconds(), lapse)
                    try:
                        if late:
                            kept = await self._storage.renew_lease(
                                self._scope, key, holder, ttl, reader=self._reader
                            )
                        else:
                            kept = await self._storage.acquire_lease(
                                self._scope, key, holder, ttl, reader=self._reader
                            )
                    except Exception:
                        if late:  # due to lapse, and storage can't say it is still this one's
                            logger.exception("renewing the claim %s late failed", key)
                            _lose(key, lost)
                            return
                        logger.exception("renewing the claim %s failed; retrying", key)
                        continue
                    finally:
                        began, renewing = renewing, None
                    if lost.is_set():
                        return  # it lapsed while the renewal was in flight
                    if not kept:
                        _lose(key, lost)  # another holder has the thread, or had it
                        return
                    if late:
                        logger.warning("the claim %s was renewed late, and storage kept it", key)
                    timer.cancel()
                    timer = loop.call_at(began + ttl.total_seconds(), lapse)
            finally:
                timer.cancel()


def _thread_key(thread_id: ThreadId) -> str:
    """The key of a thread's claim, as a lease."""
    return f"thread:{thread_id}"


def _artifact_key(artifact_id: ArtifactId) -> str:
    """The key of an artifact's lease."""
    return f"artifact:{artifact_id}"


def _lose(key: str, lost: asyncio.Event) -> None:
    """Mark a thread claim lost: it lapsed, or another holder has, or had, the thread."""
    logger.warning("the claim %s lapsed, so it is lost", key)
    lost.set()


def _access(command: Command, cut: Cut | None) -> Access:
    """What a command asks ``authorize`` for: its type, and the thread and artifact it names.

    A compaction nobody asked for is a step of the turn it makes room for, as its cut says
    (ADR-0114). Whoever may have a thread summarized may correct the summary, and undo it, so both
    ask what a compaction does (ADR-0117). Whoever may write in a thread may rename it, so a rename
    asks what a message does.
    """
    action = f"artifactr:{command.type}"
    match command:
        case CompactThread() if cut is not None and cut.automatic is not None:
            return Access(action="artifactr:record", thread_id=command.thread_id)
        case EditSummary() | UndoCompaction():
            return Access(action="artifactr:compact_thread", thread_id=command.thread_id)
        case ProposeChange(change=change):
            return Access(action=action, thread_id=change.thread_id, artifact_id=change.artifact_id)
        case CreateArtifact() | EditArtifact() | ArchiveArtifact():
            return Access(
                action=action, thread_id=command.thread_id, artifact_id=command.artifact_id
            )
        case PostMessage() | SetFocus() | SetThreadMode() | SetThreadSetting() | CompactThread():
            return Access(action=action, thread_id=command.thread_id)
        case RenameThread():
            return Access(action="artifactr:post_message", thread_id=command.thread_id)
        case GiveFeedback(target=ArtifactTarget(artifact_id=artifact_id)):
            return Access(action=action, artifact_id=artifact_id)
        case GiveFeedback(
            target=ThreadTarget(thread_id=thread_id) | MessageTarget(thread_id=thread_id)
        ):
            return Access(action=action, thread_id=thread_id)
        case _:
            return Access(action=action)


async def _version(
    read: _ReadsPage, thread_id: ThreadId, compaction_id: CompactionId
) -> Compaction | None:
    """A version of what a thread's agent reads, by its id, from the newest page of a log on."""
    before: int | None = None
    while True:
        page = await read(threads=[thread_id], before_seq=before, last=PAGE)
        for event in (envelope.event for envelope in page):
            if isinstance(event, ThreadCompacted) and event.compaction_id == compaction_id:
                return Compaction.model_validate(event.model_dump(exclude={"type", "thread_id"}))
        if len(page) < PAGE:
            return None
        before = page[0].seq


def _check_text(*values: object) -> None:
    """Refuse a NUL character in any string ``values`` hold, as models, mappings or collections.

    PostgreSQL's text can't hold one, so every storage refuses it alike, before ``authorize``
    hears it (artifactr ADR-0061, reflexr ADR-0060).

    Raises:
        ValidationFailed: If a string holds a NUL character.
    """
    if holds_nul(*values):
        raise ValidationFailed("text cannot hold a NUL character", [])


def _not_hidden(access: Access, hidden: Hides) -> None:
    """Refuse an access to a hidden thread or artifact as if it were missing.

    Raises:
        NotFound: If the access names a thread or artifact in ``hidden``.
    """
    if access.thread_id is not None and access.thread_id in hidden.threads:
        raise NotFound("thread", access.thread_id)
    if access.artifact_id is not None and access.artifact_id in hidden.artifacts:
        raise NotFound("artifact", access.artifact_id)


def _seen(envelopes: Iterable[Envelope], hidden: Hides) -> list[Envelope]:
    """Envelopes as an actor who may not see ``hidden`` reads them."""
    return [shown for envelope in envelopes if (shown := seen(envelope, hidden)) is not None]


_AT_LEAST: Final = 51
"""The fewest rows of what was said a search reads in a round."""

_MOST_SEQ: Final = 2**63 - 1
"""The largest ``seq`` a database holds (a bigint)."""


def _after(before: str | None) -> tuple[bool, tuple[float, int] | None]:
    """Where a page of a search starts: whether by the text as typed, and after which match.

    A page's ``next`` is ``w`` or ``t``, the score and the ``seq`` of its last hit, with dots.
    """
    if before is None:
        return False, None
    mode, _, rest = before.partition(".")
    score, _, seq = rest.rpartition(".")
    try:
        if mode not in {"w", "t"}:
            raise ValueError(mode)
        place = (float(score), int(seq))
        if not (math.isfinite(place[0]) and place[0] >= 0 and 0 <= place[1] <= _MOST_SEQ):
            raise ValueError(before)
        return mode == "t", place
    except ValueError:
        raise ValidationFailed("before is not what a search gave", []) from None


async def _shown(heard: Heard, hidden: Hides) -> Envelope | None:
    """A thing said as the actor reads it: its envelope as the log shows it, or None.

    A tool's result is None if its whole text names an artifact hidden from them, though the
    log's cut of it may not. A result that is as long as a row keeps may go on past what it
    kept, so it is None for anyone who has something hidden. The text is searched in a thread,
    as an agent's messages are: it may be long.
    """
    shown = seen(heard.envelope, hidden)
    if shown is None or heard.kind != "result" or not hidden.artifacts:
        return shown
    if len(heard.text) >= MAX_SAID or await asyncio.to_thread(names, heard.text, hidden.artifacts):
        return None
    return shown


def _tool(envelope: Envelope) -> str | None:
    event = envelope.event
    return event.tool_name or None if isinstance(event, ToolReturned) else None


def _hits(found: list[tuple[Envelope, Heard, float]], search: Search) -> list[Hit]:
    return [_hit(shown, heard, search) for shown, heard, _ in found]


def _hit(shown: Envelope, heard: Heard, search: Search) -> Hit:
    extract, matches, offset = extract_of(heard.text, search)
    return Hit(
        seq=shown.seq,
        kind=heard.kind,
        actor=shown.actor,
        ts=shown.ts,
        run_id=getattr(shown.event, "run_id", None),
        tool=_tool(shown),
        extract=extract,
        offset=offset,
        length=len(heard.text),
        matches=matches,
    )


def _line(shown: Envelope, heard: Heard) -> Line:
    return Line(
        seq=shown.seq,
        kind=heard.kind,
        actor=shown.actor,
        ts=shown.ts,
        run_id=getattr(shown.event, "run_id", None),
        tool=_tool(shown),
        text=heard.text,
    )


def _check_page(
    *, after_seq: int, before_seq: int | None, limit: int | None, last: int | None
) -> None:
    """Refuse a read of the log that gives both ``limit`` and ``last``, or a number out of range."""
    if limit is not None and last is not None:
        raise ValidationFailed("give limit or last, not both", [])
    given = {"after_seq": after_seq, "before_seq": before_seq, "limit": limit, "last": last}
    for name, value in given.items():
        _check_count(name, value)


def _check_count(name: str, value: int | None) -> None:
    """Refuse a ``seq`` or a count that is negative, or more than storage can hold."""
    if value is not None and value < 0:
        raise ValidationFailed(f"{name} cannot be negative", [])
    if value is not None and value > MAX_COUNT:
        raise ValidationFailed(f"{name} cannot be more than {MAX_COUNT}", [])


def _traced(result: CommitResult) -> CommitResult:
    """Stamp the current trace on the revisions a result appends (ADR-0033)."""
    trace_id = current_trace_id()
    if trace_id is None or not result.revisions:
        return result
    revisions = tuple(r.model_copy(update={"trace_id": trace_id}) for r in result.revisions)
    return dataclasses.replace(result, revisions=revisions)


def _merge(state: State, loaded: State) -> State:
    return State(
        artifacts={**state.artifacts, **loaded.artifacts},
        proposals={**state.proposals, **loaded.proposals},
        threads={**state.threads, **loaded.threads},
        runs={**state.runs, **loaded.runs},
        messages={**state.messages, **loaded.messages},
    )
