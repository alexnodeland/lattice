"""Whose private chats and files a handle reads, apart from whom it acts as (ADR-0122)."""

import pytest

from artifactr.core import (
    Actor,
    AgentActor,
    ExternalAgentActor,
    Forbidden,
    SystemActor,
    UserActor,
    ValidationFailed,
    Visibility,
)
from artifactr.workspace import Access, InMemoryStorage, Reader, Workspace, Workspaces

ALICE = UserActor(id="alice", name="Alice")
BOB = UserActor(id="bob", name="Bob")
AGENT = AgentActor(thread_id="t1", run_id="run_1", on_behalf_of=ALICE)
APP = ExternalAgentActor(client_id="app", on_behalf_of=ALICE)
RUNNER = SystemActor(name="runner")
NOBODY = Reader()


async def _alices() -> Workspace:
    return await Workspaces(InMemoryStorage()).open("tenant", "ws", actor=ALICE)


async def _keeper() -> Workspace:
    return await Workspaces(InMemoryStorage()).keeper("tenant", "ws", actor=RUNNER)


@pytest.mark.parametrize(
    ("actor", "reader"),
    [(ALICE, Reader(person="alice")), (AGENT, NOBODY), (APP, NOBODY), (RUNNER, NOBODY)],
    ids=["person", "agent", "app", "system"],
)
async def test_only_a_person_opens_a_handle_that_reads_what_is_private_to_someone(
    actor: Actor, reader: Reader
) -> None:
    ws = await Workspaces(InMemoryStorage()).open("tenant", "ws", actor=actor)
    assert ws.reader == reader


async def test_a_keepers_handle_reads_everybodys() -> None:
    keeper = await _keeper()
    assert keeper.reader == Reader(everyone=True)
    assert keeper.actor == RUNNER


async def test_a_keepers_handle_is_opened_as_any_other() -> None:
    opened: list[tuple[str, str]] = []
    asked: list[tuple[Actor, str]] = []

    async def on_open(tenant_id: str, workspace_id: str) -> None:
        opened.append((tenant_id, workspace_id))

    async def authorize(_t: str, _w: str | None, actor: Actor, access: Access) -> bool:
        asked.append((actor, access.action))
        return actor != SystemActor(name="refused")

    workspaces = Workspaces(InMemoryStorage(), on_open=on_open, authorize=authorize)
    await workspaces.keeper("tenant", "ws", actor=RUNNER)
    assert (opened, asked) == ([("tenant", "ws")], [(RUNNER, "artifactr:open")])
    with pytest.raises(Forbidden):
        await workspaces.keeper("tenant", "ws", actor=SystemActor(name="refused"))
    with pytest.raises(ValidationFailed):
        await workspaces.keeper("tenant\0", "ws", actor=RUNNER)
    assert opened == [("tenant", "ws")], "a refused open isn't one"


@pytest.mark.parametrize(
    ("actor", "reader"),
    [
        (UserActor(id="alice", name="Alice, renamed"), Reader(person="alice")),
        (BOB, NOBODY),
        (AGENT, NOBODY),
        (APP, NOBODY),
        (RUNNER, NOBODY),
    ],
    ids=["herself", "another person", "her agent", "her app", "system"],
)
async def test_acting_as_another_reads_nothing_private(actor: Actor, reader: Reader) -> None:
    acting = (await _alices()).as_actor(actor)
    assert (acting.actor, acting.reader) == (actor, reader)
    assert (await _keeper()).as_actor(actor).reader == NOBODY, "a keeper's is nobody's to pass on"


async def test_acting_in_a_thread_keeps_the_reader_and_narrows_it() -> None:
    alices, keeper = await _alices(), await _keeper()
    for actor in (AGENT, RUNNER, BOB):
        inside = alices.acting_in(actor, "t1")
        assert (inside.actor, inside.reader) == (actor, Reader("alice", within=frozenset({"t1"})))
        assert keeper.acting_in(actor, "t1").reader == Reader(
            everyone=True, within=frozenset({"t1"})
        )
        assert inside.acting_in(actor, "t2").reader.within == {"t1", "t2"}, "both must be hers"
    assert alices.reader == Reader(person="alice"), "a handle isn't changed by one made from it"


async def test_the_person_an_agent_acts_for_is_as_narrowed_as_it() -> None:
    """A file an agent makes is committed as its person, who may only read what it could."""
    agents = (await _alices()).acting_in(AGENT, "t1")
    assert agents.as_actor(ALICE).reader == Reader("alice", within=frozenset({"t1"}))
    assert agents.as_actor(BOB).reader == Reader(within=frozenset({"t1"}))


async def test_a_person_in_a_keepers_thread_reads_as_they_would_themself() -> None:
    """A turn a keeper took up makes its files as the person it is for, as any turn does."""
    agents = (await _keeper()).acting_in(AGENT, "t1")
    assert agents.reader == Reader(everyone=True, within=frozenset({"t1"}))
    for person in (ALICE, BOB):  # the thread says whether it is theirs
        assert agents.as_actor(person).reader == Reader(person.id, within=frozenset({"t1"}))
    assert agents.as_actor(APP).reader == Reader(within=frozenset({"t1"}))


async def test_no_handle_made_from_one_leaves_its_threads() -> None:
    for opened in (await _alices(), await _keeper(), (await _alices()).as_actor(BOB)):
        inside = opened.acting_in(AGENT, "t1").acting_in(RUNNER, "t2")
        for actor in (ALICE, BOB, AGENT, APP, RUNNER):
            assert inside.as_actor(actor).reader.within == {"t1", "t2"}
            assert inside.acting_in(actor, "t3").reader.within == {"t1", "t2", "t3"}
        assert inside.lend(RUNNER).reader.within == {"t1", "t2"}


async def test_a_handle_of_nobodys_stays_nobodys() -> None:
    nobodys = (await _alices()).as_actor(AGENT)
    for handle in (nobodys.as_actor(ALICE), nobodys.acting_in(ALICE, "t1"), nobodys.lend(RUNNER)):
        assert handle.reader.person is None
        assert not handle.reader.everyone


async def test_what_is_hidden_is_asked_once_of_one_actor_whatever_their_handles_read() -> None:
    asked: list[Actor] = []

    async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        asked.append(actor)
        return Visibility(threads=frozenset({"t9"}))

    keeper = await Workspaces(InMemoryStorage(), hidden=hidden).keeper("tenant", "ws", actor=RUNNER)
    await keeper.threads()
    for thread_id in ("t1", "t2"):
        assert (await keeper.acting_in(RUNNER, thread_id).hidden()).threads == {"t9"}
    assert asked == [RUNNER]
    await keeper.acting_in(BOB, "t1").hidden()
    assert asked == [RUNNER, BOB], "another actor's is their own"


async def test_a_lent_handle_reads_what_its_own_does() -> None:
    alices, keeper = await _alices(), await _keeper()
    assert alices.lend(RUNNER).reader == alices.reader
    assert alices.lend(RUNNER).actor == RUNNER
    assert keeper.lend(RUNNER).reader == keeper.reader
    inside = alices.acting_in(AGENT, "t1")
    assert inside.lend(RUNNER).reader == inside.reader
    with pytest.raises(ValidationFailed):
        alices.lend(SystemActor(name="\0"))
