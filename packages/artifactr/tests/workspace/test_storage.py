"""The storage contract, below the workspace: transactions, reads, leases and cursors."""

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from artifactr.core import (
    AppEvent,
    CompactThread,
    CreateArtifact,
    CreateThread,
    Cut,
    Envelope,
    MessagePosted,
    Needs,
    PostMessage,
    Revision,
    State,
    ThreadCompacted,
    UserActor,
    commit,
    needs,
)
from artifactr.sql import storage as sql_storage
from artifactr.workspace import Reader, Scope, Storage, Transaction, Workspace, Workspaces
from tests.artifact_types import Note
from tests.workspace.conftest import StorageFactory

ALICE = UserActor(id="alice")
SCOPE = Scope("tenant_a", "ws_1")
HANG = 10
"""Seconds past which a transaction after a cancelled one is taken to hang."""


async def _create_thread(storage: Storage, thread_id: str) -> None:
    command = CreateThread(thread_id=thread_id)
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        state = await tx.load(needs(command, actor=ALICE))
        await tx.save(commit(command, state, actor=ALICE), actor=ALICE)


async def test_later_loads_in_a_transaction_see_earlier_saves(storage: Storage) -> None:
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        first = CreateThread(thread_id="t1")
        await tx.save(
            commit(first, await tx.load(needs(first, actor=ALICE)), actor=ALICE), actor=ALICE
        )
        loaded = await tx.load(Needs(threads=frozenset({"t1", "t2"})))
        assert loaded.threads["t1"] is not None
        assert loaded.threads["t2"] is None
        envelopes = await tx.save(
            commit(CreateThread(thread_id="t2"), State(threads={"t2": None}), actor=ALICE),
            actor=ALICE,
        )
        assert [e.seq for e in envelopes] == [2], "seq continues within the transaction"
        post = PostMessage(thread_id="t1", message_id="m1", content="hi")
        await tx.save(
            commit(post, await tx.load(needs(post, actor=ALICE)), actor=ALICE), actor=ALICE
        )
        messages = (await tx.load(Needs(messages=frozenset({"m1", "m2"})))).messages
        assert messages == {"m1": True, "m2": False}


async def test_a_transaction_that_raises_rolls_back(storage: Storage) -> None:
    post = PostMessage(thread_id="t1", message_id="m1", content="hi")

    async def save_then_fail() -> None:
        async with storage.transaction(SCOPE, reader=Reader()) as tx:
            await tx.save(
                commit(CreateThread(thread_id="t1"), State(threads={"t1": None}), actor=ALICE),
                actor=ALICE,
            )
            await tx.save(
                commit(post, await tx.load(needs(post, actor=ALICE)), actor=ALICE), actor=ALICE
            )
            await tx.append_history("t1", b"[]")
            raise RuntimeError("the host failed after saving")

    with pytest.raises(RuntimeError):
        await save_then_fail()
    assert await storage.head_seq(SCOPE, reader=Reader()) == 0
    assert await storage.thread(SCOPE, "t1", reader=Reader()) is None
    assert await storage.history(SCOPE, "t1", reader=Reader()) == []
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        assert (await tx.load(Needs(messages=frozenset({"m1"})))).messages == {"m1": False}


async def test_a_transaction_cancelled_at_any_await_leaves_the_workspace_usable(
    storage: Storage,
) -> None:
    # Cancelled after each number of yields in turn, until one ends before its cancellation
    # comes. A hundred at most: a loop that never blocks would starve a driver's thread.
    for yields in range(100):
        task = asyncio.create_task(_create_thread(storage, f"t{yields}"))
        for _ in range(yields):
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        # The next transaction must not hang on what the cancelled one left: the bound turns a hang
        # into a failure, and is no measure of speed. One second wasn't: on a loaded runner, the
        # next transaction on PostgreSQL with row-level security, a fresh connection, took longer.
        async with asyncio.timeout(HANG):
            await _create_thread(storage, f"next{yields}")
        if not task.cancelled():
            task.result()
            break
    log = await storage.read(SCOPE, reader=Reader())
    assert [e.seq for e in log] == list(range(1, len(log) + 1))
    threads = {thread.id for thread in await storage.threads(SCOPE, reader=Reader())}
    assert {e.thread_id for e in log} == threads, "all or nothing"


