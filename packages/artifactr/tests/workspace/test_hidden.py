"""Restricted threads and artifacts (lattice RFC-0001's phase 5): every read leaves them out.

Alice sees everything; the ``hidden`` hook hides a thread and an artifact from Bob, and from an
agent acting for him. Each read path is called as Bob, over every storage.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta

import pytest
from opentelemetry.sdk.trace import TracerProvider
from pydantic import JsonValue

from artifactr.core import (
    Actor,
    AgentActor,
    AnswerDeferred,
    AppEvent,
    ArtifactCreated,
    ArtifactTarget,
    CreateThread,
    DeferredRequest,
    Envelope,
    FocusChanged,
    GiveFeedback,
    MessageTarget,
    NotFound,
    ProposeChange,
    ReadCause,
    Rejection,
    RespondToProposal,
    RunPaused,
    RunStarted,
    SetFocus,
    TenantId,
    ToolCalled,
    ToolReturned,
    TurnTarget,
    UserActor,
    Visibility,
    WorkspaceId,
    acting_for,
)
from artifactr.workspace import Storage, Workspace, Workspaces
from tests.artifact_types import Note
from tests.test_access import METHODS

ALICE = UserActor(id="alice", name="Alice")
BOB = UserActor(id="bob", name="Bob")
OPEN, CLOSED = "thr_open", "thr_closed"
SHARED, RESTRICTED, FROM_CLOSED = "a_shared", "a_restricted", "a_from_closed"
ON_RESTRICTED, FROM_CLOSED_PROPOSAL = "prp_restricted", "prp_closed"
CLOSED_RUN = "run_closed"
OPEN_RUN = "run_open"


class Hider:
    """A ``hidden`` hook that hides what it is told from Bob, and from agents acting for him."""

    def __init__(self) -> None:
        self.from_bob = Visibility(threads=frozenset({CLOSED}), artifacts=frozenset({RESTRICTED}))
        self.asked = 0

    async def __call__(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, actor: Actor
    ) -> Visibility:
        self.asked += 1
        return self.from_bob if acting_for(actor) == BOB else Visibility()


@pytest.fixture
def hider() -> Hider:
    return Hider()


@pytest.fixture
async def bob(storage: Storage, hider: Hider) -> Workspace:
    """Bob's handle on a workspace Alice has filled: each kind of item, seen and hidden."""
    workspaces = Workspaces(storage, types=[Note], hidden=hider)
    alice = await workspaces.open("acme", "w1", actor=ALICE)
    for thread in (OPEN, CLOSED):
        await alice.commit(CreateThread(thread_id=thread))
    await alice.post_message(CLOSED, "the closed thread's text")
    await alice.create(Note(text="shared"), artifact_id=SHARED)
    await alice.create(Note(text="restricted"), artifact_id=RESTRICTED)
    await alice.create(
        Note(text="from the closed thread"), artifact_id=FROM_CLOSED, thread_id=CLOSED
    )
    await alice.commit(SetFocus(thread_id=OPEN, artifact_ids=(SHARED, RESTRICTED)))
    # Alice's turn in the open thread reads both: what it read of the restricted one is hers.
    reader = alice.as_actor(AgentActor(thread_id=OPEN, run_id=OPEN_RUN, on_behalf_of=ALICE))
    await reader.record(RunStarted(run_id=OPEN_RUN, thread_id=OPEN))
    for call, artifact in (("c_shared", SHARED), ("c_restricted", RESTRICTED)):
        named = {
            "run_id": OPEN_RUN,
            "thread_id": OPEN,
            "tool_call_id": call,
            "artifact_id": artifact,
        }
        await reader.record(ToolCalled.model_validate({**named, "tool_name": "read_artifact"}))
        await reader.record(
            ToolReturned.model_validate({**named, "status": "ok", "summary": "its text"})
        )
    agent = alice.as_actor(AgentActor(thread_id=CLOSED, run_id=CLOSED_RUN))
    await agent.record(RunStarted(run_id=CLOSED_RUN, thread_id=CLOSED))
    await alice.record(AppEvent(name="noted", thread_id=CLOSED), history=b'[{"kind":"request"}]')
    shared = await alice.get(Note, SHARED)
    await agent.commit(shared.edit_text("shared", "shared, edited in the closed thread"))
    for proposal, artifact in ((ON_RESTRICTED, RESTRICTED), (FROM_CLOSED_PROPOSAL, SHARED)):
        edit = (await alice.get(Note, artifact)).edit_text(artifact.removeprefix("a_"), "x")
        change = edit.model_copy(update={"thread_id": CLOSED})
        await agent.commit(ProposeChange(proposal_id=proposal, change=change))
    await alice.commit(RespondToProposal(proposal_id=FROM_CLOSED_PROPOSAL, decision="accept"))
    target = ArtifactTarget(artifact_id=RESTRICTED, version=1)
    await alice.commit(
        GiveFeedback(feedback_type="accuracy", target=target, value={"correct": True})
    )
    return alice.as_actor(BOB)


