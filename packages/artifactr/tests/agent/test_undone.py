"""What a thread's agent reads once a compaction, or a change of one, is undone (ADR-0117)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from artifactr.core import (
    AgentActor,
    CommandResult,
    Compaction,
    CompactThread,
    ExternalAgentActor,
    Forbidden,
    NotFound,
    SetFocus,
    Thread,
    ThreadCompacted,
    UndoCompaction,
    new_id,
)
from artifactr.sql import SqlStorage, create_schema
from artifactr.workspace import Access, Workspace, Workspaces
from tests.agent.conftest import ALICE, NEWEST_TWO, say
from tests.agent.test_edited_summaries import (
    BOB,
    CREW,
    GOAL,
    Shared,
    edit,
    held,
    named,
)
from tests.agent.test_shown import LINES, Chat, read_plan
from tests.agent.test_summaries import BEFORE, SUMMARY, compacted, four_turns, user_texts
from tests.artifact_types import Note
from tests.databases import SQL_BACKENDS, empty_database


@pytest.fixture
async def chat(ws: Workspace, thread: Thread) -> Chat:
    return await followed(ws, thread)


async def followed(ws: Workspace, thread: Thread) -> Chat:
    """A chat that follows the plan, so its agent is told of it and of what changes in it."""
    await ws.create(Note(text="\n".join(LINES)), artifact_id="plan")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("plan",)))
    return Chat(ws, thread, [])


async def undo(chat: Chat, to: ThreadCompacted | None = None, **what: Any) -> CommandResult:
    of = what.pop("of", None) or (await held(chat)).compaction_id
    back = what.pop("back", None if to is None else to.compaction_id)
    return await chat.runner.execute(
        chat.ws,
        UndoCompaction(thread_id=chat.thread.id, of=of, to=back),
        command_id=new_id("cmd"),
    )


def why(result: CommandResult) -> str:
    assert result.rejection is not None, "it was taken"
    return str(result.rejection.get("reason", result.rejection["type"]))


async def test_undone_a_request_begins_as_the_ones_before_the_compaction_did(chat: Chat) -> None:
    """A prompt cache that still has that start serves it, though the chat follows a file that was
    told again after the compaction, and changed since."""
    chat.script += [*BEFORE, SUMMARY, "Yes.", "Fine.", "Done.", "Good."]
    await four_turns(chat)
    before = chat.sent[-1]["messages"]
    await chat.compact()  # 6
    await chat.say("And now?")  # 7
    await chat.edit("the crew of 3", "the crew of 5")
    await chat.say("Is it 5?")  # 8
    assert (await undo(chat)).ok
    await chat.say("Anything more?")  # 9
    await chat.say("Last one.")  # 10
    await chat.client.aclose()
    after = chat.sent[8]["messages"]
    assert after[: len(before)] == before
    assert "the crew of 5" in str(after[len(before) :]), "it is told what changed since"
    assert "<conversation-summary>" not in chat.body(9)
    assert chat.extends(10), "and nothing changes after that"


async def test_put_back_a_summary_begins_a_request_as_it_did(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY, "Yes.", "Fine.", "Done.", "Good."]
    await four_turns(chat)
    await chat.compact()  # 6
    first = await held(chat)
    await chat.say("And now?")  # 7
    assert (await edit(chat, takes_out=(named(first, CREW),), adds=("Mine.",))).ok
    await chat.say("Anything more?")  # 8
    assert (await undo(chat)).ok
    await chat.say("And whole?")  # 9
    assert (await undo(chat, first)).ok
    await chat.say("Last one.")  # 10
    await chat.client.aclose()
    before, after = chat.sent[6]["messages"], chat.sent[9]["messages"]
    assert after[: len(before)] == before, "the summary, and the file as it was told under it"
    read = user_texts(chat.sent[9])
    assert GOAL in read[0]
    assert CREW in read[0]
    assert "- Mine." not in chat.body(10)
    assert "And whole?" in chat.body(10), "nothing said since is lost"
    version = await held(chat)
    assert (version.change, version.made_from) == ("undone", first.compaction_id)
    assert (version.lines, version.added) == (first.lines, ())


async def test_compacted_again_after_an_undo_a_thread_has_no_earlier_summary(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY, "Yes.", SUMMARY, "Fine.", "Done."]
    await four_turns(chat)
    await chat.compact()  # 6
    assert (await undo(chat)).ok
    await chat.say("And now?")  # 7
    await chat.compact()  # 8
    await chat.say("Anything more?")  # 9
    await chat.client.aclose()
    first, second = (chat.sent[n]["messages"][-1]["content"] for n in (5, 7))
    assert "the summary among it" not in str(first)
    assert "the summary among it" not in str(second)
    assert chat.extends(8), "the request for it starts as the last one did"
    assert GOAL in user_texts(chat.sent[8])[0]


async def test_a_chat_whose_messages_are_whole_has_no_summary_to_edit(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY]
    await four_turns(chat)
    await chat.compact()
    assert (await undo(chat)).ok
    assert why(await edit(chat, adds=("Mine.",))) == "not_summarized"
    await chat.client.aclose()


async def test_the_size_is_counted_as_a_request_sends_it(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY]
    await four_turns(chat)
    await chat.compact()
    first = await held(chat)
    assert (await undo(chat)).ok
    whole = await held(chat)
    assert (whole.tokens_before, whole.tokens_after) == (first.tokens_after, first.tokens_before)
    assert (await undo(chat, first)).ok
    again = await held(chat)
    assert (again.tokens_before, again.tokens_after) == (first.tokens_before, first.tokens_after)
    await chat.client.aclose()


async def test_an_undo_waits_for_a_running_turn_unless_it_makes_the_thread_shorter(
    chat: Chat,
) -> None:
    """What the turn has read since isn't counted until it ends, so there may be no room."""
    said: list[str] = []

    async def during() -> None:
        said.append(why(await undo(chat)))
        assert (await undo(chat, first)).ok

    chat.script += [*BEFORE, SUMMARY, read_plan(), "Done."]
    await four_turns(chat)
    await chat.compact()
    first = await held(chat)
    assert (await edit(chat, adds=("Mine.",))).ok
    chat.during[7] = during
    await chat.say("And now?")
    assert said == ["busy"]
    assert "- Mine." in chat.body(7)
    assert "- Mine." not in chat.body(8), "the turn reads it from its next request"
    assert (await undo(chat)).ok, "it has ended"
    await chat.client.aclose()


