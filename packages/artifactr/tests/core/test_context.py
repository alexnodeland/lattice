"""A thread's fullness: what its last request really used, and an estimate of what came after."""

from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Literal

import pytest

from artifactr.core import (
    AutomaticCompaction,
    CompactionDue,
    Envelope,
    KnownEvent,
    MessagePosted,
    RunEnded,
    RunPaused,
    RunStarted,
    RunUsage,
    SettingValues,
    StepUsage,
    ThreadCompacted,
    ThreadContext,
    ThreadSettings,
    ThreadUsage,
    TooFull,
    UserActor,
    compaction_due,
    full_for,
    limits_in_effect,
    takes_more,
    thread_context,
    thread_usage,
    would_compact,
)
from artifactr.core.events import DeferredRequest
from lattice_core.context import UNKNOWN_WINDOW, ContextWindow, estimate_tokens

ALICE = UserActor(id="alice", name="Alice")
WINDOW = ContextWindow(tokens=10_000, source="operator")


def log(*events: KnownEvent, every: float = 1.0) -> list[Envelope]:
    """A thread's log, with so many seconds between its events."""
    seq = count(1)
    return [
        Envelope(
            seq=next(seq),
            id="e",
            ts=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=n * every),
            workspace_id="w",
            thread_id="t1",
            actor=ALICE,
            event=event,
        )
        for n, event in enumerate(events)
    ]


def said(text: str) -> MessagePosted:
    return MessagePosted(thread_id="t1", message_id="m", content=text)


def started(run_id: str = "r1", model: str | None = None) -> RunStarted:
    return RunStarted(run_id=run_id, thread_id="t1", model=model)


def step(input_tokens: int, output_tokens: int, *, duration: int | None = 10) -> StepUsage:
    return StepUsage(
        model="local", input_tokens=input_tokens, output_tokens=output_tokens, duration_ms=duration
    )


def ended(
    *steps: StepUsage,
    run_id: str = "r1",
    status: Literal["completed", "stopped", "failed"] = "completed",
    reason: str | None = None,
) -> RunEnded:
    usage = RunUsage(requests=len(steps), steps=steps)
    return RunEnded(run_id=run_id, thread_id="t1", status=status, usage=usage, reason=reason)


def test_a_thread_no_request_has_measured_has_only_an_estimate_of_what_was_said() -> None:
    assert thread_usage([]) == ThreadUsage()
    usage = thread_usage(log(said("Hello there"), said("Another message")))
    assert usage.measured_tokens is None
    assert usage.estimated_tokens == estimate_tokens("Hello there", "Another message")


def test_the_last_request_is_measured_and_only_what_came_after_is_estimated() -> None:
    events = log(
        said("first question " * 50),
        started("r1", model="local"),
        ended(step(900, 100), step(1_200, 80)),
        said("a short follow-up"),
    )
    usage = thread_usage(events)
    assert usage.measured_tokens == 1_280, "the last request's prompt and its answer"
    assert usage.measured_model == "local"
    assert usage.run_id == "r1"
    assert usage.estimated_tokens == estimate_tokens("a short follow-up")


def test_a_later_run_replaces_an_earlier_one_and_what_was_said_before_it_is_counted_in_it() -> None:
    events = log(
        said("one"),
        started("r1"),
        ended(step(100, 10), run_id="r1"),
        said("two"),
        started("r2", model="fast"),
        ended(step(300, 20), run_id="r2"),
    )
    usage = thread_usage(events)
    assert (usage.measured_tokens, usage.measured_model, usage.run_id) == (320, "fast", "r2")
    assert usage.estimated_tokens == 0


def test_what_the_model_spent_reasoning_is_not_carried_into_the_next_request() -> None:
    thinking = StepUsage(
        model="o", input_tokens=1_000, output_tokens=300, reasoning_tokens=250, duration_ms=9
    )
    assert thread_usage(log(started(), ended(thinking))).measured_tokens == 1_050
    overcounted = StepUsage(input_tokens=10, output_tokens=5, reasoning_tokens=9, duration_ms=1)
    assert thread_usage(log(started(), ended(overcounted))).measured_tokens == 10, "never below"


