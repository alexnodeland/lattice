"""A thread's compaction as core decides it: the cut is given, and only ever moves later."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from artifactr.core import (
    RACED,
    Carried,
    Compaction,
    CompactThread,
    Cut,
    DroppedLine,
    Envelope,
    InvalidState,
    NotFound,
    Recorded,
    State,
    StepUsage,
    SummaryLine,
    Thread,
    ThreadCompacted,
    UserActor,
    commit,
    needs,
    new_compaction_id,
)

ALICE = UserActor(id="alice")
AT = datetime(2026, 12, 24, 9, 30, tzinfo=UTC)


def _cut(at: datetime = AT, *, after: str | None = None) -> Cut:
    return Cut(in_effect=after, clears_to=at, tokens_before=9000, tokens_after=1200)


def _state(thread: Thread | None) -> State:
    return State(threads={"t1": thread})


def test_a_compaction_is_recorded_on_the_thread_and_in_the_log() -> None:
    command = CompactThread(thread_id="t1", note="keep the budget")
    result = commit(command, _state(Thread(id="t1")), actor=ALICE, cut=_cut())
    assert result.outcome == Recorded()
    [event] = result.events
    assert event == ThreadCompacted(
        thread_id="t1",
        compaction_id=command.compaction_id,
        clears_to=AT,
        form=1,
        tokens_before=9000,
        tokens_after=1200,
        note="keep the budget",
    )
    [thread] = result.threads
    assert thread.compaction == Compaction(
        compaction_id=command.compaction_id,
        clears_to=AT,
        tokens_before=9000,
        tokens_after=1200,
        note="keep the budget",
    )


def test_a_command_needs_its_thread() -> None:
    command = CompactThread(thread_id="t1")
    assert needs(command, actor=ALICE).threads == {"t1"}
    with pytest.raises(NotFound):
        commit(command, _state(None), actor=ALICE, cut=_cut())


def test_a_command_without_a_cut_is_refused() -> None:
    with pytest.raises(InvalidState, match="through a Runner"):
        commit(CompactThread(thread_id="t1"), _state(Thread(id="t1")), actor=ALICE)


def test_a_second_compaction_replaces_the_first_and_must_reach_later() -> None:
    first = commit(
        CompactThread(thread_id="t1"), _state(Thread(id="t1")), actor=ALICE, cut=_cut()
    ).threads[0]
    assert first.compaction is not None
    was = first.compaction.compaction_id
    later = _cut(AT + timedelta(seconds=1), after=was)
    second = commit(CompactThread(thread_id="t1"), _state(first), actor=ALICE, cut=later)
    assert second.threads[0].compaction is not None
    assert second.threads[0].compaction.clears_to == later.clears_to
    for stale in (_cut(after=was), _cut(AT - timedelta(seconds=1), after=was)):
        with pytest.raises(InvalidState, match="nothing is left to clear"):
            commit(CompactThread(thread_id="t1"), _state(first), actor=ALICE, cut=stale)


def test_a_cut_is_a_moment_in_time_with_its_zone() -> None:
    with pytest.raises(ValidationError):
        Cut(clears_to=datetime(2026, 12, 24, 9, 30), tokens_before=1, tokens_after=1)
    with pytest.raises(ValidationError):
        Cut(clears_to=AT, tokens_before=-1, tokens_after=1)


def test_a_compaction_has_an_id_of_its_own_and_the_event_reads_back() -> None:
    assert new_compaction_id().startswith("cmp_")
    assert (
        CompactThread(thread_id="t1").compaction_id != CompactThread(thread_id="t1").compaction_id
    )
    event = ThreadCompacted(
        thread_id="t1", compaction_id="cmp_1", clears_to=AT, tokens_before=2, tokens_after=1
    )
    envelope = Envelope(
        seq=1, id="e1", ts=AT, workspace_id="w", thread_id="t1", actor=ALICE, event=event
    )
    again = Envelope.model_validate_json(envelope.model_dump_json())
    assert again.event == event
    assert again.event.type == "thread_compacted"
    assert event.form == 1


def test_a_thread_from_before_compaction_has_none() -> None:
    assert Thread.model_validate({"id": "t1", "title": "Old", "mode": "edit"}).compaction is None


# ─── a summary, committed with the clearing (ADR-0112) ───────────────────────


def _line(text: str, section: str = "goal") -> SummaryLine:
    assert section == "goal" or section == "facts"
    return SummaryLine(section=section, text=text, quote="the quote of it", origin="person")


def _summary_cut(*lines: SummaryLine, after: str | None = None, to: str | None = "run-9") -> Cut:
    return Cut(
        in_effect=after,
        clears_to=None,
        tokens_before=900,
        tokens_after=100,
        summarizes_to=to,
        lines=lines,
        carries=(Carried(kind="proposal", id="prp_1", artifacts=("a1",)),),
        dropped=(DroppedLine(text="a made-up one", reason="its quote is in no message"),),
        model="local",
        usage=StepUsage(model="local", input_tokens=500, output_tokens=40),
    )


def test_a_summary_and_the_clearing_are_one_event_and_the_thread_holds_both() -> None:
    cut = _summary_cut(_line("Ship on Friday")).model_copy(update={"clears_to": AT})
    result = commit(CompactThread(thread_id="t1"), _state(Thread(id="t1")), actor=ALICE, cut=cut)
    [event] = result.events
    assert isinstance(event, ThreadCompacted)
    held = result.threads[0].compaction
    assert held is not None
    assert (event.clears_to, event.summarizes_to, event.lines) == (AT, "run-9", held.lines)
    assert (event.carries, event.dropped, event.model) == (cut.carries, cut.dropped, "local")
    assert event.usage == cut.usage
    [line], [kept] = cut.lines, held.lines
    assert kept == line.model_copy(update={"id": kept.id, "written_in": held.compaction_id})
    assert kept.id
    assert held.summarizes_to == "run-9"


def test_a_summary_with_nothing_to_clear_clears_nothing() -> None:
    result = commit(
        CompactThread(thread_id="t1"),
        _state(Thread(id="t1")),
        actor=ALICE,
        cut=_summary_cut(_line("Ship on Friday")),
    )
    held = result.threads[0].compaction
    assert held is not None
    assert held.clears_to == datetime(1970, 1, 1, tzinfo=UTC), "no result is as old"


def test_a_second_summary_keeps_the_first_ones_lines_as_they_are_and_adds_its_own() -> None:
    first = commit(
        CompactThread(thread_id="t1"),
        _state(Thread(id="t1")),
        actor=ALICE,
        cut=_summary_cut(_line("Ship on Friday"), to="run-4"),
    ).threads[0]
    assert first.compaction is not None
    second = (
        commit(
            CompactThread(thread_id="t1"),
            _state(first),
            actor=ALICE,
            cut=_summary_cut(
                _line("Ship on Monday"),
                _line("The budget is 100", "facts"),
                after=first.compaction.compaction_id,
            ),
        )
        .threads[0]
        .compaction
    )
    assert second is not None
    assert [line.text for line in second.lines] == [
        "Ship on Friday",
        "Ship on Monday",
        "The budget is 100",
    ], "the earlier lines first and unchanged, so the later win"
    assert second.summarizes_to == "run-9"


def test_clearing_alone_keeps_the_summary_in_effect() -> None:
    first = commit(
        CompactThread(thread_id="t1"),
        _state(Thread(id="t1")),
        actor=ALICE,
        cut=_summary_cut(_line("Ship on Friday"), to="run-4"),
    ).threads[0]
    assert first.compaction is not None
    later = _cut(AT, after=first.compaction.compaction_id)
    second = commit(CompactThread(thread_id="t1"), _state(first), actor=ALICE, cut=later)
    held = second.threads[0].compaction
    assert held is not None
    assert held.summarizes_to == "run-4"
    assert [line.text for line in held.lines] == ["Ship on Friday"]
    assert held.clears_to == AT


def test_a_cut_worked_out_under_another_compaction_is_refused() -> None:
    first = commit(
        CompactThread(thread_id="t1"), _state(Thread(id="t1")), actor=ALICE, cut=_cut()
    ).threads[0]
    assert first.compaction is not None
    for stale in (_cut(AT + timedelta(seconds=1)), _cut(after="cmp_elsewhere")):
        with pytest.raises(InvalidState, match="another compaction took effect"):
            commit(CompactThread(thread_id="t1"), _state(first), actor=ALICE, cut=stale)
    with pytest.raises(InvalidState, match="another compaction took effect"):
        commit(
            CompactThread(thread_id="t1"),
            _state(Thread(id="t1")),
            actor=ALICE,
            cut=_cut(after="cmp_that_was_undone"),
        )
    assert "another compaction" in RACED


def test_a_cut_that_clears_nothing_and_summarizes_nothing_is_refused() -> None:
    empty = Cut(tokens_before=1, tokens_after=1)
    with pytest.raises(InvalidState, match="no tool results older"):
        commit(CompactThread(thread_id="t1"), _state(Thread(id="t1")), actor=ALICE, cut=empty)
    first = commit(
        CompactThread(thread_id="t1"), _state(Thread(id="t1")), actor=ALICE, cut=_cut()
    ).threads[0]
    assert first.compaction is not None
    with pytest.raises(InvalidState, match="nothing is left to clear"):
        commit(
            CompactThread(thread_id="t1"),
            _state(first),
            actor=ALICE,
            cut=Cut(in_effect=first.compaction.compaction_id, tokens_before=1, tokens_after=1),
        )