def _about_hidden(envelope: Envelope) -> bool:
    text = envelope.model_dump_json()
    return CLOSED in text or RESTRICTED in text or CLOSED_RUN in text


# ─── one test per read path ──────────────────────────────────────────────────

Call = Callable[[Workspace, str], Awaitable[object]]

AS_MISSING: dict[str, tuple[Call, str, str]] = {
    "get": (lambda ws, a: ws.get(Note, a), RESTRICTED, "a_none"),
    "artifact": (lambda ws, a: ws.artifact(a), RESTRICTED, "a_none"),
    "revisions": (lambda ws, a: ws.revisions(a), RESTRICTED, "a_none"),
    "thread": (lambda ws, t: ws.thread(t), CLOSED, "thr_none"),
    "proposal": (lambda ws, p: ws.proposal(p), ON_RESTRICTED, "prp_none"),
    "run": (lambda ws, r: ws.run(r), CLOSED_RUN, "run_none"),
    "runs": (lambda ws, t: ws.runs(thread_id=t), CLOSED, "thr_none"),
    "history": (lambda ws, t: ws.history(t), CLOSED, "thr_none"),
    "search": (lambda ws, t: ws.search(t, "text"), CLOSED, "thr_none"),
    "said": (lambda ws, t: ws.said(t, around=1), CLOSED, "thr_none"),
    "commit": (lambda ws, t: ws.post_message(t, "hello?"), CLOSED, "thr_none"),
    "respond_to_proposal": (
        lambda ws, p: ws.commit(RespondToProposal(proposal_id=p, decision="reject")),
        ON_RESTRICTED,
        "prp_none",
    ),
    "answer_deferred": (
        lambda ws, r: ws.commit(AnswerDeferred(run_id=r, tool_call_id="q1")),
        CLOSED_RUN,
        "run_none",
    ),
    "feedback_on_a_turn": (
        lambda ws, r: ws.commit(
            GiveFeedback(feedback_type="helpfulness", target=TurnTarget(run_id=r), value=RATED)
        ),
        CLOSED_RUN,
        "run_none",
    ),
    "feedback_on_a_message": (
        lambda ws, r: ws.commit(
            GiveFeedback(
                feedback_type="helpfulness",
                target=MessageTarget(thread_id=OPEN, message_id="m1", run_id=r),
                value=RATED,
            )
        ),
        CLOSED_RUN,
        "run_none",
    ),
    "set_focus": (
        lambda ws, a: ws.commit(SetFocus(thread_id=OPEN, artifact_ids=(a,))),
        RESTRICTED,
        "a_none",
    ),
    "lease_artifact": (
        lambda ws, a: ws.lease_artifact(a, holder="h", ttl=timedelta(seconds=5)),
        RESTRICTED,
        "a_none",
    ),
    "artifact_lease": (lambda ws, a: ws.artifact_lease(a), RESTRICTED, "a_none"),
    "release_artifact": (lambda ws, a: ws.release_artifact(a, holder="h"), RESTRICTED, "a_none"),
}
"""A read, or a command, of a hidden item, and of one that doesn't exist, with the id each
names: each answers alike, naming nothing but the id it was given."""

RATED: dict[str, JsonValue] = {"rating": 4}

HIDDEN_IDS = {RESTRICTED, CLOSED, CLOSED_RUN, ON_RESTRICTED}


async def _outcome(call: Call, ws: Workspace, id: str) -> object:
    """What a call answers: its value, or its rejection, with ``id`` standing for its own id."""
    try:
        return await call(ws, id)
    except Rejection as rejection:
        refused = rejection
    if refused.payload().get("type") == "not_found":  # what Bob is answered
        named = [hidden for hidden in HIDDEN_IDS | {id} if hidden in refused.message]
        assert named in ([], [id]), f"{refused.message} names more than {id}"
    return {k: "<id>" if v == id else v for k, v in refused.payload().items() if k != "message"}


