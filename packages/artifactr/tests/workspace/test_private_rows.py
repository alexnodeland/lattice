"""A row private to a person is read by that person, and by a keeper, and by no one else (ADR-0124).

Nothing in artifactr makes a row private yet, so these tests make them in the storage, as a keeper,
which may write a row as private to anyone. Each test runs on memory, SQLite and PostgreSQL, with
and without row-level security, and reads as somebody else over each surface of ``Storage``.
"""

import asyncio
import inspect
from dataclasses import dataclass
from typing import Any, cast

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from artifactr.core import (
    Actor,
    AgentActor,
    AlreadyExists,
    Command,
    CreateArtifact,
    CreateThread,
    EditArtifact,
    Envelope,
    JsonPatch,
    Needs,
    NotFound,
    PostMessage,
    ProposeChange,
    RunStarted,
    UserActor,
    commit,
    needs,
    record,
)
from artifactr.core.said import search_of
from artifactr.sql import SqlStorage
from artifactr.sql import storage as sql_storage
from artifactr.sql.tables import ArtifactRow, EventRow, ProposalRow, RevisionRow
from artifactr.workspace import (
    NOTHING_PRIVATE,
    InMemoryStorage,
    Privately,
    Reader,
    Scope,
    Storage,
)
from artifactr.workspace.marks import Owners, derive, refuse
from artifactr.workspace.reader import Seen, lookup_needed, resolve
from lattice_core.sql.tenancy import TENANT_KEY
from tests.workspace.test_storage import ALICE as ACTOR

SCOPE = Scope("tenant_a", "ws_1")
KEEPER = Reader(everyone=True)
ALICES = Reader(person="alice")
BOBS = Reader(person="bob")
NOBODY = Reader()
ALICE = UserActor(id="alice")
BOB = UserActor(id="bob")
HER_THREAD, THE_THREAD = "her", "ours"
HER_FILE, THE_FILE = "hers", "ours"
HER_PROPOSAL, HER_RUN = "p_her", "run_her"
AGENT = AgentActor(thread_id=HER_THREAD, run_id=HER_RUN, on_behalf_of=ALICE)


def _edit(artifact_id: str) -> EditArtifact:
    patch = JsonPatch(ops=({"op": "replace", "path": "/text", "value": "x"},))
    return EditArtifact(artifact_id=artifact_id, base_version=1, patch=patch)


async def _do(
    storage: Storage,
    command: Command | RunStarted,
    privately: Privately = NOTHING_PRIVATE,
    *,
    reader: Reader = KEEPER,
    actor: Actor = ACTOR,
) -> list[Envelope]:
    async with storage.transaction(SCOPE, reader=reader) as tx:
        state = await tx.load(needs(command, actor=actor))
        if isinstance(command, RunStarted):
            result = record(command, state, actor=actor)
        else:
            result = commit(command, state, actor=actor)
        return await tx.save(result, actor=actor, privately=privately)


async def _written(storage: Storage) -> dict[str, list[int]]:
    """A workspace of one shared chat and file, and one private to Alice; the ``seq`` of each."""
    seqs: dict[str, list[int]] = {}
    ours = Privately()
    hers = Privately(threads={HER_THREAD: "alice"}, artifacts={HER_FILE: "alice"})
    for name, command, privately in (
        ("ours", CreateThread(thread_id=THE_THREAD), ours),
        ("hers", CreateThread(thread_id=HER_THREAD), hers),
        (
            "a",
            PostMessage(thread_id=HER_THREAD, message_id="m1", content="the secret launch"),
            hers,
        ),
        (
            "b",
            PostMessage(thread_id=THE_THREAD, message_id="m2", content="the shared launch"),
            ours,
        ),
        ("c", PostMessage(thread_id=HER_THREAD, message_id="m3", content="the secret again"), hers),
        ("d", PostMessage(thread_id=THE_THREAD, message_id="m4", content="the shared again"), ours),
        (
            "file",
            CreateArtifact(artifact_id=THE_FILE, kind="note", data={}, thread_id=THE_THREAD),
            ours,
        ),
        (
            "hers_file",
            CreateArtifact(artifact_id=HER_FILE, kind="note", data={}, thread_id=HER_THREAD),
            hers,
        ),
        (
            "proposal",
            ProposeChange(proposal_id=HER_PROPOSAL, change=_edit(THE_FILE)),
            Privately(proposals={HER_PROPOSAL: "alice"}),
        ),
        ("run", RunStarted(run_id=HER_RUN, thread_id=HER_THREAD), hers),
    ):
        actor = AGENT if name in ("proposal", "run") else ACTOR
        seqs[name] = [e.seq for e in await _do(storage, command, privately, actor=actor)]
    return seqs