async def test_an_undo_names_the_version_that_was_read_and_one_the_thread_had(
    chat: Chat,
) -> None:
    chat.script += [*BEFORE, SUMMARY]
    assert why(await undo(chat, of="cmp_none")) == "not_in_effect", "it was never compacted"
    await four_turns(chat)
    await chat.compact()
    first = await held(chat)
    assert why(await undo(chat, back=first.compaction_id)) == "already"
    assert why(await undo(chat, back="cmp_none")) == "not_found"
    assert (await edit(chat, adds=("Mine.",))).ok
    assert why(await undo(chat, of=first.compaction_id)) == "not_in_effect"
    log = await chat.ws.read()

    other = await chat.ws.create_thread("Another")
    moved = UndoCompaction(thread_id=other.id, of=first.compaction_id, to=first.compaction_id)
    for ws in (chat.ws, chat.ws.as_actor(BOB)):
        elsewhere = await chat.runner.execute(ws, moved, command_id=f"m{ws.actor}")
        assert why(elsewhere) == "not_in_effect"
    assert [e.event for e in await chat.ws.read()][: len(log)] == [e.event for e in log]
    assert len(compacted(await chat.ws.read())) == 2
    await chat.client.aclose()


async def test_no_thread_is_given_a_version_of_another(chat: Chat) -> None:
    """Whoever reads this thread may not read that one, and its summary is of what is in it."""
    chat.script += [*BEFORE, SUMMARY, *BEFORE, SUMMARY]
    await four_turns(chat)
    await chat.compact()
    first, mine = await held(chat), chat.thread
    chat.thread = await chat.ws.create_thread("Another")
    await four_turns(chat)
    await chat.compact()
    assert why(await undo(chat, first)) == "not_found"
    assert await chat.ws.version(chat.thread.id, first.compaction_id) is None
    assert await chat.ws.version(mine.id, first.compaction_id) is not None
    await chat.client.aclose()


# ─── two people who read different lines ─────────────────────────────────────


async def undoes(shared: Shared, ws: Workspace, to: str | None = None) -> None:
    compaction = (await shared.alice.thread(shared.thread.id)).compaction
    assert compaction is not None
    command = UndoCompaction(thread_id=shared.thread.id, of=compaction.compaction_id, to=to)
    await shared.runner.undo_compaction(ws, command)