async def test_reads_filter_and_page(storage: Storage) -> None:
    for thread_id in ("t1", "t2", "t3"):
        await _create_thread(storage, thread_id)
    assert [e.seq for e in await storage.read(SCOPE, after_seq=1, limit=1, reader=Reader())] == [2]
    assert await storage.artifacts(SCOPE, kind="note", reader=Reader()) == []


async def test_reads_take_a_window_for_some_threads_from_its_start_or_its_end(
    storage: Storage, ws: Workspace
) -> None:
    one = await ws.create_thread("one")  # 1
    two = await ws.create_thread("two")  # 2
    await ws.post_message(one.id, "in one")  # 3
    await ws.post_message(two.id, "in two")  # 4
    await ws.commit(CreateArtifact(artifact_id="n1", kind="note", data={}, thread_id=two.id))  # 5
    await ws.record(AppEvent(name="exported"))  # 6: no thread
    await ws.post_message(two.id, "again in two")  # 7

    async def seqs(**options: Any) -> list[int]:
        return [envelope.seq for envelope in await storage.read(SCOPE, reader=Reader(), **options)]

    assert await seqs(before_seq=3) == [1, 2]
    assert await seqs(after_seq=2, before_seq=5) == [3, 4]
    assert await seqs(before_seq=0) == []
    assert await seqs(before_seq=100) == [1, 2, 3, 4, 5, 6, 7]
    assert await seqs(threads={one.id}) == [1, 3, 5, 6], "the artifact event reaches everyone"
    assert await seqs(threads=[one.id, two.id], after_seq=4) == [5, 6, 7]
    assert await seqs(threads=()) == [5, 6]
    assert await seqs(limit=2, threads={two.id}, after_seq=2) == [4, 5]
    assert await seqs(limit=0) == []
    assert await seqs(last=2) == [6, 7], "the tail, oldest first"
    assert await seqs(last=2, threads={one.id}) == [5, 6]
    assert await seqs(last=10, after_seq=4) == [5, 6, 7]
    assert await seqs(last=0) == []
    tail = await seqs(last=2, threads={one.id})
    assert await seqs(last=2, threads={one.id}, before_seq=tail[0]) == [1, 3], "paging backwards"


async def test_envelopes_are_stamped_and_scoped(storage: Storage) -> None:
    await _create_thread(storage, "t1")
    [envelope] = await storage.read(SCOPE, reader=Reader())
    assert (envelope.seq, envelope.workspace_id, envelope.thread_id, envelope.actor) == (
        1,
        "ws_1",
        "t1",
        ALICE,
    )
    assert envelope.ts.tzinfo is not None
    assert envelope.traceparent is None, "saved without a trace context"


async def test_a_revision_is_dated_as_its_events_are(storage_factory: StorageFactory) -> None:
    times = iter([datetime(2026, 10, 1, 9, tzinfo=UTC), datetime(2026, 10, 2, 17, tzinfo=UTC)])
    storage = storage_factory(lambda: next(times))
    ws = await Workspaces(storage).open("tenant_a", "ws_1", actor=ALICE)
    await ws.create(Note(text="Ship Friday"), artifact_id="n1")
    await ws.commit((await ws.get(Note, "n1")).edit_text("Friday", "Monday"))
    stamped = [envelope.ts for envelope in await storage.read(SCOPE, reader=Reader())]
    assert [revision.at for revision in await ws.revisions("n1")] == stamped
    assert stamped == [datetime(2026, 10, 1, 9, tzinfo=UTC), datetime(2026, 10, 2, 17, tzinfo=UTC)]