@dataclass(frozen=True)
class Sees:
    """What a reader is expected to read of the workspace ``_written`` makes."""

    reader: Reader
    private: bool


READERS = [
    pytest.param(Sees(ALICES, True), id="her own"),
    pytest.param(Sees(KEEPER, True), id="a keeper"),
    pytest.param(Sees(BOBS, False), id="someone else"),
    pytest.param(Sees(NOBODY, False), id="nobody"),
]


@pytest.mark.parametrize("sees", READERS)
async def test_a_chat_is_read_only_by_the_person_it_is_private_to_and_a_keeper(
    storage: Storage, sees: Sees
) -> None:
    await _written(storage)
    reader = sees.reader
    threads = {t.id for t in await storage.threads(SCOPE, reader=reader)}
    assert threads == ({THE_THREAD, HER_THREAD} if sees.private else {THE_THREAD})
    assert (await storage.thread(SCOPE, HER_THREAD, reader=reader) is not None) is sees.private
    assert await storage.thread(SCOPE, THE_THREAD, reader=reader) is not None


@pytest.mark.parametrize("sees", READERS)
async def test_a_file_is_read_only_by_the_person_it_is_private_to_and_a_keeper(
    storage: Storage, sees: Sees
) -> None:
    await _written(storage)
    reader = sees.reader
    found = {a.id for a in await storage.artifacts(SCOPE, reader=reader)}
    assert found == ({THE_FILE, HER_FILE} if sees.private else {THE_FILE})
    assert (await storage.artifact(SCOPE, HER_FILE, reader=reader) is not None) is sees.private
    assert (len(await storage.revisions(SCOPE, HER_FILE, reader=reader)) == 1) is sees.private
    assert len(await storage.revisions(SCOPE, THE_FILE, reader=reader)) == 1


@pytest.mark.parametrize("sees", READERS)
async def test_a_proposal_and_a_run_are_read_only_by_the_person_their_chat_is_private_to(
    storage: Storage, sees: Sees
) -> None:
    await _written(storage)
    reader = sees.reader
    proposals = [p.id for p in await storage.proposals(SCOPE, reader=reader)]
    assert proposals == ([HER_PROPOSAL] if sees.private else [])
    assert [p.id for p in await storage.proposals(SCOPE, reader=reader, status="pending")] == (
        proposals
    )
    assert (await storage.proposal(SCOPE, HER_PROPOSAL, reader=reader) is not None) is sees.private
    runs = [r.id for r in await storage.runs(SCOPE, reader=reader)]
    assert runs == ([HER_RUN] if sees.private else [])
    assert [r.id for r in await storage.runs(SCOPE, reader=reader, thread_id=HER_THREAD)] == runs
    assert [r.id for r in await storage.runs(SCOPE, reader=reader, status="running")] == runs
    assert (await storage.run(SCOPE, HER_RUN, reader=reader) is not None) is sees.private


@pytest.mark.parametrize("sees", READERS)
async def test_the_log_shows_a_reader_only_what_they_may_read(storage: Storage, sees: Sees) -> None:
    seqs = await _written(storage)
    every = sorted(seq for each in seqs.values() for seq in each)
    shared = sorted(seq for name in ("ours", "b", "d", "file") for seq in seqs[name])
    expected = every if sees.private else shared
    assert [e.seq for e in await storage.read(SCOPE, reader=sees.reader)] == expected
    assert await storage.head_seq(SCOPE, reader=sees.reader) == every[-1]