def test_a_paused_runs_last_request_measures_the_thread() -> None:
    request = DeferredRequest(tool_call_id="c1", tool_name="ask_user", kind="question", args={})
    paused = RunPaused(
        run_id="r1", thread_id="t1", requests=(request,), usage=RunUsage(steps=(step(500, 5),))
    )
    usage = thread_usage(log(started("r1"), paused, said("the answer")))
    assert usage.measured_tokens == 505
    assert usage.estimated_tokens == estimate_tokens("the answer")


def test_the_extra_step_of_a_stopped_run_is_no_request() -> None:
    leftover = StepUsage(input_tokens=7_000, output_tokens=7_000)
    events = log(started(), ended(step(400, 40), leftover, status="stopped"))
    assert thread_usage(events).measured_tokens == 440


def test_runs_recorded_without_steps_or_usage_measure_nothing() -> None:
    old = RunEnded(run_id="r1", thread_id="t1", status="completed", usage=RunUsage(input_tokens=9))
    nothing = RunEnded(run_id="r2", thread_id="t1", status="failed")
    stopped_early = ended(StepUsage(input_tokens=5), status="stopped")
    usage = thread_usage(log(said("hi"), started("r1"), old, started("r2"), nothing, stopped_early))
    assert usage.measured_tokens is None
    assert usage.estimated_tokens == estimate_tokens("hi"), "nothing measured, so all is estimated"


def test_a_run_whose_start_was_not_seen_asked_for_the_agents_own_model() -> None:
    assert thread_usage(log(ended(step(10, 1)))).measured_model is None


def test_the_fill_of_a_chat_the_model_can_answer_is_measured_and_a_fraction() -> None:
    usage = ThreadUsage(measured_tokens=3_000, measured_model="local", estimated_tokens=1_000)
    context = thread_context(usage, model="local", window=WINDOW)
    assert (context.model, context.measured_model) == ("local", "local")
    assert context.fill.basis == "measured"
    assert (context.fill.used_tokens, context.fill.fraction) == (4_000, 0.4)


def test_a_chat_with_no_request_is_not_measured_and_has_no_fraction() -> None:
    context = thread_context(ThreadUsage(estimated_tokens=30), model=None, window=WINDOW)
    assert context.fill.basis == "not_measured"
    assert (context.fill.used_tokens, context.fill.fraction) == (None, None)
    assert context.fill.estimated_tokens == 30


def test_a_chat_whose_model_changed_says_its_count_is_another_models() -> None:
    usage = ThreadUsage(measured_tokens=3_000, measured_model="local", estimated_tokens=0)
    context = thread_context(usage, model="claude", window=WINDOW)
    assert context.fill.basis == "other_model"
    assert (context.model, context.measured_model) == ("claude", "local")
    assert context.fill.fraction == 0.3


def test_the_agents_own_model_is_a_model_of_its_own_to_compare() -> None:
    usage = ThreadUsage(measured_tokens=100, measured_model=None)
    assert thread_context(usage, model=None, window=WINDOW).fill.basis == "measured"
    assert thread_context(usage, model="x", window=WINDOW).fill.basis == "other_model"


@pytest.mark.parametrize(
    ("measured", "asked", "basis"),
    [
        (None, "own", "measured"),
        ("own", None, "measured"),
        ("own", "own", "measured"),
        (None, "x", "other_model"),
        ("x", None, "other_model"),
    ],
)
def test_the_agents_own_model_is_the_same_by_its_name(
    measured: str | None, asked: str | None, basis: str
) -> None:
    usage = ThreadUsage(measured_tokens=10, measured_model=measured)
    context = thread_context(usage, model=asked, window=WINDOW, own_model="own")
    assert context.fill.basis == basis


def test_a_model_of_unknown_size_gives_tokens_and_no_fraction() -> None:
    usage = ThreadUsage(measured_tokens=12_000, measured_model="mystery")
    context = thread_context(usage, model="mystery", window=UNKNOWN_WINDOW)
    assert context.fill.used_tokens == 12_000
    assert context.fill.fraction is None
    assert context.fill.window.tokens is None


def compacted(before: int = 6_000, after: int = 700) -> ThreadCompacted:
    return ThreadCompacted(
        thread_id="t1",
        compaction_id="cmp_1",
        clears_to=datetime(2026, 1, 1, tzinfo=UTC),
        tokens_before=before,
        tokens_after=after,
    )


def by_itself(run_id: str) -> ThreadCompacted:
    went_by = AutomaticCompaction(
        run_id=run_id, used_tokens=8_000, start_tokens=8_000, maximum_tokens=10_000
    )
    return compacted().model_copy(update={"automatic": went_by})