async def test_earlier_revisions_are_dropped_and_the_current_one_never(storage: Storage) -> None:
    ws = await Workspaces(storage).open("tenant_a", "ws_1", actor=ALICE)
    other = await Workspaces(storage).open("tenant_b", "ws_1", actor=ALICE)
    for handle in (ws, other):
        await handle.create(Note(text="a"), artifact_id="n1")
        for text in ("b", "c", "d"):
            note = await handle.get(Note, "n1")
            await handle.commit(note.edit_text(note.data.text, text))
    # 4 is the current version: named, it is kept; 9 isn't held, and is passed over.
    assert (
        await storage.drop_revisions(SCOPE, "n1", [2, 3, 4, 9], reader=Reader(everyone=True)) == 2
    )
    assert [revision.version for revision in await ws.revisions("n1")] == [1, 4]
    assert (await ws.get(Note, "n1")).data.text == "d"
    assert await storage.drop_revisions(SCOPE, "n1", [], reader=Reader(everyone=True)) == 0
    assert await storage.drop_revisions(SCOPE, "n9", [1], reader=Reader(everyone=True)) == 0
    # The same artifact in another tenant keeps every revision.
    assert [revision.version for revision in await other.revisions("n1")] == [1, 2, 3, 4]


async def test_revisions_are_dropped_a_few_at_a_time_and_in_their_workspace_alone(
    storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sql_storage, "DROPPED_AT_ONCE", 2)
    ws = await Workspaces(storage).open("tenant_a", "ws_1", actor=ALICE)
    beside = await Workspaces(storage).open("tenant_a", "ws_2", actor=ALICE)
    for handle in (ws, beside):
        await handle.create(Note(text="a"), artifact_id="n1")
        for text in ("b", "c", "d", "e", "f"):
            note = await handle.get(Note, "n1")
            await handle.commit(note.edit_text(note.data.text, text))
    assert (
        await storage.drop_revisions(SCOPE, "n1", [5, 2, 3, 4, 2], reader=Reader(everyone=True))
        == 4
    )
    assert [revision.version for revision in await ws.revisions("n1")] == [1, 6]
    # The same artifact in another workspace of the tenant keeps every revision.
    assert [revision.version for revision in await beside.revisions("n1")] == [1, 2, 3, 4, 5, 6]


def test_a_revision_saved_before_revisions_were_dated_reads_as_undated() -> None:
    stored = {
        "artifact_id": "n1",
        "version": 1,
        "kind": "note",
        "data": {},
        "actor": ALICE.model_dump(),
    }
    assert Revision.model_validate(stored).at is None


async def test_envelopes_keep_the_trace_context_they_were_saved_with(storage: Storage) -> None:
    traceparent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    command = CreateThread(thread_id="t1")
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        state = await tx.load(needs(command, actor=ALICE))
        [saved] = await tx.save(
            commit(command, state, actor=ALICE), actor=ALICE, traceparent=traceparent
        )
    assert saved.traceparent == traceparent
    assert await storage.read(SCOPE, reader=Reader()) == [saved]


async def test_a_compaction_is_kept_with_its_thread_and_its_moment_with_its_zone(
    storage: Storage,
) -> None:
    await _create_thread(storage, "t1")
    clears_to = datetime(2026, 12, 24, 9, 30, 15, 123456, tzinfo=UTC)
    command = CompactThread(thread_id="t1", note="keep the budget")
    cut = Cut(clears_to=clears_to, tokens_before=9000, tokens_after=1200)
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        state = await tx.load(needs(command, actor=ALICE))
        await tx.save(commit(command, state, actor=ALICE, cut=cut), actor=ALICE)
    thread = await storage.thread(SCOPE, "t1", reader=Reader())
    assert thread is not None
    assert thread.compaction is not None
    assert thread.compaction.compaction_id == command.compaction_id
    assert thread.compaction.clears_to == clears_to
    assert thread.compaction.clears_to.utcoffset() == timedelta(0), "it keeps its zone"
    assert (thread.compaction.tokens_before, thread.compaction.tokens_after) == (9000, 1200)
    assert thread.compaction.note == "keep the budget"
    [event] = [e.event for e in await storage.read(SCOPE, threads=["t1"], reader=Reader())][-1:]
    assert isinstance(event, ThreadCompacted)
    assert event.clears_to == clears_to
    assert event.compaction_id == command.compaction_id
    again = Cut(
        in_effect=command.compaction_id,
        clears_to=clears_to + timedelta(microseconds=1),
        tokens_before=1,
        tokens_after=1,
    )
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        later = CompactThread(thread_id="t1")
        state = await tx.load(needs(later, actor=ALICE))
        await tx.save(commit(later, state, actor=ALICE, cut=again), actor=ALICE)
    replaced = await storage.thread(SCOPE, "t1", reader=Reader())
    assert replaced is not None
    assert replaced.compaction is not None
    assert replaced.compaction.compaction_id == later.compaction_id, "the latest is in effect"