async def test_a_window_of_the_log_counts_only_what_the_reader_reads(storage: Storage) -> None:
    seqs = await _written(storage)
    shared = sorted(seq for name in ("ours", "b", "d", "file") for seq in seqs[name])
    # The last of the log is private (Alice's file), and the first of it is Alice's too.
    last = await storage.read(SCOPE, reader=BOBS, last=2)
    assert [e.seq for e in last] == shared[-2:], "the last two that Bob reads, not two that don't"
    first = await storage.read(SCOPE, reader=BOBS, limit=3)
    assert [e.seq for e in first] == shared[:3]
    window = await storage.read(SCOPE, reader=BOBS, after_seq=seqs["ours"][0], limit=1)
    assert [e.seq for e in window] == [seqs["b"][0]], "past Alice's chat, which he skips"
    mine = await storage.read(SCOPE, reader=ALICES, last=2)
    assert [e.seq for e in mine] == sorted(seq for each in seqs.values() for seq in each)[-2:]
    named = await storage.read(SCOPE, reader=BOBS, threads=[HER_THREAD])
    assert {e.seq for e in named} <= set(shared), "naming a chat doesn't read it"
    assert not [e for e in named if e.thread_id == HER_THREAD]


async def test_a_subscription_is_told_only_what_its_reader_may_read(storage: Storage) -> None:
    seqs = await _written(storage)
    shared = sorted(seq for name in ("ours", "b", "d", "file") for seq in seqs[name])
    heard: list[int] = []

    async def listen() -> None:
        async for envelope in storage.subscribe(SCOPE, reader=BOBS):
            heard.append(envelope.seq)
            if envelope.seq >= later:
                return

    later = 10_000
    task = asyncio.create_task(listen())
    await asyncio.sleep(0.2)
    assert heard == shared, "what is stored, past a private tail"
    private = Privately(threads={HER_THREAD: "alice"})
    await _do(storage, PostMessage(thread_id=HER_THREAD, message_id="m5", content="mm"), private)
    public = await _do(storage, PostMessage(thread_id=THE_THREAD, message_id="m6", content="hi"))
    later = public[0].seq
    async with asyncio.timeout(10):
        await task
    assert heard == [*shared, public[0].seq], "not the private one between"


@pytest.mark.parametrize("sees", READERS)
async def test_what_is_said_in_a_private_chat_is_found_only_by_its_person(
    storage: Storage, sees: Sees
) -> None:
    seqs = await _written(storage)
    reader = sees.reader
    found = await storage.search(SCOPE, HER_THREAD, search_of("secret"), reader=reader, limit=10)
    assert len(found) == (2 if sees.private else 0)
    typed = await storage.search(
        SCOPE, HER_THREAD, search_of("ecre", as_typed=True), reader=reader, limit=10
    )
    assert len(typed) == (2 if sees.private else 0)
    said = await storage.said(SCOPE, HER_THREAD, reader=reader, limit=10)
    assert [h.envelope.seq for h in said] == (seqs["a"] + seqs["c"] if sees.private else [])
    ours = await storage.said(SCOPE, THE_THREAD, reader=reader, limit=10)
    assert [h.envelope.seq for h in ours] == seqs["b"] + seqs["d"]


async def test_a_chat_that_is_private_is_not_ranked_by_what_the_reader_may_not_read(
    storage: Storage,
) -> None:
    """A rare word in someone's private rows of a shared chat doesn't change what others read."""
    await _written(storage)
    plain = await storage.search(SCOPE, THE_THREAD, search_of("launch"), reader=BOBS, limit=10)
    await _do(
        storage,
        PostMessage(thread_id=THE_THREAD, message_id="m7", content="launch launch launch"),
        reader=KEEPER,
    )
    more = await storage.search(SCOPE, THE_THREAD, search_of("launch"), reader=BOBS, limit=10)
    assert len(more) == len(plain) + 1, "in a shared chat everything is read"
    assert await storage.search(SCOPE, HER_THREAD, search_of("launch"), reader=BOBS, limit=10) == []


@pytest.mark.parametrize("sees", READERS)
async def test_a_chats_history_is_read_only_by_its_person(storage: Storage, sees: Sees) -> None:
    await _written(storage)
    privately = Privately(threads={HER_THREAD: "alice"})
    for thread, private in ((HER_THREAD, privately), (THE_THREAD, NOTHING_PRIVATE)):
        async with storage.transaction(SCOPE, reader=KEEPER) as tx:
            await tx.append_history(thread, b"[1]")
            del private
    chunks = await storage.history(SCOPE, HER_THREAD, reader=sees.reader)
    assert len(chunks) == (1 if sees.private else 0)
    assert len(await storage.history(SCOPE, THE_THREAD, reader=sees.reader)) == 1