def test_a_compaction_takes_what_it_took_out_off_the_last_count() -> None:
    events = log(
        said("first question"),
        started("r1", model="local"),
        ended(step(9_000, 100)),
        said("said before it"),
        compacted(6_000, 700),
        said("a short follow-up"),
    )
    usage = thread_usage(events)
    assert (usage.measured_tokens, usage.measured_model) == (9_100, "local")
    assert usage.estimated_tokens == -5_300 + estimate_tokens("said before it", "a short follow-up")
    fill = thread_context(usage, model="local", window=WINDOW).fill
    assert fill.basis == "measured", "the instructions and the tools are in the count"
    assert fill.used_tokens == 3_800 + estimate_tokens("said before it", "a short follow-up")


def test_an_estimate_far_over_never_puts_a_chat_below_what_its_compaction_left() -> None:
    events = log(
        started("r1"),
        ended(step(5_000, 0)),
        compacted(9_000, 1_200),
        said("after"),
    )
    fill = thread_context(thread_usage(events), model=None, window=WINDOW).fill
    assert fill.used_tokens == 1_200 + estimate_tokens("after")


def test_two_compactions_with_no_request_between_take_off_both() -> None:
    usage = thread_usage(
        log(started("r1"), ended(step(9_000, 0)), compacted(6_000, 4_000), compacted(4_000, 1_000))
    )
    assert usage.estimated_tokens == -5_000


def test_the_next_counted_request_replaces_the_compactions_estimate() -> None:
    events = log(
        started("r1", model="local"),
        ended(step(9_000, 100)),
        compacted(),
        started("r2", model="local"),
        ended(step(1_400, 60), run_id="r2"),
        said("after"),
    )
    usage = thread_usage(events)
    assert (usage.measured_tokens, usage.run_id) == (1_460, "r2")
    assert usage.estimated_tokens == estimate_tokens("after"), "its tokens_after is no part of it"


def test_a_run_that_began_before_a_compaction_and_ended_after_it_counts_as_after() -> None:
    events = log(
        started("r1", model="local"),
        compacted(),
        ended(step(900, 40)),
    )
    usage = thread_usage(events)
    assert usage.measured_tokens == 940
    assert usage.estimated_tokens == 0


def edited(before: int, after: int) -> ThreadCompacted:
    change = {"change": "edited", "made_from": "cmp_1", "compaction_id": "cmp_2"}
    return compacted(before, after).model_copy(update=change)


def test_what_people_change_of_a_summary_is_counted_and_a_thread_is_no_less_known_for_it() -> None:
    events = log(started("r1", model="local"), ended(step(9_000, 100)), edited(700, 1_900))
    usage = thread_usage([*events, *log(edited(1_900, 1_600))])
    assert (usage.compacted, usage.changed_tokens) == (False, 900)
    assert (usage.measured_tokens, usage.estimated_tokens) == (9_100, 900)
    context = thread_context(usage, model="local", window=WINDOW)
    assert (context.counted_tokens, context.fill.used_tokens) == (10_000, 10_000)
    assert thread_context(ThreadUsage(), model=None, window=WINDOW).counted_tokens is None


def test_a_change_of_a_summary_makes_no_compaction_known_again_and_is_in_the_next_count() -> None:
    begun = [*log(started("r1")), *log(ended(step(9_000, 0))), *log(compacted(6_000, 700))]
    after = [*begun, *log(edited(700, 900))]
    usage = thread_usage(after)
    assert (usage.compacted, usage.changed_tokens) == (True, 200)
    assert usage.estimated_tokens == -5_100
    counted = [*after, *log(started("r2")), *log(ended(step(3_900, 0), run_id="r2"))]
    usage = thread_usage(counted)
    assert (usage.compacted, usage.changed_tokens) == (False, 0)
    assert usage.measured_tokens == 3_900


def test_a_change_made_while_a_run_was_under_way_is_taken_to_be_in_its_count() -> None:
    usage = thread_usage(log(started("r1"), edited(700, 1_900), ended(step(5_000, 0))))
    assert (usage.compacted, usage.changed_tokens, usage.estimated_tokens) == (False, 0, 0)


def version(
    before: int, after: int, id_: str, change: str | None = None, of: str | None = None
) -> ThreadCompacted:
    """A compaction by this id, or what a person did to make this version of another."""
    update = {"compaction_id": id_, "change": change, "made_from": of}
    return compacted(before, after).model_copy(update=update)