@pytest.mark.parametrize("method", sorted(AS_MISSING))
async def test_a_hidden_item_answers_as_a_missing_one(bob: Workspace, method: str) -> None:
    call, hidden, made_up = AS_MISSING[method]
    assert await _outcome(call, bob, hidden) == await _outcome(call, bob, made_up)
    assert await _outcome(call, bob.as_actor(ALICE), hidden) != await _outcome(call, bob, hidden)


REFUSED: dict[str, Callable[[Workspace], Awaitable[object]]] = {
    "record": lambda ws: ws.as_actor(
        AgentActor(thread_id=CLOSED, run_id="run_2", on_behalf_of=BOB)
    ).record(RunStarted(run_id="run_2", thread_id=CLOSED)),
    "claim_thread": lambda ws: _claim(ws, CLOSED),
}
"""The runner's own work on a hidden thread, for an agent acting for Bob: not found."""


async def _claim(ws: Workspace, thread: str) -> None:
    async with ws.claim_thread(thread, holder="h", ttl=timedelta(seconds=5)):
        pass


@pytest.mark.parametrize("method", sorted(REFUSED))
async def test_the_runners_work_on_a_hidden_thread_is_not_found(
    bob: Workspace, method: str
) -> None:
    with pytest.raises(NotFound):
        await REFUSED[method](bob)


async def test_listings_leave_hidden_items_out(bob: Workspace) -> None:
    assert [a.id for a in await bob.artifacts()] == [SHARED, FROM_CLOSED]
    assert CLOSED not in (await bob.artifact(SHARED)).model_dump_json()
    assert CLOSED not in str([a.model_dump_json() for a in await bob.artifacts()])
    assert CLOSED not in str([r.model_dump_json() for r in await bob.revisions(SHARED)])
    assert [t.id for t in await bob.threads()] == [OPEN]
    assert (await bob.thread(OPEN)).focus == (SHARED,)
    assert [t.focus for t in await bob.threads()] == [(SHARED,)]
    assert [run.id for run in await bob.runs()] == [OPEN_RUN]
    [proposal] = await bob.proposals(status=None)
    assert proposal.id == FROM_CLOSED_PROPOSAL
    assert CLOSED not in proposal.model_dump_json()
    assert await bob.proposal(FROM_CLOSED_PROPOSAL) == proposal


async def test_the_log_drops_hidden_items_and_where_an_artifact_came_from(bob: Workspace) -> None:
    log = await bob.read()
    assert not [e for e in log if _about_hidden(e)]
    [created] = [
        e
        for e in log
        if isinstance(e.event, ArtifactCreated) and e.event.artifact_id == FROM_CLOSED
    ]
    assert created.thread_id is None
    assert [e.event.artifact_ids for e in log if isinstance(e.event, FocusChanged)] == [(SHARED,)]
    calls = [e.event for e in log if isinstance(e.event, ToolCalled | ToolReturned)]
    assert {call.artifact_id for call in calls} == {SHARED}, "a call is as hidden as its artifact"
    assert [e.seq for e in log] == [e.seq async for e in _replay(bob, len(log))]
    assert not [n for n in await bob.change_notes(after_seq=0) if RESTRICTED in n.model_dump_json()]


async def test_a_calls_text_that_names_a_hidden_artifact_is_left_out_of_it(
    bob: Workspace, hider: Hider
) -> None:
    """A call recorded without the artifact it names, as a list of them all is."""
    reader = bob.as_actor(AgentActor(thread_id=OPEN, run_id="run_list", on_behalf_of=ALICE))
    await reader.record(RunStarted(run_id="run_list", thread_id=OPEN))
    listed = {"run_id": "run_list", "thread_id": OPEN, "tool_name": "list_artifacts"}
    for call, args, result in (
        ("c_all", "{}", f"- {SHARED} (note, v1)\n- {RESTRICTED} (note, v1)"),
        ("c_id", f'{{"id": "{RESTRICTED}"}}', "its text"),
        ("c_other", f'{{"id": "{SHARED}"}}', "its text"),
    ):
        named = {**listed, "tool_call_id": call}
        await reader.record(ToolCalled.model_validate({**named, "args_summary": args}))
        returned = {**named, "status": "ok", "summary": result}
        await reader.record(ToolReturned.model_validate(returned))

    async def said() -> list[tuple[str, str, bool]]:
        return [
            (e.event.tool_call_id, e.event.args_summary, e.event.args_truncated)
            if isinstance(e.event, ToolCalled)
            else (e.event.tool_call_id, e.event.summary, e.event.truncated)
            for e in await bob.read()
            if isinstance(e.event, ToolCalled | ToolReturned) and e.run_id == "run_list"
        ]

    kept = [("c_other", f'{{"id": "{SHARED}"}}', False), ("c_other", "its text", False)]
    assert await said() == [
        ("c_all", "{}", False),
        ("c_all", "", True),
        ("c_id", "", True),
        ("c_id", "its text", False),
        *kept,
    ]