@pytest.mark.parametrize("sees", READERS)
async def test_what_a_transaction_loads_for_core_is_only_what_its_reader_may_read(
    storage: Storage, sees: Sees
) -> None:
    await _written(storage)
    wanted = Needs(
        artifacts=frozenset({HER_FILE, THE_FILE}),
        proposals=frozenset({HER_PROPOSAL}),
        threads=frozenset({HER_THREAD, THE_THREAD}),
        runs=frozenset({HER_RUN}),
    )
    async with storage.transaction(SCOPE, reader=sees.reader) as tx:
        state = await tx.load(wanted)
    assert (state.threads[HER_THREAD] is not None) is sees.private
    assert state.threads[THE_THREAD] is not None
    assert (state.artifacts[HER_FILE] is not None) is sees.private
    assert state.artifacts[THE_FILE] is not None
    assert (state.proposals[HER_PROPOSAL] is not None) is sees.private
    assert (state.runs[HER_RUN] is not None) is sees.private


async def test_a_reader_who_may_not_read_a_chat_cannot_make_one_of_its_id(
    storage: Storage,
) -> None:
    await _written(storage)
    with pytest.raises(AlreadyExists):
        await _do(storage, CreateThread(thread_id=HER_THREAD), reader=BOBS, actor=BOB)
    with pytest.raises(AlreadyExists):
        await _do(
            storage,
            CreateArtifact(artifact_id=HER_FILE, kind="note", data={}),
            reader=BOBS,
            actor=BOB,
        )
    stored = {t.id for t in await storage.threads(SCOPE, reader=ALICES)}
    assert stored == {HER_THREAD, THE_THREAD}, "nothing was written over hers"
    assert len(await storage.revisions(SCOPE, HER_FILE, reader=ALICES)) == 1


async def test_what_names_a_chat_the_writer_cannot_read_is_not_found(storage: Storage) -> None:
    await _written(storage)
    # Core is shown no such chat by the transaction that Bob reads in, so what names it is made
    # as a keeper decides it; the save is then Bob's, which says what it says of any missing chat.
    command = PostMessage(thread_id=HER_THREAD, message_id="m9", content="hello")
    async with storage.transaction(SCOPE, reader=KEEPER) as tx:
        result = commit(command, await tx.load(needs(command, actor=ACTOR)), actor=ACTOR)
    head = await storage.head_seq(SCOPE, reader=KEEPER)
    async with storage.transaction(SCOPE, reader=BOBS) as tx:
        with pytest.raises(NotFound):
            await tx.save(result, actor=ACTOR)
    assert await storage.head_seq(SCOPE, reader=KEEPER) == head, "nothing was written"


async def test_only_a_keeper_makes_a_row_private_to_someone_else(storage: Storage) -> None:
    command = CreateThread(thread_id="x")
    mark = Privately(threads={"x": "alice"})
    with pytest.raises(ValueError, match="own reader"):
        await _do(storage, command, mark, reader=BOBS, actor=BOB)
    with pytest.raises(ValueError, match="own reader"):
        await _do(storage, command, mark, reader=NOBODY, actor=BOB)
    assert await storage.thread(SCOPE, "x", reader=KEEPER) is None, "nothing was written"
    await _do(storage, command, mark, reader=ALICES, actor=ALICE)
    assert await storage.thread(SCOPE, "x", reader=BOBS) is None
    assert await storage.thread(SCOPE, "x", reader=ALICES) is not None


async def test_a_person_may_make_a_row_private_to_themself(storage: Storage) -> None:
    mark = Privately(threads={"mine": "bob"})
    await _do(storage, CreateThread(thread_id="mine"), mark, reader=BOBS, actor=BOB)
    assert [t.id for t in await storage.threads(SCOPE, reader=BOBS)] == ["mine"]
    assert await storage.threads(SCOPE, reader=ALICES) == []


Stored = tuple[str | None, str | None, list[tuple[str | None, str | None]]]


