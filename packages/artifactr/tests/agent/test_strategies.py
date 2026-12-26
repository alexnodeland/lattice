"""The three ways a chat is compacted, and what stays of it in each (ADR-0116)."""

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic_ai import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextContent,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from artifactr.agent.compaction import (
    AROUND,
    FEWEST,
    NOTED,
    TRIED,
    Cover,
    Keeps,
    Parts,
    Written,
    added_to,
    cut_of,
    message_tokens,
    newest_turn,
    parts_of,
    view,
)
from artifactr.agent.full import Compactable
from artifactr.core import (
    MOST_ADDED,
    AddedLine,
    Compaction,
    Cut,
    EditSummary,
    Section,
    SetThreadSetting,
    Strategy,
    SummaryLine,
    Thread,
    ThreadCompacted,
    ThreadContext,
    ThreadSettings,
    ThreadUsage,
)
from artifactr.core.context import faded, line_tokens, thread_context
from artifactr.core.limits import SettingValues, limits_in_effect
from artifactr.core.state import EPOCH
from artifactr.workspace.storage import HistoryChunk
from lattice_core.context import ContextWindow, estimate_tokens
from lattice_core.settings import COMPACT_HOW, COMPACT_KEEP, SettingsDefaults
from tests.agent.conftest import ALICE
from tests.agent.test_compacts_itself import MAXIMUM, MakeRoom, Room, making
from tests.agent.test_shown import LEFT_OUT

T0 = datetime(2026, 12, 25, 9, 0, tzinfo=UTC)
FOUND = "It says 7. row row"
"""How what is looked up begins, in a request that has it whole."""

GOAL = SummaryLine(section="goal", text="They plan", quote="Plan it", origin="person")


@pytest.fixture
async def make(caplog: pytest.LogCaptureFixture) -> AsyncIterator[MakeRoom]:
    async with making(caplog) as make_room:
        yield make_room


def a_turn(number: int, *, said: str = "", reads: int = 0, run_id: bool = True) -> Any:
    """A saved turn that says this, reads this many tokens and is answered."""
    asked: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart(said or f"Point {number}, please.")])
    ]
    if reads:
        call = ToolCallPart(tool_name="web", args={}, tool_call_id=f"c{number}")
        found = ToolReturnPart(
            tool_name="web",
            content="row " * reads,
            tool_call_id=f"c{number}",
            timestamp=T0 + timedelta(minutes=number),
        )
        asked += [ModelResponse(parts=[call]), ModelRequest(parts=[found])]
    asked.append(ModelResponse(parts=[TextPart(f"Point {number} is settled.")]))
    for message in asked:
        message.run_id = f"r{number}" if run_id else None
    return asked


def sizes(chunks: Sequence[Sequence[ModelMessage]]) -> list[int]:
    return [message_tokens(chunk) for chunk in chunks]


def keeps(
    how: Strategy = "newest",
    *,
    everything: int = 20_000,
    whole: int = 0,
    pair: int = 0,
    words: int = 0,
    people: int = 0,
) -> Keeps:
    return Keeps(how=how, everything=everything, whole=whole, pair=pair, words=words, people=people)


# ─── the parts ────────────────────────────────────────────────────────────────


def test_newest_keeps_the_turns_that_fit_whole_and_summarizes_the_rest() -> None:
    chunks = [a_turn(n, reads=100) for n in range(6)]
    each = max(sizes(chunks))
    assert parts_of(chunks, keeps(whole=3 * each)) == Parts(whole=3, words=3)


def test_fade_keeps_the_words_of_the_turns_before_those() -> None:
    chunks = [a_turn(n, reads=100) for n in range(8)]
    each = max(sizes(chunks))
    bare = max(sizes([a_turn(n) for n in range(8)])) + 30
    assert parts_of(chunks, keeps("fade", whole=2 * each, words=3 * bare)) == Parts(6, 3)


def test_words_summarizes_nothing() -> None:
    chunks = [a_turn(n, reads=100) for n in range(6)]
    assert parts_of(chunks, keeps("words", whole=2 * max(sizes(chunks)))) == Parts(4, 0)


