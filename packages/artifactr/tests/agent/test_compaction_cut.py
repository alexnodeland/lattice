"""What a compaction leaves out of a request, and where it is cut (ADR-0110), without a run.

``cleared`` is called with each request's messages and must never change them; ``cut_of`` is
called once, with the thread's saved history.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic_ai import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    TextContent,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.messages import RetryInfo

from artifactr.agent.compaction import PEOPLES_WORDS, cleared, cut_of, left_out, message_tokens
from artifactr.agent.shown import artifact_told, shown, unfollowed_told
from artifactr.core import ASK_USER, Artifact, Compaction, UserActor, Versioned
from tests.artifact_types import Note

ALICE = UserActor(id="alice")
T0 = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
LONG = "Step 1: the crew signs the survey, then moves the crane. " * 5


def flat(chunks: list[list[ModelMessage]]) -> list[ModelMessage]:
    return [message for chunk in chunks for message in chunk]


def stored(version: int, text: str) -> Versioned[Artifact]:
    return Versioned[Artifact](updated_by=ALICE, id="n1", version=version, data=Note(text=text))


def at(seconds: int) -> datetime:
    return T0 + timedelta(seconds=seconds)


def result(
    tool: str, seconds: int, content: Any = LONG, call_id: str | None = None
) -> ModelRequest:
    return ModelRequest(
        parts=[
            ToolReturnPart(
                tool_name=tool,
                content=content,
                tool_call_id=call_id or f"{tool}_{seconds}",
                timestamp=at(seconds),
                metadata={"seen": seconds},
            )
        ]
    )


def called(tool: str, seconds: int, call_id: str | None = None) -> ModelResponse:
    call = ToolCallPart(
        tool_name=tool, args={"n": seconds}, tool_call_id=call_id or f"{tool}_{seconds}"
    )
    return ModelResponse(parts=[call])


def turn(prompt: str, *tools: tuple[str, int, Any]) -> list[ModelMessage]:
    """A saved run segment: a prompt, each tool called and answered, then a reply."""
    messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart(prompt)])]
    for tool, seconds, content in tools:
        messages += [called(tool, seconds), result(tool, seconds, content)]
    return [*messages, ModelResponse(parts=[TextPart("Done.")])]


def compaction(seconds: int, *, form: int = 1, id_: str = "cmp_1") -> Compaction:
    return Compaction(compaction_id=id_, clears_to=at(seconds), form=form)


def _texts(message: ModelRequest) -> list[TextContent]:
    [part] = message.parts
    assert isinstance(part, UserPromptPart)
    assert not isinstance(part.content, str)
    return [item for item in part.content if isinstance(item, TextContent)]


def returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [
        part
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]


def test_a_result_at_or_before_the_cut_becomes_one_line_and_a_later_one_stays() -> None:
    messages = [*turn("a", ("web", 1, LONG), ("web", 2, LONG), ("web", 3, LONG))]
    [first, second, third] = returns(cleared(messages, compaction(2)))
    line = "[The result of web was left out to make room.]"
    assert first.content == line
    assert second.content == line, "at the cut, it is cleared"
    assert third.content == LONG, "after it, it is whole"


def test_a_cleared_result_keeps_its_tool_its_call_its_time_and_its_notes() -> None:
    [original] = returns(turn("a", ("web", 5, LONG)))
    [kept] = returns(cleared(turn("a", ("web", 5, LONG)), compaction(9)))
    assert (kept.tool_name, kept.tool_call_id) == (original.tool_name, original.tool_call_id)
    assert kept.timestamp == original.timestamp
    assert kept.metadata == {"seen": 5}
    assert kept.outcome == original.outcome


def test_the_messages_are_not_changed() -> None:
    messages = turn("a", ("web", 1, LONG), ("web", 2, LONG))
    before = repr(messages)
    out = cleared(messages, compaction(9))
    assert repr(messages) == before, "the run's own messages stay whole"
    assert out is not messages
    assert out[2] is not messages[2]


def test_a_request_cleared_twice_is_the_same_bytes() -> None:
    messages = turn("a", ("web", 1, LONG), ("web", 2, {"rows": [1, 2, 3] * 40}))
    first, second = cleared(messages, compaction(9)), cleared(messages, compaction(9))
    assert repr(first) == repr(second)
    assert "web" in repr(first)
    assert LONG not in repr(first)


def test_a_result_no_longer_than_its_line_is_left_as_it_is() -> None:
    short = "ok"
    messages = turn("a", ("web", 1, short), ("web", 2, left_out("web", 1)))
    out = cleared(messages, compaction(9))
    assert [part.content for part in returns(out)] == [short, left_out("web", 1)]
    assert out[2] is messages[2], "a message with nothing to change is the same message"


def test_what_is_not_sent_as_text_is_measured_as_it_is_sent() -> None:
    rows = {"rows": list(range(200))}
    [part] = returns(cleared(turn("a", ("sql", 1, rows)), compaction(9)))
    assert part.content == left_out("sql", 1)


def test_the_answers_to_questions_are_people_s_words_and_never_left_out() -> None:
    assert {ASK_USER, "ask_form"} == PEOPLES_WORDS
    words = [{"other": "Monday, and the long way round " * 10}]
    messages = turn("a", (ASK_USER, 1, words), ("ask_form", 2, {"values": LONG}), ("web", 3, LONG))
    kept = returns(cleared(messages, compaction(9)))
    assert [part.content for part in kept] == [words, {"values": LONG}, left_out("web", 1)]


def test_calls_replies_prompts_and_retries_are_left_as_they_were() -> None:
    retry = ToolReturnPart("edit_text", LONG, "e1", timestamp=at(1), outcome="retried")
    messages: list[ModelMessage] = [
        *turn("a long prompt " * 20, ("web", 1, LONG)),
        ModelRequest(parts=[retry]),
    ]
    out = cleared(messages, compaction(9))
    assert [m for m in out if not isinstance(m, ModelRequest) or m.parts == [retry]] == [
        m for m in messages if not isinstance(m, ModelRequest) or m.parts == [retry]
    ]
    assert out[0] is messages[0]


def test_a_retry_stored_by_an_older_pydantic_ai_is_left_as_it_was_too() -> None:
    stored = (
        '[{"kind": "request", "parts": ['
        f'{{"part_kind": "retry-prompt", "content": "{LONG}", "tool_name": "edit_text",'
        ' "tool_call_id": "e1", "timestamp": "2026-12-24T09:00:01Z"},'
        ' {"part_kind": "retry-prompt", "content": "Answer.", "timestamp": "2026-12-24T09:00:02Z"}'
        "]}]"
    )
    messages = ModelMessagesTypeAdapter.validate_json(stored)
    assert cleared(messages, compaction(9)) == messages
    assert message_tokens(messages) > message_tokens(turn(LONG))


def test_a_form_this_version_does_not_know_reads_as_the_first() -> None:
    [part] = returns(cleared(turn("a", ("web", 1, LONG)), compaction(9, form=7)))
    assert part.content == "[The result of web was left out to make room.]"


def test_no_compaction_leaves_every_result_whole() -> None:
    messages = turn("a", ("web", 1, LONG))
    assert returns(cleared(messages, None)) == returns(messages)


def _piece(
    artifact: Versioned[Artifact], text: str, *, compaction: str | None, before: Any = None
) -> ModelRequest:
    told = artifact_told(artifact, text, before=before, compaction=compaction)
    return ModelRequest(parts=[told])


def test_an_artifact_told_under_another_compaction_is_dropped_and_so_is_unshown() -> None:
    whole = _piece(stored(2, "Step 1\nStep 2"), "Step 1\nStep 2", compaction=None)
    other = ModelRequest(parts=[unfollowed_told("n2", compaction=None)])
    mixed = ModelRequest(parts=[*whole.parts, UserPromptPart("and a person's own words")])
    messages: list[ModelMessage] = [whole, other, mixed, ModelResponse(parts=[TextPart("ok")])]
    assert set(shown(messages).artifacts) == {"n1"}
    out = cleared(messages, compaction(9))
    assert shown(out).artifacts == {}, "told again, each is whole"
    assert len(out) == 2, "a message with nothing else in it is gone"
    assert isinstance(out[0], ModelRequest)
    assert out[0].parts == [mixed.parts[1]]


def test_what_was_told_under_the_compaction_in_effect_stays() -> None:
    text = "Step 1\nStep 2"
    now = _piece(stored(2, text), text, compaction="cmp_1")
    out = cleared([now], compaction(9))
    assert out == [now]
    assert shown(out).artifacts == {"n1": (2, text)}
    assert cleared([now], compaction(9, id_="cmp_2")) == []


def test_an_artifact_told_before_compaction_existed_has_no_compaction_in_its_mark() -> None:
    old = _piece(stored(1, "Step 1"), "Step 1", compaction=None)
    [content] = _texts(old)
    assert content.metadata == {
        "artifactr.shown": {"artifact_id": "n1", "version": 1, "text": "Step 1"}
    }
    assert cleared([old], None) == [old], "no compaction, none to differ from"
    assert cleared([old], compaction(9)) == [], "a chat compacted for the first time drops it"


def test_the_first_piece_left_of_an_artifact_told_again_is_a_whole() -> None:
    """After a compaction, what the agent is told of each artifact starts from the whole."""
    text1 = "Step 1\n" * 30
    text2 = "Step 1\n" * 29 + "Step 2\n"
    note2 = stored(2, text2)
    old = [
        _piece(stored(1, text1), text1, compaction=None),
        _piece(note2, text2, compaction=None, before=(1, text1)),
    ]
    known = shown(cleared(old, compaction(9)))
    assert known.artifacts == {}
    again = artifact_told(note2, text2, before=known.artifacts.get("n1"), compaction="cmp_1")
    [told] = _texts(ModelRequest(parts=[again]))
    assert text2 in told.content, "whole"
    assert "The lines that changed" not in told.content


# ─── where to cut ─────────────────────────────────────────────────────────────


def test_the_newest_two_turns_keep_their_results() -> None:
    chunks = [
        turn("one", ("web", 1, LONG), ("web", 2, LONG)),
        turn("two", ("web", 10, LONG)),
        turn("three", ("web", 20, LONG)),
    ]
    cut = cut_of(chunks, None, "cmp_1")
    assert cut is not None
    assert cut.clears_to == at(2), "the last result of what is older than the newest two turns"
    assert 0 < cut.tokens_after < cut.tokens_before


def test_a_run_that_paused_and_went_on_is_one_turn() -> None:
    answered = ModelRequest(
        parts=[
            ToolReturnPart(
                tool_name=ASK_USER,
                content=[{"other": "Monday"}],
                tool_call_id="q",
                timestamp=at(31),
            )
        ]
    )
    chunks = [
        turn("one", ("web", 1, LONG)),
        turn("two", ("web", 10, LONG)),
        [*turn("three", ("web", 30, LONG))[:-1], called(ASK_USER, 31, "q")],
        [answered, ModelResponse(parts=[TextPart("Kept.")])],
    ]
    cut = cut_of(chunks, None, "cmp_1")
    assert cut is not None
    assert cut.clears_to == at(1), "two, and three with the answer to its question, are whole"
    only = cut_of(chunks[:-1], None, "cmp_1")
    assert only is not None
    assert only.clears_to == at(1)


def test_a_chat_with_two_turns_or_none_older_has_nothing_to_clear() -> None:
    assert cut_of([], None, "cmp_1") is None
    assert cut_of([turn("one", ("web", 1, LONG)), turn("two", ("web", 2, LONG))], None, "c") is None


def test_only_what_a_request_would_leave_out_sets_the_cut() -> None:
    chunks = [
        turn("one", ("web", 1, LONG), (ASK_USER, 2, [{"other": "x" * 500}]), ("web", 3, "ok")),
        turn("two"),
        turn("three"),
    ]
    cut = cut_of(chunks, None, "cmp_1")
    assert cut is not None
    assert cut.clears_to == at(1), "neither people's words nor a result shorter than its line"


def test_a_refused_call_neither_sets_the_cut_nor_stops_it() -> None:
    def refused(seconds: int) -> ModelRequest:
        part = ToolReturnPart(
            "edit_text", LONG, f"e{seconds}", timestamp=at(seconds), outcome="retried"
        )
        return ModelRequest(parts=[part])

    chunks = [[*turn("one", ("web", 1, LONG)), refused(5)], [*turn("two"), refused(1)], turn("3")]
    cut = cut_of(chunks, None, "cmp_1")
    assert cut is not None
    assert cut.clears_to == at(1)


def test_a_second_cut_must_reach_a_result_the_first_did_not() -> None:
    chunks = [
        turn("one", ("web", 1, LONG)),
        turn("two", ("web", 10, LONG)),
        turn("three"),
        turn("four"),
    ]
    first = cut_of(chunks, None, "cmp_1")
    assert first is not None
    assert first.clears_to == at(10)
    in_effect = Compaction(compaction_id="cmp_1", clears_to=at(10))
    assert cut_of(chunks, in_effect, "cmp_2") is None, "nothing new"
    chunks += [turn("five", ("web", 50, LONG)), turn("six"), turn("seven")]
    second = cut_of(chunks, in_effect, "cmp_2")
    assert second is not None
    assert second.clears_to == at(50)
    assert second.tokens_before == message_tokens(cleared(flat(chunks), in_effect))


def test_a_result_stamped_before_a_kept_one_does_not_reach_into_it() -> None:
    """Timestamps run forward; if one doesn't, the cut stops short of every kept result."""
    chunks = [
        turn("one", ("web", 1, LONG), ("web", 9, LONG)),
        turn("two", ("web", 5, LONG)),
        turn("three", ("web", 20, LONG)),
    ]
    cut = cut_of(chunks, None, "cmp_1")
    assert cut is not None
    assert cut.clears_to == at(1), "turn two, kept, was stamped at 5, so 9 is not cleared"
    assert [p.content for p in returns(cleared(flat(chunks), compaction(1)))][1:] == [LONG] * 3


def test_tokens_are_an_estimate_of_the_messages_a_request_sends() -> None:
    messages = turn("hello", ("web", 1, LONG))
    assert message_tokens([]) == 0
    full = message_tokens(messages)
    short = message_tokens(cleared(messages, compaction(9)))
    assert full - short > 40
    feedback = RetryFeedbackPart("Answer again.", retry=RetryInfo("model_retry"))
    assert message_tokens([*messages, ModelRequest(parts=[feedback])]) > full


def test_what_a_model_thought_is_not_counted_in_what_a_request_adds() -> None:
    thought = ModelResponse(parts=[ThinkingPart(content="x" * 4000)])
    assert message_tokens([thought]) == message_tokens([ModelResponse(parts=[])])