async def _stored_marks(storage: Storage, artifact_id: str) -> Stored:
    """What is stored of an artifact: its private_to and origin, and each event's, in order."""
    if isinstance(storage, InMemoryStorage):
        data = storage._data(SCOPE)
        owner = data.owners.artifacts[artifact_id]
        return owner, data.origins[f"artifact:{artifact_id}"], list(data.log_marks)
    assert isinstance(storage, SqlStorage)
    async with storage._sessions() as session:
        session.info[TENANT_KEY] = SCOPE.tenant_id
        await session.execute(text("SELECT 1"))
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(text("SELECT set_config('lattice.keeper', 'on', true)"))
        row = (
            await session.execute(
                select(ArtifactRow.private_to, ArtifactRow.origin_private_to).where(
                    ArtifactRow.tenant_id == SCOPE.tenant_id, ArtifactRow.id == artifact_id
                )
            )
        ).one()
        events = (
            await session.execute(
                select(EventRow.private_to, EventRow.origin_private_to)
                .where(EventRow.tenant_id == SCOPE.tenant_id)
                .order_by(EventRow.seq)
            )
        ).all()
        return row[0], row[1], [(e[0], e[1]) for e in events]


async def test_what_a_private_chat_makes_of_a_shared_file_is_shared_and_says_where_from(
    storage: Storage,
) -> None:
    await _do(storage, CreateThread(thread_id=HER_THREAD), Privately(threads={HER_THREAD: "alice"}))
    made = CreateArtifact(artifact_id="made", kind="note", data={}, thread_id=HER_THREAD)
    await _do(storage, made)
    owner, origin, events = await _stored_marks(storage, "made")
    assert (owner, origin) == (None, "alice"), "shared, from her chat"
    assert events == [("alice", None), (None, "alice")], "her chat's own, and what it made"
    assert [a.id for a in await storage.artifacts(SCOPE, reader=BOBS)] == ["made"]


async def _origins(storage: Storage) -> dict[str, object]:
    """Where each kind of stored row says it came from, as a keeper reads the raw rows."""
    if isinstance(storage, InMemoryStorage):
        data = storage._data(SCOPE)
        return {
            "revision": list(data.revision_marks["made"]),
            "proposal": data.origins["proposal:p"],
            "proposal_owner": data.owners.proposals["p"],
            "events": list(data.log_marks),
        }
    assert isinstance(storage, SqlStorage)
    async with storage._sessions() as session:
        session.info[TENANT_KEY] = SCOPE.tenant_id
        await session.execute(text("SELECT 1"))
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(text("SELECT set_config('lattice.keeper', 'on', true)"))
        revisions = (
            await session.execute(
                select(RevisionRow.private_to, RevisionRow.origin_private_to).where(
                    RevisionRow.tenant_id == SCOPE.tenant_id, RevisionRow.artifact_id == "made"
                )
            )
        ).all()
        proposal = (
            await session.execute(
                select(ProposalRow.private_to, ProposalRow.origin_private_to).where(
                    ProposalRow.tenant_id == SCOPE.tenant_id, ProposalRow.id == "p"
                )
            )
        ).one()
        events = (
            await session.execute(
                select(EventRow.private_to, EventRow.origin_private_to)
                .where(EventRow.tenant_id == SCOPE.tenant_id)
                .order_by(EventRow.seq)
            )
        ).all()
        return {
            "revision": [(r[0], r[1]) for r in revisions],
            "proposal": proposal[1],
            "proposal_owner": proposal[0],
            "events": [(e[0], e[1]) for e in events],
        }


async def test_a_revision_a_proposal_and_an_event_of_a_private_chat_say_where_from(
    storage: Storage,
) -> None:
    await _do(storage, CreateThread(thread_id=HER_THREAD), Privately(threads={HER_THREAD: "alice"}))
    made = CreateArtifact(artifact_id="made", kind="note", data={}, thread_id=HER_THREAD)
    await _do(storage, made)
    agent = AgentActor(thread_id=HER_THREAD, run_id=HER_RUN, on_behalf_of=ALICE)
    await _do(storage, ProposeChange(proposal_id="p", change=_edit("made")), actor=agent)
    found = await _origins(storage)
    assert found["revision"] == [(None, "alice")], "shared, from her chat"
    assert found["proposal_owner"] is None
    assert found["proposal"] == "alice"
    assert found["events"] == [("alice", None), (None, "alice"), (None, "alice")]


async def test_only_a_keeper_forgets_revisions(storage: Storage) -> None:
    await _written(storage)
    with pytest.raises(ValueError, match="keeper"):
        await storage.drop_revisions(SCOPE, THE_FILE, [1], reader=ALICES)
    assert await storage.drop_revisions(SCOPE, THE_FILE, [], reader=KEEPER) == 0


# ─── The reader a storage's methods take ───