async def test_leases_belong_to_their_holder(storage: Storage) -> None:
    ttl = timedelta(minutes=1)
    assert await storage.acquire_lease(SCOPE, "k", "a", ttl, reader=Reader())
    assert await storage.acquire_lease(SCOPE, "k", "a", ttl, reader=Reader()), (
        "the holder can renew"
    )
    assert not await storage.acquire_lease(SCOPE, "k", "b", ttl, reader=Reader())
    await storage.release_lease(SCOPE, "k", "b", reader=Reader())  # not b's to release
    assert not await storage.acquire_lease(SCOPE, "k", "b", ttl, reader=Reader())
    await storage.release_lease(SCOPE, "k", "a", reader=Reader())
    assert await storage.acquire_lease(SCOPE, "k", "b", ttl, reader=Reader())
    await storage.release_lease(SCOPE, "missing", "b", reader=Reader())


async def test_a_lease_is_renewed_only_by_its_holder_and_never_taken(
    storage_factory: StorageFactory,
) -> None:
    now = datetime(2026, 9, 28, tzinfo=UTC)
    storage = storage_factory(lambda: now)
    ttl = timedelta(seconds=30)
    assert not await storage.renew_lease(SCOPE, "k", "a", ttl, reader=Reader()), (
        "no one's lease is not taken"
    )
    assert await storage.acquire_lease(SCOPE, "k", "a", ttl, reader=Reader())
    now += timedelta(minutes=1)
    assert await storage.renew_lease(SCOPE, "k", "a", ttl, reader=Reader()), (
        "its holder's, though expired"
    )
    assert await storage.lease(SCOPE, "k", reader=Reader()) == ("a", now + ttl)
    assert not await storage.renew_lease(SCOPE, "k", "b", ttl, reader=Reader()), (
        "another's is not renewed"
    )
    now += timedelta(minutes=1)
    assert await storage.acquire_lease(
        SCOPE, "k", "b", ttl, reader=Reader()
    )  # b takes it once it expired
    await storage.release_lease(SCOPE, "k", "b", reader=Reader())
    assert not await storage.renew_lease(SCOPE, "k", "a", ttl, reader=Reader()), (
        "nor one another had since"
    )


async def test_an_expired_lease_can_be_taken(storage_factory: StorageFactory) -> None:
    now = datetime(2026, 9, 28, tzinfo=UTC)
    storage = storage_factory(lambda: now)
    assert await storage.acquire_lease(SCOPE, "k", "a", timedelta(seconds=30), reader=Reader())
    now += timedelta(seconds=29)
    assert not await storage.acquire_lease(SCOPE, "k", "b", timedelta(seconds=30), reader=Reader())
    now += timedelta(seconds=2)
    assert await storage.acquire_lease(SCOPE, "k", "b", timedelta(seconds=30), reader=Reader())


async def test_a_lease_is_read_until_it_expires_or_is_released(
    storage_factory: StorageFactory,
) -> None:
    now = datetime(2026, 9, 28, tzinfo=UTC)
    storage = storage_factory(lambda: now)
    assert await storage.lease(SCOPE, "k", reader=Reader()) is None, "no one has it"
    assert await storage.acquire_lease(SCOPE, "k", "a", timedelta(seconds=30), reader=Reader())
    assert await storage.lease(SCOPE, "k", reader=Reader()) == ("a", now + timedelta(seconds=30))
    assert await storage.lease(Scope("t2", SCOPE.workspace_id), "k", reader=Reader()) is None, (
        "its tenant's"
    )
    now += timedelta(seconds=30)
    assert await storage.lease(SCOPE, "k", reader=Reader()) is None, (
        "expired at its expiry, as it can be taken"
    )
    assert await storage.acquire_lease(SCOPE, "k", "b", timedelta(seconds=30), reader=Reader())
    await storage.release_lease(SCOPE, "k", "b", reader=Reader())
    assert await storage.lease(SCOPE, "k", reader=Reader()) is None


