"""Renaming a chat through a workspace: who may, what the log keeps, and what each storage holds.

Alice may write in the chat. Vera may only read it, as a viewer does: she is let in, may read the
chat and give feedback, and nothing else.
"""

import asyncio

import pytest

from artifactr.core import (
    Actor,
    CreateThread,
    Forbidden,
    NotFound,
    PostMessage,
    Recorded,
    RenameThread,
    SystemActor,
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


# ─── a name nobody chose (ADR-0123) ───────────────────────────────────────────


async def _standing_in(ws: Workspace, title: str = "how do I") -> str:
    command = CreateThread(title=title, stand_in=True)
    await ws.commit(command)
    return command.thread_id


async def test_a_name_asked_for_only_if_standing_in_is_given_to_a_chat_that_stands_in(
    workspaces: Workspaces,
) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    thread_id = await _standing_in(alice)
    assert (await alice.thread(thread_id)).stand_in is True
    await alice.commit(RenameThread(thread_id=thread_id, title="Convert", only_if_standing_in=True))
    named = await alice.thread(thread_id)
    assert (named.title, named.stand_in) == ("Convert", False)
    assert [(e.previous, e.title) for _, e in await _renames(alice)] == [("how do I", "Convert")]


async def test_one_that_a_person_chose_first_is_never_replaced(workspaces: Workspaces) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    thread_id = await _standing_in(alice)
    await alice.commit(RenameThread(thread_id=thread_id, title="Mine"))
    outcome = await alice.commit(
        RenameThread(thread_id=thread_id, title="Convert", only_if_standing_in=True)
    )
    assert isinstance(outcome, Recorded)
    assert (await alice.thread(thread_id)).title == "Mine"
    assert [e.title for _, e in await _renames(alice)] == ["Mine"]


async def test_a_person_who_saves_the_name_as_it_is_chooses_it(workspaces: Workspaces) -> None:
    alice = await workspaces.open("t", "w", actor=ALICE)
    thread_id = await _standing_in(alice)
    await alice.commit(RenameThread(thread_id=thread_id, title="how do I"))
    await alice.commit(RenameThread(thread_id=thread_id, title="Convert", only_if_standing_in=True))
    assert (await alice.thread(thread_id)).title == "how do I"
    assert [(e.previous, e.title) for _, e in await _renames(alice)] == [("how do I", "how do I")]


@pytest.mark.parametrize("persons_first", [True, False])
async def test_a_rename_that_races_with_the_one_that_only_if_standing_in_decides_in_the_commit(
    workspaces: Workspaces, persons_first: bool
) -> None:
    """However the two interleave, the person's name is the one left, and the log is whole."""
    alice = await workspaces.open("t", "w", actor=ALICE)
    system = (await workspaces.open("t", "w", actor=SystemActor())).acting_in(
        SystemActor(), (thread_id := await _standing_in(alice))
    )
    mine = alice.commit(RenameThread(thread_id=thread_id, title="Mine"))
    theirs = system.commit(
        RenameThread(thread_id=thread_id, title="Convert", only_if_standing_in=True)
    )
    await asyncio.gather(*((mine, theirs) if persons_first else (theirs, mine)))
    assert (await alice.thread(thread_id)).title == "Mine"
    titles = [e.title for _, e in await _renames(alice)]
    assert titles in (["Mine"], ["Convert", "Mine"])