def test_every_method_of_storage_takes_a_reader_that_cannot_be_left_out() -> None:
    methods = {
        name: member
        for name, member in vars(Storage).items()
        if inspect.isfunction(member) and not name.startswith("_")
    }
    assert methods, "the protocol has methods"
    for name, method in methods.items():
        parameter = inspect.signature(method).parameters.get("reader")
        assert parameter is not None, f"Storage.{name} takes no reader"
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY, name
        assert parameter.default is inspect.Parameter.empty, f"Storage.{name} defaults it"


# ─── The pure rules ───


@pytest.mark.parametrize(
    ("reader", "owners", "expected"),
    [
        (NOBODY, {}, Seen()),
        (NOBODY.inside("t"), {"t": "alice"}, Seen()),
        (ALICES, {}, Seen(person="alice")),
        (ALICES.inside("t"), {"t": "alice"}, Seen(person="alice")),
        (ALICES.inside("t"), {"t": None}, Seen()),
        (ALICES.inside("t"), {"t": "bob"}, Seen()),
        (ALICES.inside("t"), {}, Seen()),
        (ALICES.inside("t").inside("u"), {"t": "alice", "u": None}, Seen()),
        (ALICES.inside("t").inside("u"), {"t": "alice", "u": "alice"}, Seen(person="alice")),
        (KEEPER, {}, Seen(everyone=True)),
        (KEEPER.inside("t"), {"t": "alice"}, Seen(person="alice")),
        (KEEPER.inside("t"), {"t": None}, Seen()),
        (KEEPER.inside("t").inside("u"), {"t": "alice", "u": "bob"}, Seen()),
        (KEEPER.inside("t").inside("u"), {"t": "alice", "u": "alice"}, Seen(person="alice")),
    ],
)
def test_a_reader_is_worked_out_from_whose_each_of_its_chats_is(
    reader: Reader, owners: dict[str, str | None], expected: Seen
) -> None:
    assert resolve(reader, owners) == expected
    assert lookup_needed(reader) is bool(
        reader.within and (reader.everyone or reader.person is not None)
    )


def test_a_row_is_read_by_its_person_and_by_everyone_and_when_it_is_no_ones() -> None:
    assert Seen().reads(None)
    assert not Seen().reads("alice")
    assert Seen(person="alice").reads("alice")
    assert not Seen(person="alice").reads("bob")
    assert Seen(everyone=True).reads("bob")


def _result(command: Command, state_of: Storage | None = None) -> None:
    del command, state_of


def test_a_save_names_the_marks_of_what_it_writes() -> None:
    from artifactr.core import State

    thread = commit(CreateThread(thread_id="t"), State(threads={"t": None}), actor=ACTOR)
    marks = derive(thread, [], Owners(), Privately(threads={"t": "alice"}))
    assert marks.threads == {"t": "alice"}
    assert marks.runs == {}
    stored = derive(thread, [], Owners(threads={"t": None}), Privately(threads={"t": "alice"}))
    assert stored.threads == {"t": None}, "a stored chat keeps its mark, whatever is given"
    with pytest.raises(AlreadyExists):
        refuse(thread, Owners(threads={"t": "bob"}), NOTHING_PRIVATE, Seen(person="alice"))
    refuse(thread, Owners(threads={"t": "bob"}), NOTHING_PRIVATE, Seen(everyone=True))
    refuse(thread, Owners(threads={"t": "alice"}), NOTHING_PRIVATE, Seen(person="alice"))


async def test_a_private_tail_makes_a_subscription_wait_and_not_spin(storage: Storage) -> None:
    """With a thousand private events at the head, a subscriber looks again only when told."""
    await _written(storage)
    asked: list[str] = []
    if isinstance(storage, SqlStorage):
        bind = storage._sessions.kw["bind"]

        @event.listens_for(bind.sync_engine, "before_cursor_execute")
        def _count(*args: object) -> None:
            asked.append(str(args[2]))

    private = Privately(threads={HER_THREAD: "alice"})
    async with storage.transaction(SCOPE, reader=KEEPER) as tx:
        for number in range(1000):
            post = PostMessage(thread_id=HER_THREAD, message_id=f"x{number}", content="more")
            state = await tx.load(needs(post, actor=ACTOR))
            await tx.save(commit(post, state, actor=ACTOR), actor=ACTOR, privately=private)
    heard: list[int] = []

    async def listen() -> None:
        async for envelope in storage.subscribe(SCOPE, reader=BOBS):
            heard[:] = [*heard, envelope.seq]

    asked.clear()
    task = asyncio.create_task(listen())
    await asyncio.sleep(1.2)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert len(heard) == 4, "the shared ones, none of the thousand"
    if isinstance(storage, SqlStorage):
        reads = [q for q in asked if "artifactr_events" in q]
        assert len(reads) <= 12, f"{len(reads)} reads of the log in 1.2 s: it spins"