async def test_a_transaction_asks_who_holds_a_lease_expired_or_not(
    storage_factory: StorageFactory,
) -> None:
    now = datetime(2026, 10, 16, tzinfo=UTC)
    storage = storage_factory(lambda: now)
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        assert not await tx.holds_lease("k", "a"), "no one has it"
    assert await storage.acquire_lease(SCOPE, "k", "a", timedelta(seconds=30), reader=Reader())
    now += timedelta(minutes=1)  # expired, and no one took it
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        assert await tx.holds_lease("k", "a")
        assert not await tx.holds_lease("k", "b")
    assert await storage.acquire_lease(SCOPE, "k", "b", timedelta(seconds=30), reader=Reader())
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        assert not await tx.holds_lease("k", "a"), "another holder took it"


async def test_a_lease_a_transaction_asked_about_is_taken_only_once_it_ends(
    storage_factory: StorageFactory,
) -> None:
    now = datetime(2026, 10, 16, tzinfo=UTC)
    storage = storage_factory(lambda: now)
    assert await storage.acquire_lease(SCOPE, "k", "a", timedelta(seconds=30), reader=Reader())
    now += timedelta(minutes=1)
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        assert await tx.holds_lease("k", "a")
        taking = asyncio.create_task(
            storage.acquire_lease(SCOPE, "k", "b", timedelta(seconds=30), reader=Reader())
        )
        await asyncio.sleep(0.2)
        assert not taking.done(), "the lease is not taken under the transaction's answer"
    assert await taking


async def test_a_transaction_saves_a_cursor_as_it_commits(storage: Storage) -> None:
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        await tx.save_cursor("consumed", 4)
        await tx.save_cursor("consumed", 2)
    assert await storage.cursor(SCOPE, "consumed", reader=Reader()) == 4

    async def fails() -> None:
        async with storage.transaction(SCOPE, reader=Reader()) as tx:
            await tx.save_cursor("consumed", 9)
            raise RuntimeError("rolled back")

    with pytest.raises(RuntimeError, match="rolled back"):
        await fails()
    assert await storage.cursor(SCOPE, "consumed", reader=Reader()) == 4, (
        "not with a transaction that failed"
    )
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        await tx.save_cursor("consumed", 3)
    assert await storage.cursor(SCOPE, "consumed", reader=Reader()) == 4, "only forward"


async def test_a_cursor_saved_in_a_transaction_and_outside_it_keeps_the_furthest(
    storage: Storage,
) -> None:
    await storage.save_cursor(SCOPE, "consumed", 9, reader=Reader())
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        await tx.save_cursor("consumed", 4)
    assert await storage.cursor(SCOPE, "consumed", reader=Reader()) == 9
    async with storage.transaction(SCOPE, reader=Reader()) as tx:
        await tx.save_cursor("consumed", 12)
    await storage.save_cursor(SCOPE, "consumed", 10, reader=Reader())
    assert await storage.cursor(SCOPE, "consumed", reader=Reader()) == 12


async def test_cursors_only_move_forward(storage: Storage) -> None:
    assert await storage.cursor(SCOPE, "mirror", reader=Reader()) == 0
    await storage.save_cursor(SCOPE, "mirror", 5, reader=Reader())
    await storage.save_cursor(SCOPE, "mirror", 3, reader=Reader())
    assert await storage.cursor(SCOPE, "mirror", reader=Reader()) == 5, (
        "a lagging consumer cannot move it back"
    )
    await storage.save_cursor(SCOPE, "mirror", 8, reader=Reader())
    assert await storage.cursor(SCOPE, "mirror", reader=Reader()) == 8
    assert await storage.cursor(SCOPE, "another", reader=Reader()) == 0
    assert await storage.cursor(Scope("tenant_b", "ws_1"), "mirror", reader=Reader()) == 0, (
        "per workspace"
    )