async def test_what_a_paused_run_waits_on_is_as_hidden_as_what_it_names(bob: Workspace) -> None:
    edit: dict[str, JsonValue] = {"artifact_id": RESTRICTED, "new": "Salaries: 100"}
    agent = bob.as_actor(AgentActor(thread_id=OPEN, run_id="run_ask", on_behalf_of=ALICE))
    await agent.record(RunStarted(run_id="run_ask", thread_id=OPEN))
    read = (ReadCause(capability="web.fetch", at=datetime(2026, 12, 24, tzinfo=UTC)),)
    waits = (
        DeferredRequest(
            tool_call_id="c1", tool_name="edit_text", kind="approval", args=edit, read=read
        ),
        DeferredRequest(
            tool_call_id="c2", tool_name="run", kind="approval", review={"of": [RESTRICTED]}
        ),
        DeferredRequest(
            tool_call_id="c3", tool_name="edit_text", kind="approval", args={"artifact_id": SHARED}
        ),
        DeferredRequest(
            tool_call_id="c4", tool_name="ask_user", kind="question", args={"ask": RESTRICTED}
        ),
    )
    await agent.record(RunPaused(run_id="run_ask", thread_id=OPEN, requests=waits))
    bare = [
        waits[0].model_copy(update={"args": {}, "withheld": True}),
        waits[1].model_copy(update={"review": {}, "withheld": True}),
    ]
    seen = (*bare, *waits[2:])  # a question is said to everyone in the thread
    assert seen[0].read == read, "what may have steered the agent is a name and a time, and stays"
    [paused] = [e.event for e in await bob.read() if isinstance(e.event, RunPaused)]
    assert paused.requests == seen
    assert (await bob.run("run_ask")).pending == seen
    [listed] = await bob.runs(status="paused")
    assert listed.pending == seen
    assert (await bob.as_actor(ALICE).run("run_ask")).pending == waits


async def _replay(ws: Workspace, count: int) -> AsyncIterator[Envelope]:
    stream = aiter(ws.subscribe())
    for _ in range(count):
        yield await anext(stream)


async def test_a_page_of_the_log_is_full_whatever_was_hidden(bob: Workspace) -> None:
    everything = await bob.read()
    for size in (1, 2, 3):
        pages: list[list[Envelope]] = []
        after = 0
        while page := await bob.read(after_seq=after, limit=size):
            assert len(page) == size or page[-1] == everything[-1]
            pages.append(page)
            after = page[-1].seq
        assert [e for page in pages for e in page] == everything
        backwards: list[Envelope] = []
        before = None
        while page := await bob.read(before_seq=before, last=size):
            backwards = page + backwards
            before = page[0].seq
        assert backwards == everything
    assert await bob.read(limit=0) == []


async def test_alice_sees_everything(bob: Workspace) -> None:
    alice = bob.as_actor(ALICE)
    assert len(await alice.threads()) == 2
    assert await alice.read(limit=1) == (await alice.read())[:1]


async def test_an_open_stream_learns_of_a_restriction_at_its_refresh(
    storage: Storage, hider: Hider
) -> None:
    workspaces = Workspaces(storage, types=[Note], hidden=hider, hidden_refresh=timedelta(0))
    alice = await workspaces.open("acme", "w1", actor=ALICE)
    stream = aiter(alice.as_actor(BOB).subscribe())
    await alice.commit(CreateThread(thread_id=CLOSED))
    await alice.commit(CreateThread(thread_id=OPEN))
    assert (await anext(stream)).thread_id == OPEN
    hider.from_bob = Visibility()
    await alice.post_message(CLOSED, "now Bob may read this")
    assert (await anext(stream)).thread_id == CLOSED