async def test_a_person_cannot_make_a_file_or_a_proposal_private_to_someone_else(
    storage: Storage,
) -> None:
    thread = Privately(threads={"mine": "bob"})
    await _do(storage, CreateThread(thread_id="mine"), thread, reader=BOBS, actor=BOB)
    created = CreateArtifact(artifact_id="f", kind="note", data={}, thread_id="mine")
    with pytest.raises(ValueError, match="own reader"):
        await _do(storage, created, Privately(artifacts={"f": "alice"}), reader=BOBS, actor=BOB)
    await _do(storage, CreateArtifact(artifact_id=THE_FILE, kind="note", data={}))
    propose = ProposeChange(proposal_id="p", change=_edit(THE_FILE))
    with pytest.raises(ValueError, match="own reader"):
        await _do(storage, propose, Privately(proposals={"p": "alice"}), reader=BOBS, actor=BOB)
    assert [a.id for a in await storage.artifacts(SCOPE, reader=KEEPER)] == [THE_FILE]


async def test_a_subscription_reads_a_log_longer_than_a_page_in_pages(
    storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sql_storage, "_PAGE", 2)
    seqs = await _written(storage)
    shared = sorted(seq for name in ("ours", "b", "d", "file") for seq in seqs[name])
    heard: list[int] = []

    async def listen() -> None:
        async for envelope in storage.subscribe(SCOPE, reader=BOBS):
            heard[:] = [*heard, envelope.seq]

    task = asyncio.create_task(listen())
    await asyncio.sleep(0.3)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert heard == shared


class _Session:
    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, str]]] = []

    async def execute(self, statement: object, parameters: dict[str, str]) -> None:
        self.asked.append((str(statement), parameters))


@pytest.mark.parametrize(
    ("seen", "expected"),
    [
        (Seen(), {"reader": "", "keeper": ""}),
        (Seen(person="alice"), {"reader": "alice", "keeper": ""}),
        (Seen(everyone=True), {"reader": "", "keeper": "on"}),
    ],
)
async def test_a_transaction_on_postgresql_tells_it_whose_rows_it_reads(
    seen: Seen, expected: dict[str, str]
) -> None:
    """Told for the transaction only (``true``), so a pooled connection carries none on."""
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        storage = SqlStorage(engine, row_level_security=True)
        storage._rls = True
        session = _Session()
        await storage._set(cast(Any, session), seen)
    finally:
        await engine.dispose()
    [(statement, parameters)] = session.asked
    assert parameters == expected
    assert statement.count(", true)") == 2, "both settings last a transaction"


@pytest.mark.parametrize("private_first", [True, False])
async def test_two_creates_of_one_id_at_once_leave_one_and_refuse_the_other(
    storage: Storage, private_first: bool
) -> None:
    """One is private to Alice, the other Bob's, public. Whichever comes second is refused."""

    async def alice() -> object:
        mark = Privately(threads={"race": "alice"})
        return await _do(storage, CreateThread(thread_id="race"), mark, reader=ALICES, actor=ALICE)

    async def bob() -> object:
        return await _do(storage, CreateThread(thread_id="race"), reader=BOBS, actor=BOB)

    first, second = (alice, bob) if private_first else (bob, alice)
    done = await asyncio.gather(first(), second(), return_exceptions=True)
    refused = [d for d in done if isinstance(d, AlreadyExists)]
    assert len(refused) == 1, done
    assert sum(isinstance(d, list) for d in done) == 1, done
    stored = await storage.thread(SCOPE, "race", reader=KEEPER)
    assert stored is not None
    alice_won = isinstance(done[0 if private_first else 1], list)
    assert (await storage.thread(SCOPE, "race", reader=BOBS) is None) is alice_won
    assert await storage.thread(SCOPE, "race", reader=ALICES) is not None