@pytest.mark.parametrize(
    ("since", "known"),
    [
        ([version(6_000, 700, "b")], None),
        ([version(6_000, 700, "b"), version(700, 6_000, "c", "undone")], 0),
        ([version(6_000, 700, "b"), version(700, 6_004, "c", "undone")], 4),
        ([version(6_000, 700, "b"), version(700, 5_990, "c", "undone", "a")], -10),
        ([version(700, 6_000, "b", "undone")], 5_300),
        ([version(700, 690, "b", "undone", "a")], -10),
        (
            [
                version(6_000, 700, "b"),
                version(700, 6_000, "c", "undone"),
                version(6_000, 700, "d", "undone", "b"),
            ],
            None,
        ),
        (
            [
                version(6_000, 700, "b"),
                version(700, 750, "c", "edited", "b"),
                version(750, 300, "d"),
                version(300, 750, "e", "undone", "c"),
            ],
            None,
        ),
        (
            [
                version(700, 900, "b", "edited", "a"),
                version(900, 400, "c"),
                version(400, 900, "d", "undone", "b"),
            ],
            200,
        ),
    ],
    ids=[
        "compacted",
        "and undone",
        "with a few tokens more by another measure",
        "to one that was edited before the count",
        "one from before the count, undone",
        "and an edit from before it",
        "the undo undone: compacted again",
        "back to an edit of a compaction since the count",
        "back to an edit of what was counted",
    ],
)
def test_a_thread_is_known_by_which_version_is_in_effect_and_not_by_its_size(
    since: list[ThreadCompacted], known: int | None
) -> None:
    usage = thread_usage(log(started("r1"), ended(step(9_000, 0)), *since))
    assert usage.compacted is (known is None)
    if known is not None:
        assert usage.changed_tokens == known


@pytest.mark.parametrize(
    ("during", "after", "read", "sent_before"),
    [
        ([version(6_000, 700, "b")], [], None, None),
        ([version(6_000, 700, "b")], [version(700, 6_000, "c", "undone")], 5_300, 0),
        ([version(6_000, 700, "b", "undone", "a")], [], None, -5_300),
        ([version(700, 750, "b", "edited", "a")], [], 0, 50),
        (
            [version(6_000, 700, "b"), version(700, 750, "c", "edited", "b")],
            [version(750, 6_000, "d", "undone")],
            5_250,
            0,
        ),
        ([version(6_000, 700, "b"), version(700, 750, "c", "edited", "b")], [], None, None),
    ],
    ids=["compacted", "undone after", "undone", "edited", "both, undone after", "both"],
)
def test_what_was_done_during_a_run_is_in_its_count_if_its_last_request_was_sent_after(
    during: list[ThreadCompacted],
    after: list[ThreadCompacted],
    read: int | None,
    sent_before: int | None,
) -> None:
    """The run ends at once with its last request, which took ten milliseconds, or an hour."""
    for duration, known in ((10, read), (3_600_000, sent_before)):
        counted = ended(step(9_000, 0, duration=duration))
        usage = thread_usage(log(started("r1"), *during, counted, *after))
        assert usage.compacted is (known is None)
        if known is not None:
            assert usage.changed_tokens == known


def test_a_run_that_goes_on_reads_what_was_done_to_the_thread_before_it_did() -> None:
    request = DeferredRequest(tool_call_id="c1", tool_name="ask_user", kind="question", args={})
    usage = RunUsage(steps=(step(5_000, 0),))
    asks = RunPaused(run_id="r1", thread_id="t1", requests=(request,), usage=usage)
    begun = [started("r1"), version(6_000, 700, "b"), asks]
    assert thread_usage(log(*begun)).compacted
    assert not thread_usage(log(*begun, started("r1"), ended(step(9_000, 0)))).compacted
    lost = [started("r1"), version(6_000, 700, "b"), started("r1"), ended(step(9_000, 0))]
    assert not thread_usage(log(*lost)).compacted, "one whose process was lost starts again"


@pytest.mark.parametrize(
    ("used", "auto", "more", "would"),
    [
        (5_000, True, 2_499, False),
        (5_000, True, 2_500, True),
        (5_000, False, 4_000, False),
    ],
)
def test_a_thread_would_be_compacted_by_itself_at_its_next_message(
    used: int, more: int, *, auto: bool, would: bool
) -> None:
    """At 8,000 of 10,000, with a message as long as the 500 kept for a reply."""
    assert would_compact(_full(used, auto=auto), more) is would


