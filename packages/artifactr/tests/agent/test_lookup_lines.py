"""A line that rests on a lookup of the chat is marked, not tied to every artifact (ADR-0121).

A lookup may be of anything in the chat, so a line the model wrote after reading one counts as
tied to anything hidden from its reader, and stores no list of artifacts: a thousand artifacts
make no bigger an event than none.
"""

import pytest

from artifactr.agent import Runner
from artifactr.agent.compaction import summary_text
from artifactr.core import (
    Actor,
    CompactThread,
    EditSummary,
    SummaryUnchanged,
    Thread,
    UserActor,
    Visibility,
    acting_for,
)
from artifactr.workspace import InMemoryStorage, Workspace, Workspaces
from tests.agent.conftest import ALICE, Gate, Script, call, make_agent, make_runner, say, started
from tests.artifact_types import Note

BOB = UserActor(id="bob", name="Bob")
PAD = " filler" * 900
FACTS = "\n".join(
    f'fact | Crane {i} was asked about | "is the crane number {i} there?"' for i in range(4)
)


async def _compacted(
    artifacts: int,
    *,
    lookup: bool,
    hidden_from_bob: int = 1,
    by_bob: bool = False,
    again: bool = False,
) -> tuple[Workspace, Workspace, Thread, Runner[Gate]]:
    hidden = frozenset(f"art_{i:026d}" for i in range(hidden_from_bob))

    async def hides(_tenant: str, _workspace: str, actor: Actor) -> Visibility:
        who = acting_for(actor) or actor
        return Visibility(artifacts=hidden if who == BOB else frozenset())

    workspaces = Workspaces(InMemoryStorage(), types=[Note], hidden=hides)
    alice = await workspaces.open("t", "w", actor=ALICE)
    bob = await workspaces.open("t", "w", actor=BOB)
    for i in range(artifacts):
        await alice.create(Note(text=f"v{i}"), artifact_id=f"art_{i:026d}")
    thread = await alice.create_thread("x")
    script = Script(*[say(f"Reply number {i}, which is long enough.") for i in range(4)], say("."))
    runner = make_runner(make_agent(script), Gate())
    for _ in range(4):
        text = "Tell me about the crane survey today." + PAD
        await started(await runner.send(alice, thread.id, text)).wait()
        await runner.drain()
    assert (await runner.execute(alice, CompactThread(thread_id=thread.id), command_id="c")).ok
    if lookup:
        script.steps.append(call("search_conversation", "s1", query="crane"))
    script.steps += [say(f"Later reply {i}, which is long enough.") for i in range(4)]
    for i in range(4):
        text = f"Question {i}: is the crane number {i} there?" + PAD
        await started(await runner.send(alice, thread.id, text)).wait()
        await runner.drain()
    script.steps.append(say(FACTS))
    who = bob if by_bob else alice
    assert (await runner.execute(who, CompactThread(thread_id=thread.id), command_id="d")).ok
    if again:
        script.steps += [say(f"Last reply {i}, which is long enough.") for i in range(4)]
        for i in range(4):
            text = f"Another {i}: is the crane number {i + 10} there?" + PAD
            await started(await runner.send(alice, thread.id, text)).wait()
            await runner.drain()
        script.steps.append(say(FACTS.replace("number {i}", "number 1")))
        script.steps[-1] = say(
            "\n".join(
                f'fact | Crane {i + 10} was asked about | "is the crane number {i + 10} there?"'
                for i in range(4)
            )
        )
        assert (await runner.execute(who, CompactThread(thread_id=thread.id), command_id="e")).ok
    return alice, bob, thread, runner


async def _size(alice: Workspace, thread_id: str) -> int:
    log = await alice.read(threads=[thread_id])
    return len([e for e in log if e.event.type == "thread_compacted"][-1].model_dump_json())