@pytest.mark.parametrize("tool", ["search_conversation", "read_conversation", "read_summaries"])
async def test_what_a_lookup_of_the_chat_found_is_left_out_for_anyone_with_something_hidden(
    bob: Workspace, tool: str
) -> None:
    """The result names no artifact, and its text may be all of one's: the tool is what is known."""
    alice = bob.as_actor(ALICE)
    agent = alice.as_actor(AgentActor(thread_id=OPEN, run_id=OPEN_RUN, on_behalf_of=ALICE))
    named = {"run_id": OPEN_RUN, "thread_id": OPEN, "tool_call_id": f"c_{tool}", "tool_name": tool}
    await agent.record(ToolCalled.model_validate({**named, "args_summary": "salaries"}))
    await agent.record(
        ToolReturned.model_validate({**named, "status": "ok", "summary": "Salaries: 100"})
    )

    async def of(ws: Workspace) -> tuple[ToolCalled, ToolReturned]:
        events = [e.event for e in await ws.read(threads=[OPEN])]
        [called] = [e for e in events if isinstance(e, ToolCalled) and e.tool_name == tool]
        [returned] = [e for e in events if isinstance(e, ToolReturned) and e.tool_name == tool]
        return called, returned

    called, returned = await of(alice)
    assert (called.args_summary, returned.summary) == ("salaries", "Salaries: 100")
    called, returned = await of(bob)
    assert (called.args_summary, called.args_truncated) == ("", True)
    assert (returned.summary, returned.truncated) == ("", True)
    assert not (await bob.search(OPEN, "salaries")).hits, "and no row of it is kept"


COMMANDS = {
    "respond_to_proposal",
    "answer_deferred",
    "feedback_on_a_turn",
    "feedback_on_a_message",
    "set_focus",
}
"""Commands tested above, which ``commit`` carries out."""

LISTINGS = {"artifacts", "threads", "proposals", "runs", "read", "subscribe", "change_notes"}
"""The reads that leave hidden items out, tested above."""

UNFILTERED = {
    "head_seq": "a number, about no item",
    "may_set": "whether a setting may be made, not of which threads: one hidden, or that isn't"
    " there, answers as any other",
    "cursor": "a consumer's own position in the log",
    "create": "a new artifact: an id already restricted answers missing, where one in use"
    " answers a conflict, but ids are random",
    "create_thread": "a new thread, which no one has restricted",
    "post_message": "asks for its thread, as commit does",
    "save_cursor": "a consumer's own position in the log",
    "turn_requests": "a number a setting gives for a person, about no item",
    "names_chats": "whether a setting names a person's chats, about no item",
}
"""``Workspace`` methods with nothing to leave out, or that ask as one listed does, and why."""


def test_every_workspace_method_is_tested_for_what_it_hides() -> None:
    assert set(METHODS) == {*AS_MISSING, *REFUSED} - COMMANDS | LISTINGS | set(UNFILTERED)


async def test_a_focus_keeps_what_its_setter_cant_see(bob: Workspace) -> None:
    await bob.commit(SetFocus(thread_id=OPEN, artifact_ids=(FROM_CLOSED,)))
    assert (await bob.thread(OPEN)).focus == (FROM_CLOSED,)
    assert (await bob.as_actor(ALICE).thread(OPEN)).focus == (FROM_CLOSED, RESTRICTED)


async def test_nothing_kept_names_a_hidden_threads_trace(bob: Workspace) -> None:
    alice = bob.as_actor(ALICE)
    agent = alice.as_actor(AgentActor(thread_id=CLOSED, run_id=CLOSED_RUN))
    with TracerProvider().get_tracer("test").start_as_current_span("closed turn"):
        shared = await alice.get(Note, SHARED)
        await agent.commit(shared.edit_text("x", "y"))
    [*_, theirs] = await alice.revisions(SHARED)
    assert theirs.trace_id is not None
    [*_, seen] = await bob.revisions(SHARED)
    assert (seen.trace_id, seen.version) == (None, theirs.version)
    kept = [e for e in await bob.read() if e.event.type == "artifact_changed"]
    assert kept
    assert all(e.traceparent is None for e in kept if e.actor.kind == "agent")


async def test_a_handle_asks_once_per_refresh(bob: Workspace, hider: Hider) -> None:
    asked = hider.asked
    await bob.threads()
    await bob.artifacts()
    assert hider.asked == asked + 1, "a request asks once"