async def test_whoever_puts_a_version_back_loses_nothing_of_it_for_the_others() -> None:
    shared = await Shared.compacted(say("Hello, Bob."), say("Back to Alice."), say("Whole."))
    [first] = compacted(await shared.alice.read())
    for_bob = await shared.bob.version(shared.thread.id, first.compaction_id)
    assert for_bob is not None
    assert "salaries" not in str(for_bob), "he reads a version as he reads the one in effect"
    await shared.edit(shared.alice, takes_out=tuple(line.id for line in first.lines))
    await undoes(shared, shared.bob, first.compaction_id)
    assert await shared.lines(shared.alice) == first.lines
    assert compacted(await shared.alice.read())[-1].tokens_after == first.tokens_after, (
        "how long it is goes by the whole of it, not by what he reads"
    )
    await shared.turn(shared.bob, "Hi")
    assert "salaries" not in str(shared.script.requests[-1])
    await shared.turn(shared.alice, "Hi again")
    assert "The salaries are 100" in str(shared.script.requests[-1])

    await undoes(shared, shared.bob)
    await shared.turn(shared.bob, "And whole?")
    assert "Salaries: 100" not in str(shared.script.requests[-1]), (
        "with the messages back, what is hidden from him in them still is"
    )


async def test_no_agent_or_app_undoes_a_compaction_for_its_person() -> None:
    shared = await Shared.compacted()
    for actor in (
        ExternalAgentActor(client_id="app", on_behalf_of=ALICE),
        AgentActor(thread_id=shared.thread.id, on_behalf_of=ALICE),
    ):
        with pytest.raises(Forbidden, match="by a person"):
            await undoes(shared, shared.alice.acting_in(actor, shared.thread.id))


async def test_whoever_may_not_compact_a_chat_may_not_undo_that() -> None:
    asked: list[Access] = []

    async def authorize(_tenant: str, _workspace: str | None, actor: Any, access: Access) -> bool:
        asked.append(access)
        return actor != BOB or access.action != "artifactr:compact_thread"

    shared = await Shared.compacted(may=authorize)
    with pytest.raises(Forbidden):
        await undoes(shared, shared.bob, "cmp_none")
    asked.clear()
    await undoes(shared, shared.alice)
    writes = [each for each in asked if not each.action.startswith("artifactr:read")]
    assert writes
    assert all(
        each == Access(action="artifactr:compact_thread", thread_id=shared.thread.id)
        for each in writes
    ), "it is asked about as a compaction of that chat, and as nothing else"


async def test_a_version_of_a_thread_that_isnt_there_is_missing(ws: Workspace) -> None:
    with pytest.raises(NotFound):
        await ws.version("thr_none", "cmp_none")


# ─── stores ───────────────────────────────────────────────────────────────────


@pytest.fixture(params=SQL_BACKENDS)
async def sql_workspace(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Workspace]:
    async with empty_database(request.param, tmp_path) as database:
        engine = database.engine()
        await create_schema(engine)
        yield await Workspaces(SqlStorage(engine), limits=NEWEST_TWO).open("t", "w", actor=ALICE)


async def test_a_version_is_found_in_sql_however_far_back_and_kept(
    sql_workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("artifactr.workspace.workspace.PAGE", 3)
    ws = sql_workspace
    chat = await followed(ws, await ws.create_thread("Launch"))
    chat.script += [*BEFORE, SUMMARY, "Yes.", "Fine."]
    await four_turns(chat)
    await chat.compact()
    first = await held(chat)
    assert (await edit(chat, takes_out=(named(first, CREW),), adds=("Mine.",))).ok
    await chat.say("And now?")
    assert (await undo(chat)).ok
    whole = (await ws.thread(chat.thread.id)).compaction
    assert whole is not None
    assert whole.whole
    assert (await undo(chat, first)).ok
    kept = (await ws.thread(chat.thread.id)).compaction
    assert kept is not None
    assert await held(chat) == ThreadCompacted(thread_id=chat.thread.id, **kept.model_dump())
    assert (kept.made_from, kept.mark, kept.lines) == (
        first.compaction_id,
        first.compaction_id,
        first.lines,
    )
    assert await ws.version(chat.thread.id, first.compaction_id) == Compaction(
        **first.model_dump(exclude={"type", "thread_id"})
    )
    assert await ws.version(chat.thread.id, "cmp_none") is None
    other = await ws.create_thread("Another")
    assert await ws.version(other.id, first.compaction_id) is None, "it is of the other thread"
    await chat.say("Anything more?")
    await chat.client.aclose()


async def test_an_undo_through_the_workspace_alone_is_refused(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY]
    await four_turns(chat)
    await chat.compact()
    await chat.client.aclose()
    of = (await held(chat)).compaction_id
    for command in (
        UndoCompaction(thread_id=chat.thread.id, of=of),
        CompactThread(thread_id=chat.thread.id),
    ):
        with pytest.raises(Exception, match="through a Runner"):
            await chat.ws.commit(command)