async def test_a_thousand_artifacts_make_no_bigger_an_event_for_a_line_on_a_lookup() -> None:
    few, _, few_thread, _ = await _compacted(3, lookup=True)
    small = await _size(few, few_thread.id)
    large_alice, _, large_thread, _ = await _compacted(1000, lookup=True)
    assert await _size(large_alice, large_thread.id) < small + 400
    compaction = (await large_alice.thread(large_thread.id)).compaction
    assert compaction is not None
    assert [len(line.read) for line in compaction.lines] == [0] * len(compaction.lines)
    assert compaction.left_out == (), "a lookup is nobody's reading of an artifact"
    assert any(line.looked_up for line in compaction.lines)
    assert all(line.looked_up for line in compaction.lines if line.section == "facts")


async def test_a_line_resting_on_no_lookup_is_not_marked() -> None:
    alice, _, thread, _ = await _compacted(3, lookup=False)
    compaction = (await alice.thread(thread.id)).compaction
    assert compaction is not None
    assert not any(line.looked_up for line in (*compaction.lines, *compaction.dropped))


async def test_a_reader_with_something_hidden_reads_the_quote_of_such_a_line_alone() -> None:
    alice, bob, thread, _ = await _compacted(3, lookup=True)
    mine = (await alice.thread(thread.id)).compaction
    his = (await bob.thread(thread.id)).compaction
    assert mine is not None
    assert his is not None
    facts = [line for line in his.lines if line.section == "facts"]
    assert facts
    assert [line.text for line in facts] == [""] * len(facts)
    assert [line.quote for line in facts] == [
        line.quote for line in mine.lines if line.section == "facts"
    ]
    assert "was asked about" not in summary_text(his)
    version = await bob.version(thread.id, his.compaction_id)
    assert version is not None
    assert all(line.text == "" for line in version.lines if line.section == "facts")
    assert all(line.text == "" for line in his.dropped)


async def test_a_reader_with_nothing_hidden_reads_it_whole_and_may_take_it_out() -> None:
    alice, _, thread, runner = await _compacted(3, lookup=True, hidden_from_bob=0)
    mine = (await alice.thread(thread.id)).compaction
    assert mine is not None
    assert "was asked about" in summary_text(mine)
    line = next(line for line in mine.lines if line.section == "facts")
    edit = EditSummary(thread_id=thread.id, of=mine.compaction_id, takes_out=(line.id,))
    assert (await runner.edit_summary(alice, edit)) is not None


async def test_a_reader_with_something_hidden_cannot_take_out_such_a_line() -> None:
    _, bob, thread, runner = await _compacted(3, lookup=True)
    his = (await bob.thread(thread.id)).compaction
    assert his is not None
    line = next(line for line in his.lines if line.section == "facts")
    edit = EditSummary(thread_id=thread.id, of=his.compaction_id, takes_out=(line.id,))
    with pytest.raises(SummaryUnchanged):
        await runner.edit_summary(bob, edit)


async def test_a_lookup_names_no_artifact_as_left_out_that_nobody_read() -> None:
    alice, _, thread, _ = await _compacted(50, lookup=True, hidden_from_bob=40, by_bob=True)
    compaction = (await alice.thread(thread.id)).compaction
    assert compaction is not None
    assert compaction.left_out == ()
    assert compaction.lines


async def test_what_a_reader_with_something_hidden_was_never_sent_of_a_lookup_marks_nothing() -> (
    None
):
    """Bob's request held no lookup, so his lines, and the next summary's, are his to read."""
    alice, bob, thread, _ = await _compacted(3, lookup=True, by_bob=True, again=True)
    for reader in (alice, bob):
        compaction = (await reader.thread(thread.id)).compaction
        assert compaction is not None
        facts = [line for line in compaction.lines if line.section == "facts"]
        assert len(facts) == 4
        assert not any(line.looked_up for line in (*compaction.lines, *compaction.dropped))
        assert all(line.text for line in facts)


async def test_a_summary_after_a_marked_line_with_its_words_is_marked_too() -> None:
    alice, bob, thread, _ = await _compacted(3, lookup=True, again=True)
    mine = (await alice.thread(thread.id)).compaction
    assert mine is not None
    facts = [line for line in mine.lines if line.section == "facts"]
    assert len(facts) == 4
    assert all(line.looked_up for line in facts), "it was written from a marked line's words"
    his = (await bob.thread(thread.id)).compaction
    assert his is not None
    assert [line.text for line in his.lines if line.section == "facts"] == [""] * 4