def test_a_thread_that_isnt_known_to_be_near_its_start_wouldnt_be_compacted() -> None:
    known = _full(7_900)
    nothing = thread_context(ThreadUsage(), model=None, window=WINDOW, limits=known.limits)
    for context in (
        known.model_copy(update={"limits": None}),
        nothing,
        _full(7_900, window=UNKNOWN_WINDOW),
    ):
        assert not would_compact(context, 5_000)


def test_what_people_add_to_a_summary_counts_towards_when_it_is_due() -> None:
    context = _full(7_000)
    assert compaction_due(context, message=900) is None
    assert compaction_due(context.model_copy(update={"changed_tokens": 200}), message=900)


def test_with_no_request_counted_the_last_compactions_estimate_is_all_that_is_known() -> None:
    events = log(compacted(9_000, 700), said("between"), compacted(710, 300), said("after"))
    usage = thread_usage(events)
    assert usage.measured_tokens is None
    assert usage.estimated_tokens == 300 + estimate_tokens("after")
    assert thread_context(usage, model=None, window=WINDOW).fill.basis == "not_measured"


def test_how_full_it_is_of_its_maximum_is_said_beside_how_full_of_the_model() -> None:
    usage = thread_usage(log(started(), ended(step(4000, 1000))))
    limits = limits_in_effect(
        ThreadSettings(context_max={"local": 5000}),
        model="local",
        starter=SettingValues(),
        workspace=SettingValues(),
        window=WINDOW,
    )
    context = thread_context(usage, model=None, window=WINDOW, limits=limits)
    assert context.limits == limits
    assert context.fill.fraction == 0.5
    assert context.fraction_of_maximum == 1.0

    nothing = thread_context(ThreadUsage(), model=None, window=WINDOW, limits=limits)
    assert nothing.fraction_of_maximum is None, "nothing measured it: not empty, and not full"
    unlimited = limits_in_effect(
        ThreadSettings(),
        model="local",
        starter=SettingValues(),
        workspace=SettingValues(),
        window=UNKNOWN_WINDOW,
    )
    unknown = thread_context(usage, model=None, window=UNKNOWN_WINDOW, limits=unlimited)
    assert unknown.fraction_of_maximum is None, "there is no maximum to be full of"
    without = thread_context(usage, model=None, window=WINDOW)
    assert (without.limits, without.fraction_of_maximum) == (None, None)


def _full(
    used: int, *, auto: bool = True, at: int = 80, window: ContextWindow = WINDOW, by: str = "local"
) -> ThreadContext:
    """How full a thread is that has used this many tokens, measured by a model of this name."""
    limits = limits_in_effect(
        ThreadSettings(compact_auto=auto, compact_at=at),
        model="local",
        starter=SettingValues(compact_at=95),
        workspace=SettingValues(compact_at=95),
        window=window,
    )
    usage = thread_usage(log(started(model=by), ended(step(used, 0))))
    return thread_context(usage, model="local", window=window, limits=limits)


def test_a_thread_is_due_from_its_start_on_and_says_what_it_went_by() -> None:
    assert compaction_due(_full(7_999)) is None
    assert compaction_due(_full(8_000)) == CompactionDue(used=8_000, start=8_000, maximum=10_000)
    assert compaction_due(_full(5_000, at=50)) is not None, "the thread's own start"
    by_another = _full(8_000, by="big")
    assert by_another.fill.basis == "other_model"
    assert compaction_due(by_another) is not None, "a little early or late does no harm"


def test_a_thread_that_isnt_known_to_be_full_is_not_due() -> None:
    assert compaction_due(_full(9_000, auto=False)) is None
    assert compaction_due(_full(9_000, window=UNKNOWN_WINDOW)) is None, "there is no maximum"
    full = _full(9_000)
    unmeasured = thread_context(
        ThreadUsage(estimated_tokens=9_000), model="local", window=WINDOW, limits=full.limits
    )
    assert compaction_due(unmeasured) is None, "an estimate alone leaves out most of a request"
    assert compaction_due(full.model_copy(update={"limits": None})) is None


