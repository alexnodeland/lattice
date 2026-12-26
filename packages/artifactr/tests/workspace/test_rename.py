"""Renaming a chat through a workspace: who may, what the log keeps, and what each storage holds.

Alice may write in the chat. Vera may only read it, as a viewer does: she is let in, may read the
chat and give feedback, and nothing else.
"""

import pytest

from artifactr.core import (
    Actor,
    Forbidden,
    NotFound,
    PostMessage,
    Recorded,
    RenameThread,
    ThreadRenamed,
    UserActor,
)
from artifactr.workspace import Access, Storage, Workspace, Workspaces

ALICE = UserActor(id="alice", name="Alice")
BOB = UserActor(id="bob", name="Bob")
VERA = UserActor(id="vera", name="Vera")
EVERYONE_CAN_READ = frozenset({"artifactr:open", "artifactr:read_threads", "artifactr:read_events"})


class Viewers:
    """Alice may do everything; Vera only what ``EVERYONE_CAN_READ`` lists. It records Vera's."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str | None]] = []

    async def authorize(
        self, _tenant_id: str, _workspace_id: str | None, actor: Actor, access: Access
    ) -> bool:
        if actor == VERA:
            self.asked.append((access.action, access.thread_id))
            return access.action in EVERYONE_CAN_READ
        return True


async def _renames(ws: Workspace) -> list[tuple[Actor, ThreadRenamed]]:
    """Each rename in the log, with whoever made it, oldest first."""
    return [(e.actor, e.event) for e in await ws.read() if isinstance(e.event, ThreadRenamed)]


@pytest.fixture
def viewers() -> Viewers:
    return Viewers()


@pytest.fixture
def workspaces(storage: Storage, viewers: Viewers) -> Workspaces:
    return Workspaces(storage, authorize=viewers.authorize)


async def test_whoever_may_post_may_rename_and_the_log_keeps_both_names(
    workspaces: Workspaces,
) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    thread = await alice.create_thread("Quick question")
    outcome = await alice.commit(RenameThread(thread_id=thread.id, title="Launch plan"))
    assert isinstance(outcome, Recorded)
    assert (await alice.thread(thread.id)).title == "Launch plan"
    assert [t.title for t in await alice.threads()] == ["Launch plan"]
    [(actor, renamed)] = await _renames(alice)
    assert (renamed.title, renamed.previous) == ("Launch plan", "Quick question")
    assert (actor, renamed.thread_id) == (ALICE, thread.id)


async def test_a_second_person_who_may_write_renames_it_again_and_is_named_in_the_log(
    workspaces: Workspaces,
) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    thread = await alice.create_thread("A")
    bob = await workspaces.open("t", "w", actor=BOB)
    await bob.commit(RenameThread(thread_id=thread.id, title="B"))
    await alice.commit(RenameThread(thread_id=thread.id, title="C"))
    assert [(a, e.previous, e.title) for a, e in await _renames(alice)] == [
        (BOB, "A", "B"),
        (ALICE, "B", "C"),
    ]


async def test_the_same_name_is_recorded_as_nothing(workspaces: Workspaces) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    thread = await alice.create_thread("Plan")
    before = len(await alice.read())
    outcome = await alice.commit(RenameThread(thread_id=thread.id, title="Plan"))
    assert isinstance(outcome, Recorded)
    assert len(await alice.read()) == before


async def test_someone_who_may_only_read_is_refused_and_nothing_changes(
    workspaces: Workspaces, viewers: Viewers
) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    thread = await alice.create_thread("Plan")
    vera = await workspaces.open("t", "w", actor=VERA)
    assert (await vera.thread(thread.id)).title == "Plan"
    with pytest.raises(Forbidden):
        await vera.commit(RenameThread(thread_id=thread.id, title="Mine"))
    assert viewers.asked[-1] == ("artifactr:post_message", thread.id), "it asks what posting asks"
    with pytest.raises(Forbidden):
        await vera.commit(PostMessage(thread_id=thread.id, content="hi"))
    assert (await alice.thread(thread.id)).title == "Plan"
    assert await _renames(alice) == []


async def test_a_missing_chat_is_not_found(workspaces: Workspaces) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    with pytest.raises(NotFound):
        await alice.commit(RenameThread(thread_id="thr_nope", title="x"))