async def test_concurrent_saves_of_a_cursor_leave_the_furthest(storage: Storage) -> None:
    await asyncio.gather(
        *(storage.save_cursor(SCOPE, "mirror", seq, reader=Reader()) for seq in (3, 4, 1, 2))
    )
    assert await storage.cursor(SCOPE, "mirror", reader=Reader()) == 4


async def test_a_handle_saves_its_workspaces_cursors(ws: Workspace, storage: Storage) -> None:
    await ws.save_cursor("mirror", 2)
    assert await ws.cursor("mirror") == 2
    assert await storage.cursor(SCOPE, "mirror", reader=Reader()) == 2


async def _create_in(tx: Transaction) -> None:
    command = CreateThread()
    state = await tx.load(needs(command, actor=ALICE))
    await tx.save(commit(command, state, actor=ALICE), actor=ALICE)


async def _log_in(storage: Storage, scope: Scope) -> None:
    """Commit one event in a workspace's log."""
    async with storage.transaction(scope, reader=Reader()) as tx:
        await _create_in(tx)


async def test_a_tenants_workspaces_are_those_with_an_event_ordered_by_id(
    storage: Storage,
) -> None:
    for workspace_id in ("ws_3", "ws_1", "ws_2"):
        await _log_in(storage, Scope("tenant_a", workspace_id))
    await _log_in(storage, Scope("tenant_b", "ws_0"))
    assert await storage.workspaces("tenant_a", reader=Reader()) == ["ws_1", "ws_2", "ws_3"]
    assert await storage.workspaces("tenant_b", reader=Reader()) == ["ws_0"], "per tenant"
    assert await storage.workspaces("tenant_c", reader=Reader()) == []


async def test_workspaces_are_paged_after_an_id(storage: Storage) -> None:
    for workspace_id in ("ws_1", "ws_2", "ws_3"):
        await _log_in(storage, Scope("tenant_a", workspace_id))
    assert await storage.workspaces("tenant_a", limit=2, reader=Reader()) == ["ws_1", "ws_2"]
    assert await storage.workspaces("tenant_a", after="ws_2", limit=2, reader=Reader()) == ["ws_3"]
    assert await storage.workspaces("tenant_a", after="ws_10", reader=Reader()) == [
        "ws_2",
        "ws_3",
    ], "any id"
    assert await storage.workspaces("tenant_a", after="ws_3", reader=Reader()) == []


async def test_a_workspace_without_an_event_is_not_listed(storage: Storage) -> None:
    scope = Scope("tenant_a", "ws_1")
    assert await storage.head_seq(scope, reader=Reader()) == 0
    assert await storage.threads(scope, reader=Reader()) == []
    await storage.save_cursor(scope, "mirror", 1, reader=Reader())
    await storage.acquire_lease(scope, "thread:t1", "h", timedelta(seconds=5), reader=Reader())
    async with storage.transaction(scope, reader=Reader()):
        pass  # commits nothing

    async def roll_back() -> None:
        async with storage.transaction(scope, reader=Reader()) as tx:
            await _create_in(tx)
            raise RuntimeError("rolled back")

    with pytest.raises(RuntimeError):
        await roll_back()
    assert await storage.workspaces("tenant_a", reader=Reader()) == []


async def test_a_subscription_ends_when_its_storage_stream_ends() -> None:
    class FiniteStorage:
        async def subscribe(
            self, scope: Scope, *, reader: Reader, after_seq: int = 0
        ) -> AsyncGenerator[Envelope]:
            yield Envelope(
                seq=1,
                id="e1",
                ts=datetime.now(UTC),
                workspace_id="ws_1",
                thread_id="t1",
                actor=ALICE,
                event=MessagePosted(thread_id="t1", message_id="m1", content="hi"),
            )

    ws = await Workspaces(cast(Any, FiniteStorage())).open("t", "w", actor=ALICE)
    assert [e.seq async for e in ws.subscribe()] == [1]
    assert isinstance(ws, Workspace)