def test_a_message_counts_even_where_the_context_leaves_it_out() -> None:
    """One posted while the last counted run went on comes before that run's end."""
    assert compaction_due(_full(7_900), message=99) is None
    due = compaction_due(_full(7_900), message=100)
    assert due == CompactionDue(used=8_000, start=8_000, maximum=10_000)


def test_a_thread_is_too_full_for_a_message_it_wouldnt_hold_with_a_reply() -> None:
    full = full_for(_full(9_400), 100)
    assert full is not None
    assert full == TooFull(used=9_400, message=100, maximum=10_000)
    assert full.reply == 500, "a twentieth"
    assert full_for(_full(9_399), 100) is None, "it fits to the token"
    assert full_for(_full(1_000), 8_500) is not None, "a message too long by itself"


def test_a_thread_that_isnt_known_to_be_full_is_not_too_full() -> None:
    full = _full(9_900)
    assert full.limits is not None
    assert full_for(full, 9) is not None
    assert full_for(_full(9_900, by="big"), 9) is None, "another model's count"
    assert full_for(_full(9_900, window=UNKNOWN_WINDOW), 9) is None, "there is no maximum"
    assert full_for(_full(10_001), 9) is None, "it read more than it is said to"
    unmeasured = thread_context(
        ThreadUsage(estimated_tokens=9_900), model="local", window=WINDOW, limits=full.limits
    )
    assert full_for(unmeasured, 9) is None
    assert full_for(full.model_copy(update={"limits": None}), 9) is None
    unread = full.limits.model_copy(update={"unread": True})
    assert full_for(full.model_copy(update={"limits": unread}), 9) is None


def test_past_a_maximum_somebody_set_a_thread_is_still_full() -> None:
    limits = limits_in_effect(
        ThreadSettings(context_max={"local": 9_000}),
        model="local",
        starter=SettingValues(),
        workspace=SettingValues(),
        window=WINDOW,
    )
    past = _full(9_500).model_copy(update={"limits": limits})
    assert full_for(past, 9) == TooFull(used=9_500, message=9, maximum=9_000)


def test_what_was_only_said_since_fills_nothing() -> None:
    """Notices, and messages whose turn was refused, are in no request."""
    usage = thread_usage(log(started(), ended(step(5_000, 0)), *[said("word " * 4_000)] * 3))
    limits = _full(1).limits
    context = thread_context(usage, model=None, window=WINDOW, limits=limits)
    assert context.fraction_of_maximum is not None
    assert context.fraction_of_maximum > 1
    assert full_for(context, 9) is None


def test_whether_someone_compacted_a_thread_since_its_count_or_while_it_was_made() -> None:
    run = (started(), ended(step(9_000, 0)))
    assert not thread_usage(log(*run)).compacted
    assert thread_usage(log(*run, compacted())).compacted
    assert thread_usage(log(started(), compacted(), ended(step(9_000, 0)))).compacted
    later = (started("r2"), ended(step(4_000, 0), run_id="r2"))
    assert not thread_usage(log(*run, compacted(), *later)).compacted, "counted since"
    own = (started(), by_itself("r1"), ended(step(4_000, 0)))
    assert not thread_usage(log(*own)).compacted, "it comes before its run's first request"
    request = DeferredRequest(tool_call_id="c1", tool_name="ask_user", kind="question", args={})
    paused = RunPaused(run_id="r1", thread_id="t1", requests=(request,))
    resumed = (started(), compacted(), paused, started(), ended(step(4_000, 0)))
    assert not thread_usage(log(*resumed)).compacted, "the run went on after it"


@pytest.mark.parametrize("status", ["stopped", "failed"])
def test_a_run_the_thread_kept_nothing_of_measures_nothing_of_what_it_kept(
    status: Literal["stopped", "failed"],
) -> None:
    kept = (started(), ended(step(4_000, 0)))
    lost = (started("r2"), ended(step(9_900, 0), run_id="r2", status=status))
    assert thread_usage(log(*kept, *lost)).measured_tokens == 9_900
    assert thread_usage(log(*kept, *lost), kept=True).measured_tokens == 4_000
    assert thread_usage(log(*lost), kept=True).measured_tokens is None


def test_a_run_stopped_at_its_limit_of_requests_kept_its_messages_and_counts() -> None:
    """The history keeps all of its messages (ADR-0119), so the next request carries them."""
    kept = (started(), ended(step(4_000, 0)))
    limit = ended(step(9_900, 0), run_id="r2", status="stopped", reason="turn_requests")
    assert thread_usage(log(*kept, started("r2"), limit), kept=True).measured_tokens == 9_900
    assert thread_usage(log(started("r2"), limit), kept=True).measured_tokens == 9_900


