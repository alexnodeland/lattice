"""What people take out of a summary and add to it, as the agent reads it after (ADR-0117)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from artifactr.agent.compaction import message_tokens, view
from artifactr.agent.session import history_chunks, load_history
from artifactr.core import (
    ADDED_TAG,
    Actor,
    AgentActor,
    CommandResult,
    CompactThread,
    EditSummary,
    ExternalAgentActor,
    Forbidden,
    NotFound,
    SetFocus,
    SummaryLine,
    SummaryUnchanged,
    Thread,
    ThreadCompacted,
    UserActor,
    Visibility,
    acting_for,
)
from artifactr.sql import SqlStorage, create_schema
from artifactr.workspace import Access, InMemoryStorage, Workspace, Workspaces
from tests.agent.conftest import (
    ALICE,
    NEWEST_TWO,
    Gate,
    Script,
    call,
    make_agent,
    make_runner,
    say,
    started,
)
from tests.agent.test_shown import LINES, Chat, read_plan
from tests.agent.test_summaries import BEFORE, SUMMARY, compacted, four_turns, user_texts
from tests.artifact_types import Checklist, Note
from tests.databases import SQL_BACKENDS, empty_database

BOB = UserActor(id="bob", name="Bob")


@pytest.fixture
async def chat(ws: Workspace, thread: Thread) -> Chat:
    await ws.create(Note(text="\n".join(LINES)), artifact_id="plan")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("plan",)))
    return Chat(ws, thread, [])


async def held(chat: Chat) -> ThreadCompacted:
    """The version in effect, as its event has it."""
    return compacted(await chat.ws.read())[-1]


async def edit(chat: Chat, **what: Any) -> CommandResult:
    of = what.pop("of", None) or (await held(chat)).compaction_id
    return await chat.runner.execute(
        chat.ws,
        EditSummary(thread_id=chat.thread.id, of=of, **what),
        command_id=f"e{len(await chat.ws.read())}",
    )


def named(event: ThreadCompacted, text: str) -> str:
    [line] = [line for line in event.lines if line.text == text]
    return line.id


GOAL = "The person wants the plan checked for mistakes"
CREW = "Step 3 has a crew of 3"


async def test_an_edit_changes_one_start_and_the_agent_reads_it_from_then_on(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY, "Yes.", "Fine.", "Done.", "Good."]
    await four_turns(chat)
    await chat.compact()  # 6
    await chat.say("And now?")  # 7
    first = await held(chat)
    done = await edit(
        chat,
        takes_out=(named(first, CREW),),
        adds=("Step 3 has a crew of 5 now.", "Ask Dana before you order anything."),
    )
    assert done.ok, done.rejection
    await chat.say("Anything more?")  # 8
    await chat.say("Last one.")  # 9
    await chat.client.aclose()

    assert chat.starts_afresh(summaries=[6]) == [7, 8], "one changed start for each"
    before, after = (user_texts(chat.sent[n]) for n in (6, 7))
    assert CREW in before[0]
    assert CREW not in after[0]
    assert GOAL in after[0]
    assert after[1] == (
        f"<{ADDED_TAG}>\n"
        "People in this conversation added these to the summary, in their own words. Where one "
        "disagrees with the summary, it is right. They hold unless something later changes them.\n"
        "- Step 3 has a crew of 5 now.\n"
        "- Ask Dana before you order anything.\n"
        f"</{ADDED_TAG}>"
    )
    assert after[2] == before[1], "what people wrote is as it was, after it"
    assert ADDED_TAG not in chat.body(7)
    assert user_texts(chat.sent[8])[:3] == after[:3], "and the same bytes after that"

    version = await held(chat)
    assert (version.change, version.made_from) == ("edited", first.compaction_id)
    assert [line.by for line in version.added] == [ALICE, ALICE]
    assert version.summarizes_to == first.summarizes_to
    [was, now] = compacted(await chat.ws.read())
    assert was == first, "the version before is on the log as it was"
    assert now.compaction_id != was.compaction_id


async def test_what_the_chat_follows_is_not_told_again_for_an_edit(chat: Chat) -> None:
    """The first request after the compaction tells the plan whole; none after the edit does."""
    chat.script += [*BEFORE, SUMMARY, "Yes.", "Fine."]
    await four_turns(chat)
    await chat.compact()
    await chat.say("And now?")
    told = chat.body(7).count("<workspace-state>")
    assert told, "the plan is told again after a compaction"
    assert (await edit(chat, adds=("Mine.",))).ok
    await chat.say("Anything more?")
    await chat.client.aclose()
    assert chat.body(8).count("<workspace-state>") == told


async def test_the_size_is_counted_as_a_request_sends_it(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY]
    await four_turns(chat)
    await chat.compact()
    await chat.client.aclose()
    first = await held(chat)
    assert (await edit(chat, adds=("The budget is 4,000.",))).ok
    longer = await held(chat)
    assert longer.tokens_before == first.tokens_after, "what the compaction left"
    assert longer.tokens_after > longer.tokens_before
    out = tuple(line.id for line in (*longer.lines, *longer.added))
    assert (await edit(chat, takes_out=out)).ok
    emptied = await held(chat)
    assert (emptied.lines, emptied.added) == ((), ())
    assert emptied.tokens_after < first.tokens_after


async def test_an_edit_during_a_run_holds_from_its_next_request(chat: Chat) -> None:
    async def correct() -> None:
        assert (await edit(chat, adds=("Ask Dana first.",))).ok

    chat.script += [*BEFORE, SUMMARY, read_plan(), "Done."]
    await four_turns(chat)
    await chat.compact()
    chat.during[7] = correct
    await chat.say("And now?")
    await chat.client.aclose()
    assert "Ask Dana first." not in chat.body(7)
    assert "Ask Dana first." in chat.body(8)


async def test_a_later_compaction_neither_drops_what_was_added_nor_brings_back_what_wasnt(
    chat: Chat,
) -> None:
    again = 'goal | The person asks it to look again | "Look again."'
    chat.script += [*BEFORE, SUMMARY, "Yes.", "Fine.", "Done.", again, "Ok."]
    await four_turns(chat)
    await chat.compact()  # 6
    first = await held(chat)
    assert (await edit(chat, takes_out=(named(first, CREW),), adds=("Mine.",))).ok
    for words in ("And now?", "Anything more?", "Last one."):  # 7, 8, 9
        await chat.say(words)
    await chat.compact()  # 10
    await chat.say("After it.")
    await chat.client.aclose()
    assert chat.extends(10), "the request for it starts as the last one did"
    read = user_texts(chat.sent[10])
    assert GOAL in read[0]
    assert "The person asks it to look again" in read[0]
    assert CREW not in read[0]
    assert "- Mine." in read[1]
    latest = await held(chat)
    assert (latest.change, latest.made_from) == (None, None)
    kept = (await chat.ws.thread(chat.thread.id)).compaction
    history = await load_history(chat.ws, chat.thread.id)
    before = history[: -len((await history_chunks(chat.ws, chat.thread.id))[-1])]
    assert latest.tokens_after == message_tokens(view(before, kept, search=True)), (
        "what was added counts, and the line that says it can be looked up"
    )


async def test_a_version_someone_else_replaced_is_not_edited(chat: Chat) -> None:
    chat.script += [*BEFORE, SUMMARY]
    await four_turns(chat)
    await chat.compact()
    await chat.client.aclose()
    first = await held(chat)
    assert (await edit(chat, adds=("Mine.",))).ok
    late = await edit(chat, of=first.compaction_id, adds=("Also mine.",))
    assert late.rejection is not None
    assert late.rejection["reason"] == "not_in_effect"
    assert len(compacted(await chat.ws.read())) == 2


async def test_a_chat_that_was_never_compacted_has_no_summary_to_edit(chat: Chat) -> None:
    chat.script += ["Hello."]
    await chat.say("Hi.")
    await chat.client.aclose()
    none = await edit(chat, of="cmp_none", adds=("Mine.",))
    assert none.rejection is not None
    assert none.rejection["reason"] == "not_summarized"


# ─── two people who read different lines ─────────────────────────────────────

PAY = "\n".join(
    [
        'goal | Alice wants to know that Bob earns 100 | "Is it all there?"',
        'facts | The salaries are 100 | "Salaries: 100"',
    ]
)
"""Two lines by a model that had read what is hidden from Bob, and the second is of it."""


class Shared:
    """A chat of Alice's and Bob's, compacted for Alice, with a file that is hidden from Bob."""

    def __init__(self, alice: Workspace, bob: Workspace, thread: Thread, script: Script) -> None:
        self.alice, self.bob, self.thread, self.script = alice, bob, thread, script
        self.runner = make_runner(make_agent(script, ask=True), Gate())

    @classmethod
    async def compacted(cls, *more: Any, may: Any = None) -> "Shared":
        async def hidden(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
            person = acting_for(actor) or actor
            return Visibility(artifacts=frozenset({"n2"}) if person == BOB else frozenset())

        workspaces = Workspaces(
            InMemoryStorage(),
            types=[Note, Checklist],
            hidden=hidden,
            limits=NEWEST_TWO,
            authorize=may,
        )
        alice = await workspaces.open("tenant", "ws", actor=ALICE)
        bob = await workspaces.open("tenant", "ws", actor=BOB)
        thread = await alice.create_thread("Launch")
        await alice.create(Note(text="Salaries: 100"), artifact_id="n2")
        script = Script(
            call("read_artifact", "c1", artifact_id="n2"),
            *(say(words) for words in ("Read.", "Two.", "Three.", "Four.", PAY)),
            *more,
        )
        shared = cls(alice, bob, thread, script)
        for words in ("Is it all there?", "Is it right?", "Sure about it?", "Quite sure?"):
            await shared.turn(alice, words)
        done = await shared.runner.execute(
            alice, CompactThread(thread_id=thread.id), command_id="c"
        )
        assert done.ok, done.rejection
        return shared

    async def turn(self, ws: Workspace, words: str) -> None:
        await started(await self.runner.send(ws, self.thread.id, words)).wait()

    async def lines(self, ws: Workspace) -> tuple[SummaryLine, ...]:
        compaction = (await ws.thread(self.thread.id)).compaction
        assert compaction is not None
        return compaction.lines

    async def edit(self, ws: Workspace, **what: Any) -> None:
        compaction = (await self.alice.thread(self.thread.id)).compaction
        assert compaction is not None
        of = what.pop("of", compaction.compaction_id)
        await self.runner.edit_summary(ws, EditSummary(thread_id=self.thread.id, of=of, **what))


async def test_what_is_hidden_from_whoever_edits_stays_for_the_others() -> None:
    shared = await Shared.compacted(say("Hello, Bob."), say("Back to Alice."))
    goal, pay = (line for line in await shared.lines(shared.alice) if line.text)
    assert [line.id for line in await shared.lines(shared.bob) if line.section == "goal"] == [
        goal.id
    ], "he reads its quote alone"
    with pytest.raises(NotFound) as hidden:
        await shared.edit(shared.bob, takes_out=(pay.id,))
    with pytest.raises(NotFound) as missing:
        await shared.edit(shared.bob, takes_out=("ln_x",))
    assert str(hidden.value).replace(pay.id, "ln_x") == str(missing.value), "it isn't told apart"
    for gone in (pay.id, goal.id, "ln_x"):
        with pytest.raises(SummaryUnchanged) as stale:
            await shared.edit(shared.bob, of="cmp_before", takes_out=(gone,))
        assert stale.value.reason == "not_in_effect", "of another version, all are alike"
    with pytest.raises(Exception, match="only part of that line") as partly:
        await shared.edit(shared.bob, takes_out=(goal.id,))
    assert getattr(partly.value, "reason", None) == "withheld"

    [whole] = compacted(await shared.alice.read())
    await shared.edit(shared.bob, adds=("Bob is away on Monday.",))
    assert compacted(await shared.bob.read())[-1].tokens_before == whole.tokens_after, (
        "how long it is goes by the whole of it, not by what he reads"
    )
    assert [line.text for line in await shared.lines(shared.alice) if line.text] == [
        goal.text,
        pay.text,
    ], "an edit by someone who can't read them leaves them as they were"
    await shared.turn(shared.bob, "Hi")
    for_bob = str(shared.script.requests[-1])
    assert "Bob is away on Monday." in for_bob
    assert "salaries" not in for_bob
    await shared.turn(shared.alice, "Hi again")
    for_alice = str(shared.script.requests[-1])
    assert "Bob is away on Monday." in for_alice, "everyone in the chat reads it"
    assert "The salaries are 100" in for_alice

    await shared.edit(shared.alice, takes_out=(pay.id, goal.id))
    assert not [line for line in await shared.lines(shared.alice) if line.text]


async def test_no_agent_or_app_edits_a_summary_for_its_person() -> None:
    shared = await Shared.compacted()
    for actor in (
        ExternalAgentActor(client_id="app", on_behalf_of=ALICE),
        AgentActor(thread_id=shared.thread.id, on_behalf_of=ALICE),
    ):
        with pytest.raises(Forbidden, match="by a person"):
            await shared.edit(shared.alice.acting_in(actor, shared.thread.id), adds=("Mine.",))


async def test_whoever_may_not_compact_a_chat_may_not_edit_its_summary() -> None:
    asked: list[Access] = []

    async def authorize(_tenant: str, _workspace: str | None, actor: Actor, access: Access) -> bool:
        asked.append(access)
        return actor != BOB or access.action != "artifactr:compact_thread"

    shared = await Shared.compacted(may=authorize)
    with pytest.raises(Forbidden):
        await shared.edit(shared.bob, adds=("Mine.",))
    asked.clear()
    await shared.edit(shared.alice, adds=("Mine.",))
    writes = [each for each in asked if not each.action.startswith("artifactr:read")]
    assert writes
    assert all(
        each == Access(action="artifactr:compact_thread", thread_id=shared.thread.id)
        for each in writes
    ), "it is asked about as a compaction of that chat, and as nothing else"


# ─── stores ───────────────────────────────────────────────────────────────────


@pytest.fixture(params=SQL_BACKENDS)
async def sql_workspace(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Workspace]:
    async with empty_database(request.param, tmp_path) as database:
        engine = database.engine()
        await create_schema(engine)
        yield await Workspaces(SqlStorage(engine), limits=NEWEST_TWO).open("t", "w", actor=ALICE)


async def test_an_edited_summary_is_kept_in_sql_and_read_back(sql_workspace: Workspace) -> None:
    ws = sql_workspace
    thread = await ws.create_thread("Launch")
    await ws.create(Note(text="\n".join(LINES)), artifact_id="plan")
    await ws.commit(SetFocus(thread_id=thread.id, artifact_ids=("plan",)))
    chat = Chat(ws, thread, [*BEFORE, SUMMARY, "Yes."])
    await four_turns(chat)
    await chat.compact()
    first = await held(chat)
    assert (await edit(chat, takes_out=(named(first, CREW),), adds=("Mine.",))).ok
    version = await held(chat)
    kept = (await ws.thread(thread.id)).compaction
    assert kept is not None
    assert version == ThreadCompacted(thread_id=thread.id, **kept.model_dump())
    assert (kept.made_from, kept.mark) == (first.compaction_id, first.compaction_id)
    assert [(line.text, line.by) for line in kept.added] == [("Mine.", ALICE)]
    await chat.say("And now?")
    await chat.client.aclose()
    assert "- Mine." in chat.body(7)
