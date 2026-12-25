"""A thread's compaction as core decides it: the cut is given, and only ever moves later."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from artifactr.core import (
    Compaction,
    CompactThread,
    Cut,
    Envelope,
    InvalidState,
    NotFound,
    Recorded,
    State,
    Thread,
    ThreadCompacted,
    UserActor,
    commit,
    needs,
    new_compaction_id,
)

ALICE = UserActor(id="alice")
AT = datetime(2026, 12, 24, 9, 30, tzinfo=UTC)


def _cut(at: datetime = AT) -> Cut:
    return Cut(clears_to=at, tokens_before=9000, tokens_after=1200)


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
    later = _cut(AT + timedelta(seconds=1))
    second = commit(CompactThread(thread_id="t1"), _state(first), actor=ALICE, cut=later)
    assert second.threads[0].compaction is not None
    assert second.threads[0].compaction.clears_to == later.clears_to
    for stale in (_cut(), _cut(AT - timedelta(seconds=1))):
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