@pytest.mark.parametrize(
    ("status", "reason"),
    [("stopped", None), ("stopped", "other"), ("failed", None), ("failed", "turn_requests")],
)
def test_only_a_stop_at_the_limit_of_requests_kept_its_messages(
    status: Literal["stopped", "failed"], reason: str | None
) -> None:
    kept = (started(), ended(step(4_000, 0)))
    lost = (started("r2"), ended(step(9_900, 0), run_id="r2", status=status, reason=reason))
    assert thread_usage(log(*kept, *lost), kept=True).measured_tokens == 4_000


def test_an_answer_that_may_hold_thinking_is_told_from_one_that_doesnt() -> None:
    unsaid = thread_usage(log(started(), ended(step(1_000, 300))))
    assert (unsaid.measured_tokens, unsaid.answer_tokens) == (1_300, 300)
    thinking = StepUsage(input_tokens=1_000, output_tokens=300, reasoning_tokens=250, duration_ms=9)
    told = thread_usage(log(started(), ended(thinking)))
    assert (told.measured_tokens, told.answer_tokens) == (1_050, 0)


def test_a_compaction_has_to_leave_a_tenth_of_the_maximum_below_the_start() -> None:
    due = CompactionDue(used=8_500, start=8_000, maximum=10_001)
    assert due.tenth == 1_001, "rounded up"
    assert not due.leaves_room(1_500)
    assert due.leaves_room(1_501)


def nothing(input_tokens: int = 0, output_tokens: int = 0) -> StepUsage:
    """A request that was answered, and whose usage its provider left out."""
    return step(input_tokens, output_tokens)


def test_a_request_the_provider_didnt_count_leaves_the_thread_uncounted_not_empty() -> None:
    usage = thread_usage(log(said("one"), started("r1", model="local"), ended(nothing(0, 12))))
    assert usage.uncounted
    assert usage.measured_tokens is None, "not a count of 0"
    assert usage.run_id == "r1", "so that the read stops at this run"
    assert usage.estimated_tokens == 0, "what was said before the run isn't what it grew by"
    fill = thread_context(usage, model="local", window=WINDOW).fill
    assert (fill.basis, fill.measured_tokens, fill.used_tokens, fill.fraction) == (
        "uncounted",
        None,
        None,
        None,
    )
    assert not thread_usage(log(said("one"))).uncounted, "nothing sent yet is not uncounted"
    assert not thread_usage(log(started(), ended(step(100, 5)))).uncounted


def test_what_was_said_since_an_uncounted_run_is_estimated_apart_and_fills_nothing() -> None:
    events = log(started(), ended(nothing()), said("word " * 4_000))
    usage = thread_usage(events)
    assert usage.estimated_tokens == estimate_tokens("word " * 4_000)
    context = thread_context(usage, model=None, window=WINDOW, limits=_full(1).limits)
    assert context.fill.estimated_tokens == usage.estimated_tokens, "kept, to be said as such"
    assert (context.fill.used_tokens, context.fraction_of_maximum, context.counted_tokens) == (
        None,
        None,
        None,
    )


def test_an_older_runs_count_isnt_used_once_a_later_run_made_requests_nobody_counted() -> None:
    events = log(
        started("r1"),
        ended(step(4_000, 100), run_id="r1"),
        said("before"),
        started("r2"),
        ended(nothing(), run_id="r2"),
        said("after"),
    )
    usage = thread_usage(events)
    assert usage.uncounted
    assert (usage.measured_tokens, usage.run_id) == (None, "r2")
    assert usage.estimated_tokens == estimate_tokens("after"), "starts again at the run's end"


def test_a_later_counted_request_makes_the_size_known_again() -> None:
    events = log(
        started("r1"),
        ended(nothing(), run_id="r1"),
        started("r2"),
        ended(step(900, 100), run_id="r2"),
        said("after"),
    )
    usage = thread_usage(events)
    assert not usage.uncounted
    assert (usage.measured_tokens, usage.run_id) == (1_000, "r2")
    assert usage.estimated_tokens == estimate_tokens("after")