@pytest.mark.parametrize("how", ["newest", "fade", "words"])
def test_the_newest_turn_stays_whatever_it_takes(how: Strategy) -> None:
    chunks = [a_turn(0), a_turn(1), a_turn(2, reads=5_000)]
    assert parts_of(chunks, keeps(how)).whole == 2


def test_the_newest_two_stay_where_they_take_little() -> None:
    chunks = [a_turn(n) for n in range(5)]
    two = sum(sizes(chunks[-2:]))
    assert parts_of(chunks, keeps(pair=two)).whole == 3
    assert parts_of(chunks, keeps(pair=two - 1)).whole == 4


def test_a_thread_of_no_messages_has_no_parts() -> None:
    assert parts_of([], keeps(whole=100)) == Parts(0, 0)
    assert newest_turn([]) == 0


# ─── the shares ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("how", ["newest", "fade", "words"])
def test_what_is_asked_to_stay_of_a_long_thread_with_no_lines_yet_does(how: Strategy) -> None:
    """The lines a first summary is expected to have leave the messages their 73 in 100."""
    got = Keeps.of(how, 40, 73_000)
    assert got.whole + got.words == pytest.approx(40 * 73_000 // 100, rel=0.03)
    assert got.words == (got.whole + got.words) * 23 // 73 if how == "fade" else got.words == 0
    assert (got.everything, got.people) == (40_000, 4_800)


def test_the_messages_that_stay_give_way_to_the_lines_as_these_grow() -> None:
    stays = [Keeps.of("newest", 40, 73_000, noted=noted).whole for noted in (0, 8_000, 16_000)]
    assert stays == sorted(stays, reverse=True)
    grown = Keeps.of("newest", 40, 73_000, noted=8_000)
    new = (73_000 - 8_000 - grown.whole) * NOTED // 100
    assert grown.whole + grown.people + 8_000 + new == pytest.approx(40_000, rel=0.01)
    assert Keeps.of("newest", 40, 73_000, noted=30_000).whole == 15_200, "38 in 100 at least"
    assert Keeps.of("words", 40, 73_000, noted=30_000).whole == 29_200, "it writes no line"


def test_a_short_threads_words_and_lines_have_what_was_tried() -> None:
    got = Keeps.of("newest", 40, 1_000)
    assert got.whole <= 547 * 73 // 100
    assert (got.everything, got.people) == (TRIED, TRIED * 12 // 100)
    assert got.pair == TRIED * 73 // 100


def test_what_stays_is_no_more_than_there_is_room_for() -> None:
    got = Keeps.of("fade", 60, 10_000, room=4_000)
    assert got.everything == 4_000
    assert got.whole + got.words + got.people < 4_000
    assert got.pair < 4_000


def test_words_have_their_part_of_what_a_newest_turn_too_large_for_its_share_leaves() -> None:
    assert Keeps.of("newest", 40, 10_000, room=5_000, newest=4_500).people == 500 * 12 // 62
    assert Keeps.of("newest", 40, 10_000, room=5_000, newest=6_000).people == 0


def test_the_lines_may_take_all_that_the_messages_and_the_words_leave() -> None:
    chunks = [a_turn(n, reads=100) for n in range(6)]
    each = max(sizes(chunks))
    many = Written(tuple(GOAL.model_copy(update={"text": f"Goal {n:03}"}) for n in range(200)))
    for left in (2_000, 4_000):
        how = keeps(everything=each + left, whole=each)
        cut = cut_of(chunks, None, "cmp_1", keeps=how, covers=Cover("r5"), written=many)
        assert cut is not None
        assert cut.lines_most is not None
        assert left - 1 <= cut.lines_most <= left + AROUND
        assert cut.tokens_after <= each + left + AROUND


def test_what_people_added_has_its_room_before_the_models_lines_do() -> None:
    """It never fades, so the model's lines do (ADR-0117)."""
    chunks = [a_turn(n, reads=100) for n in range(6)]
    each = max(sizes(chunks))
    many = Written(tuple(GOAL.model_copy(update={"text": f"Goal {n:03}"}) for n in range(200)))
    held = Compaction(compaction_id="cmp_0", clears_to=T0)
    full = held.model_copy(update={"added": tuple(own_line(n) for n in range(MOST_ADDED))})
    takes = estimate_tokens(added_to(full))
    assert takes > 2_000
    how = keeps(everything=each + 4_000, whole=each)
    without, beside = (
        cut_of(chunks, was, "cmp_1", keeps=how, covers=Cover("r5"), written=many)
        for was in (held, full)
    )
    assert without is not None
    assert beside is not None
    assert without.lines_most is not None
    assert beside.lines_most == pytest.approx(without.lines_most - takes, abs=10)
    assert beside.tokens_after <= each + 4_000 + AROUND


def test_where_the_messages_leave_nothing_the_lines_have_a_little_all_the_same() -> None:
    chunks = [a_turn(n) for n in range(4)]
    how = keeps(everything=0)
    cut = cut_of(chunks, None, "cmp_1", keeps=how, covers=Cover("r3"), written=Written((GOAL,)))
    assert cut is not None
    assert cut.lines_most == FEWEST, "with no line it would be no summary"


def test_a_thread_whose_limits_nobody_says_keeps_its_newest_two_turns() -> None:
    unknown = ThreadContext.model_construct(limits=None)
    assert Compactable(Thread(id="thr_1"), [], unknown).keeps is None


def test_what_people_changed_of_a_summary_counts_in_what_is_beside_the_messages() -> None:
    """What stays of a thread, and whether its model can be asked for a summary, are the same as
    where a request had counted the change."""
    chunks = [a_turn(n, reads=1_000) for n in range(6)]
    saved = [
        HistoryChunk(seq=n, messages=ModelMessagesTypeAdapter.dump_json(chunk))
        for n, chunk in enumerate(chunks)
    ]
    took, window = (
        message_tokens([m for chunk in chunks for m in chunk]),
        ContextWindow(tokens=12_000, source="operator"),
    )
    limits = limits_in_effect(
        ThreadSettings(compact_keep=60),
        model=None,
        starter=SettingValues(),
        workspace=SettingValues(),
        window=window,
    )

    def of(measured: int, changed: int = 0) -> tuple[Keeps | None, bool]:
        usage = ThreadUsage(measured_tokens=measured, changed_tokens=changed)
        context = thread_context(usage, model=None, window=window, limits=limits)
        what = Compactable(Thread(id="thr_1"), saved, context)
        return what.keeps, what.readable(context)

    assert of(took, 5_000) == of(took + 5_000)
    assert of(took)[0] != of(took + 5_000)[0], "it leaves less room for the messages"
    assert [of(took)[1], of(took, 5_000)[1]] == [True, False]


def test_a_thread_whose_messages_are_whole_is_asked_as_one_that_was_never_compacted() -> None:
    """An undone compaction left no earlier summary to say anything about in the request."""
    saved = [
        HistoryChunk(seq=n, messages=ModelMessagesTypeAdapter.dump_json(a_turn(n, reads=1_000)))
        for n in range(6)
    ]
    window = ContextWindow(tokens=12_000, source="operator")
    whole = Compaction(compaction_id="cmp_2", clears_to=EPOCH, change="undone")
    cleared = Compaction(compaction_id="cmp_1", clears_to=datetime(2020, 1, 1, tzinfo=UTC))
    summary = cleared.model_copy(update={"summarizes_to": "run-0"})

    def most(compaction: Compaction | None) -> int:
        """The most a thread may use for its model to be asked for a summary still."""
        for used in range(12_000, 11_000, -1):
            context = thread_context(
                ThreadUsage(measured_tokens=used), model=None, window=window, limits=None
            )
            thread = Thread(id="thr_1", compaction=compaction)
            if Compactable(thread, saved, context).readable(context):
                return used
        raise AssertionError("it can't be asked at all")

    assert most(whole) == most(cleared) == most(None)
    assert most(summary) < most(None), "one with a summary is told what stands before the rest"


# ─── whose words stay beside a summary ────────────────────────────────────────


def summed(chunks: list[Any], how: Keeps, ends: str) -> tuple[Cut, str]:
    """The cut of a summary of one line, and the message that a request begins with after it."""
    cut = cut_of(chunks, None, "cmp_1", keeps=how, covers=Cover(ends), written=Written((GOAL,)))
    assert cut is not None
    held = Compaction(
        compaction_id="cmp_1",
        clears_to=T0,
        summarizes_to=cut.summarizes_to,
        lines=cut.lines,
        words_from=cut.words_from,
    )
    first = view([message for chunk in chunks for message in chunk], held)[0]
    [part] = first.parts
    assert isinstance(part, UserPromptPart)
    return cut, "\n".join(c.content for c in part.content if isinstance(c, TextContent))


def test_the_newest_of_what_people_said_stays_back_to_what_no_longer_fits() -> None:
    long = "Never on a Sunday. " + "why " * 60
    chunks = [a_turn(0), a_turn(1, said=long), a_turn(2), a_turn(3), a_turn(4), a_turn(5)]
    fits = 2 * estimate_tokens("- Point 2, please.") + 5
    cut, sent = summed(chunks, keeps(whole=1, people=fits), "r5")
    assert cut.words_from == "r3", "4 and 3, and no room for 2"
    assert "- Point 3, please.\n- Point 4, please." in sent
    assert "Sunday" not in sent
    all_of_it, sent = summed(chunks, keeps(whole=1, people=1_000), "r5")
    assert all_of_it.words_from == "r0"
    assert "Never on a Sunday." in sent


def test_where_no_word_fits_there_is_no_part_for_them() -> None:
    cut, sent = summed([a_turn(n) for n in range(4)], keeps(whole=1), "r3")
    assert cut.words_from is None
    assert "people-said" not in sent


def test_a_turn_saved_without_a_run_id_is_no_place_for_the_words_to_begin() -> None:
    """As one from before runs had ids: what follows it is named, and it is left out."""
    chunks = [a_turn(0), a_turn(1, run_id=False), a_turn(2), a_turn(3)]
    cut, _ = summed(chunks[1:], keeps(whole=1, people=1_000), "r3")
    assert cut.words_from == "r2"
    cut, sent = summed(chunks, keeps(whole=1, people=1_000), "r3")
    assert cut.words_from == "r0"
    assert "- Point 1, please." in sent


def test_words_that_are_all_hidden_from_a_reader_leave_no_empty_part() -> None:
    chunks = [a_turn(0), a_turn(1), a_turn(2)]
    chunks[1] = [ModelResponse(parts=[TextPart("Nobody asked.")], run_id="r1")]
    held = Compaction(
        compaction_id="cmp_1", clears_to=T0, summarizes_to="r2", lines=(GOAL,), words_from="r1"
    )
    first = view([message for chunk in chunks for message in chunk], held)[0]
    [part] = first.parts
    assert isinstance(part, UserPromptPart)
    assert len(part.content) == 1, "the summary, and nothing after it"


# ─── a summary's lines fade ───────────────────────────────────────────────────


def a_line(section: Section, number: int) -> SummaryLine:
    return SummaryLine(
        section=section, text=f"Line {number:02}", quote="as was said", origin="person"
    )


def own_line(number: int) -> AddedLine:
    """One in a person's own words, as long as one may be."""
    text = f"Own line {number:02}. ".ljust(400, "x")
    return AddedLine(id=f"ln_{number}", text=text, by=ALICE, at=T0)


def test_the_oldest_lines_of_what_matters_least_fade_first() -> None:
    lines = [a_line(section, n) for n in range(2) for section in ("goal", "limits", "replies")]
    one = line_tokens(lines[0])
    gone = [
        [f"{line.section} {line.text[-1]}" for line in faded(lines, most * one) if line.faded]
        for most in (6, 5, 4, 3)
    ]
    assert gone[:3] == [[], ["replies 0"], ["replies 0", "replies 1"]]
    assert "limits 1" not in gone[3], "what must not be done is the last to go"
    assert len(gone[3]) == 3


def test_a_line_that_faded_stays_so_whatever_room_there_is_later() -> None:
    lines = [a_line("replies", 0), a_line("goal", 1)]
    once = faded(lines, 1)
    assert faded(once, 1_000) == once
    assert faded(once, None) == once
    assert [line.text for line in once] == ["Line 00", "Line 01"], "none is dropped"


# ─── each strategy, through a long chat ───────────────────────────────────────


async def reads(room: Room, turns: int, tokens: int = 300, found: int = 700) -> str:
    """So many turns that each look something up; the last one's first request."""
    sent = ""
    for _ in range(turns):
        sent = await room.turn(tokens, ("look_up", {"tokens": found}), "It says 7.")
    return sent


@pytest.mark.parametrize("keep", [40, 60])
async def test_a_long_chat_never_fills_however_much_people_add_to_its_summary(
    make: MakeRoom, keep: int
) -> None:
    """What they add stays through each compaction, and the rest gives way to it: here it is all
    that may be added, a fifth of what the model reads. Where the most stays that may, the turns
    have to give way too: with the model's lines alone, the chat fills in about twenty turns."""
    room = await make(settings=SettingsDefaults(operator={COMPACT_KEEP: keep}))
    summed: list[ThreadCompacted] = []
    while not summed:
        await reads(room, 1)
        summed = [event for event in await room.compactions() if event.lines]
    edit = EditSummary(
        thread_id=room.thread.id,
        of=summed[-1].compaction_id,
        adds=tuple(own_line(n).text for n in range(MOST_ADDED)),
    )
    assert (await room.runner.execute(await room.as_(ALICE), edit, command_id="e")).ok
    before = len(await room.compactions())
    for _ in range(24):
        await reads(room, 1)
        assert await room.used() < MAXIMUM
    later = (await room.compactions())[before:]
    assert len(later) >= 3
    assert all(len(version.added) == MOST_ADDED and version.automatic for version in later)


@pytest.mark.parametrize("how", ["newest", "fade"])
async def test_a_long_chat_never_fills_and_loses_its_cache_once_for_each_compaction(
    make: MakeRoom, how: Strategy
) -> None:
    room = await make(settings=SettingsDefaults(operator={COMPACT_HOW: how}))
    for _ in range(24):
        await reads(room, 1)
        assert await room.used() < MAXIMUM
    compactions = await room.compactions()
    assert len(compactions) >= 2
    assert {event.how for event in compactions} == {how}
    assert len(room.starts_afresh()) == len(compactions)
    assert all(room.extends(asked - 1, asked) for asked in room.asked)


async def test_fade_leaves_a_part_whose_words_stay_and_whose_results_dont(make: MakeRoom) -> None:
    room = await make(settings=SettingsDefaults(operator={COMPACT_HOW: "fade"}))
    sent = ""
    while not room.asked:
        sent = await reads(room, 1)
    summary, _, rest = sent.partition("</people-said>")
    assert "conversation-summary" in summary
    assert LEFT_OUT not in summary
    assert LEFT_OUT in rest
    assert rest.index(LEFT_OUT) < rest.index(FOUND), "the older part first, then what is whole"


async def test_words_asks_no_model_and_keeps_every_word(make: MakeRoom) -> None:
    room = await make(settings=SettingsDefaults(operator={COMPACT_HOW: "words"}))
    sent = await reads(room, 16, tokens=60)
    assert room.asked == []
    compactions = await room.compactions()
    assert compactions
    assert all(event.how == "words" and event.lines == () for event in compactions)
    assert "conversation-summary" not in sent
    assert all(f"Point {n} is settled." in sent for n in range(1, 17))
    assert sent.count(FOUND) < 15
    assert await room.used() < MAXIMUM


async def test_a_chats_own_strategy_is_the_one_it_is_compacted_by(make: MakeRoom) -> None:
    room = await make()
    ws = await room.as_(ALICE)
    await ws.commit(SetThreadSetting(thread_id=room.thread.id, key="compact:how", value="fade"))
    while not await room.compactions():
        await reads(room, 1)
    [event] = await room.compactions()
    assert event.how == "fade"