def test_a_run_whose_provider_counted_some_requests_is_measured_by_the_last_counted_one() -> None:
    both = thread_usage(log(started(), ended(step(500, 5), nothing(), nothing())))
    assert (both.measured_tokens, both.uncounted) == (505, False), "the last counted, not the last"
    first = thread_usage(log(started(), ended(nothing(), step(700, 0), step(900, 20), nothing())))
    assert first.measured_tokens == 920
    assert thread_usage(log(started(), ended(nothing(), nothing()))).uncounted


def test_a_request_that_failed_or_was_stopped_is_no_request_to_count_or_to_miss() -> None:
    unfinished = StepUsage(input_tokens=0, output_tokens=40)
    counted = thread_usage(log(started(), ended(step(400, 40), unfinished, status="stopped")))
    assert (counted.measured_tokens, counted.uncounted) == (440, False)
    only = ended(unfinished, status="failed")
    earlier = (started("r1"), ended(step(400, 40), run_id="r1"), started("r2"))
    after = thread_usage(log(*earlier, only.model_copy(update={"run_id": "r2"})))
    assert (after.measured_tokens, after.uncounted, after.run_id) == (440, False, "r1")


def test_a_paused_run_whose_request_was_not_counted_leaves_the_thread_uncounted() -> None:
    request = DeferredRequest(tool_call_id="c1", tool_name="ask_user", kind="question", args={})
    paused = RunPaused(
        run_id="r1", thread_id="t1", requests=(request,), usage=RunUsage(steps=(nothing(),))
    )
    earlier = (started("r0"), ended(step(300, 0), run_id="r0"))
    usage = thread_usage(log(*earlier, started("r1"), paused, said("the answer")))
    assert usage.uncounted, "and not by the run before it"
    assert usage.estimated_tokens == estimate_tokens("the answer")


def test_with_what_a_thread_kept_a_run_that_failed_is_left_out_and_so_is_an_older_count() -> None:
    counted = (started("r1"), ended(step(4_000, 0), run_id="r1"))
    uncounted = (started("r2"), ended(nothing(), run_id="r2"))
    lost = (started("r3"), ended(step(9_900, 0), run_id="r3", status="failed"))
    assert thread_usage(log(*counted, *uncounted, *lost)).measured_tokens == 9_900
    kept = thread_usage(log(*counted, *uncounted, *lost), kept=True)
    assert (kept.uncounted, kept.measured_tokens, kept.run_id) == (True, None, "r2")
    assert thread_usage(log(*counted, *lost), kept=True).measured_tokens == 4_000
    failed = ended(nothing(), run_id="r3", status="failed")
    again = thread_usage(log(*counted, started("r3"), failed), kept=True)
    assert (again.uncounted, again.measured_tokens) == (False, 4_000), "a lost run counts nothing"
    limit = ended(nothing(), run_id="r3", status="stopped", reason="turn_requests")
    stopped = thread_usage(log(*counted, started("r3"), limit), kept=True)
    assert stopped.uncounted, "one stopped at its limit kept its messages"


def test_a_compaction_since_an_uncounted_run_is_taken_off_what_was_said_since() -> None:
    run = (started(), ended(nothing()))
    usage = thread_usage(log(*run, said("between"), compacted(6_000, 700), said("after")))
    assert usage.uncounted
    assert usage.estimated_tokens == 700 + estimate_tokens("after")
    before = thread_usage(log(said("old"), compacted(6_000, 700), *run))
    assert before.uncounted
    assert before.estimated_tokens == 0, "one before the run is in what the run's requests sent"


def test_nothing_is_decided_by_the_size_of_a_thread_whose_requests_nobody_counted() -> None:
    """No estimate stands in for the count: not to compact, to refuse or to refuse a setting."""
    near = _full(9_900)
    limits = near.limits
    assert limits is not None
    usage = thread_usage(log(started(), ended(nothing()), said("word " * 20_000)))
    context = thread_context(usage, model="local", window=WINDOW, limits=limits)
    assert context.fill.basis == "uncounted"
    assert compaction_due(context, message=9_000) is None, "it wouldn't be compacted by itself"
    assert full_for(context, 9_000) is None, "no message is refused as too much"
    assert takes_more(context, 9_000), "nor a setting as below what it needs"
    assert not would_compact(context, 9_000)
    assert compaction_due(near) is not None, "where it was counted, all of them would"
    assert full_for(near, 9_000) is not None
    assert not takes_more(near, 9_000)
    assert would_compact(near, 9_000)
