"""What an event says, and what a query means, without any storage (artifactr ADR-0121)."""

import pytest
from pydantic import JsonValue

from artifactr.core import (
    MAX_SAID,
    SEARCH_TOOLS,
    MessagePosted,
    RunStarted,
    ToolReturned,
    accents,
    answer_text,
    extract_of,
    fold,
    said_by,
    score_of,
    search_of,
    words_of,
)


def _result(summary: str, tool: str = "web_fetch") -> ToolReturned:
    return ToolReturned(
        run_id="run_1",
        thread_id="thr_1",
        tool_call_id="c1",
        tool_name=tool,
        status="ok",
        summary=summary,
    )


def _message(content: str, kind: str = "message") -> MessagePosted:
    return MessagePosted.model_validate(
        {"thread_id": "thr_1", "message_id": "m1", "content": content, "kind": kind}
    )


def test_a_message_a_notice_and_a_result_are_said_and_a_run_starting_is_not() -> None:
    events = (
        _message("hello"),
        _message("careful", "notice"),
        RunStarted(run_id="run_1", thread_id="thr_1"),
        _result("a page"),
    )
    assert [(s.event, s.kind, s.text) for s in said_by(events)] == [
        (0, "message", "hello"),
        (1, "notice", "careful"),
        (3, "result", "a page"),
    ]


def test_a_result_is_the_whole_text_where_the_tool_gave_it() -> None:
    [said] = said_by((_result("cut"),), whole="the whole of it")
    assert said.text == "the whole of it"


@pytest.mark.parametrize("tool", sorted(SEARCH_TOOLS))
def test_what_the_tools_that_look_a_chat_up_return_is_not_said(tool: str) -> None:
    assert said_by((_result("found", tool),)) == ()


def test_a_nul_is_dropped_a_blank_is_nothing_and_the_most_is_kept() -> None:
    assert [s.text for s in said_by((_message("a\x00b"),))] == ["ab"]
    assert said_by((_message(" \n\t "),)) == ()
    assert said_by((_message("\x00"),)) == ()
    [long] = said_by((_message("x" * (MAX_SAID + 5)),))
    assert len(long.text) == MAX_SAID


def test_a_word_is_a_run_of_letters_and_digits_folded() -> None:
    assert words_of("Hello, Wörld! X-1200 foo_bar") == ("hello", "world", "x", "1200", "foo", "bar")
    assert words_of("Café Ñandú ÀÉÎ") == ("cafe", "nandu", "aei")
    assert words_of("%_*\\") == ()


def test_only_the_accents_of_latin_1_are_folded_and_in_step_with_the_database() -> None:
    letters, plain = accents()
    assert len(letters) == len(plain) == 27
    assert fold("ÿ") == "y"
    assert fold("ø") == "ø", "it has no accent to take off"
    assert all(ord(letter) < 0x100 for letter in letters)


def test_a_query_is_its_words_and_what_was_typed() -> None:
    search = search_of("  The Launch ")
    assert (search.words, search.typed, search.as_typed) == (("the", "launch"), "The Launch", False)
    assert search_of("x", as_typed=True).as_typed


def test_an_extract_is_up_to_300_characters_around_the_first_match_with_the_matches() -> None:
    text = "alpha " * 200 + "needle " + "omega " * 200
    shown, matches, _ = extract_of(text, search_of("needle"))
    assert len(shown) == 300
    assert [shown[a:b] for a, b in matches] == ["needle"]
    short, found, _ = extract_of("a needle here, and a Needle there", search_of("needle"))
    assert short == "a needle here, and a Needle there"
    assert [short[a:b] for a, b in found] == ["needle", "Needle"]


def test_the_last_word_matches_a_beginning_and_a_match_past_the_end_is_not_shown() -> None:
    shown, matches, _ = extract_of("the invoice for the invoices", search_of("the invoic"))
    assert [shown[a:b] for a, b in matches] == ["the", "invoice", "the", "invoices"]
    far = "word " * 100 + "needle"
    near, none, _ = extract_of(far, search_of("word"))
    assert len(near) == 300
    assert all(b <= 300 for _, b in none)


def test_as_typed_the_text_is_found_where_it_is_and_with_no_words_it_is_the_beginning() -> None:
    shown, matches, _ = extract_of("ref AB-12/C ok", search_of("-12/c", as_typed=True))
    assert [shown[a:b] for a, b in matches] == ["-12/C"]
    shown, matches, _ = extract_of("nothing to match", search_of("%"))
    assert (shown, matches) == ("nothing to match", ())


def test_an_extract_says_where_in_the_text_it_begins() -> None:
    text = "alpha " * 200 + "needle " + "omega " * 200
    shown, _, start = extract_of(text, search_of("needle"))
    assert text[start : start + 300] == shown
    assert start == text.index("needle") - 100
    assert extract_of("a needle here", search_of("needle"))[2] == 0
    assert extract_of(text, search_of("nowhere"))[2] == 0


def test_a_match_is_marked_where_the_database_found_it_without_any_accent() -> None:
    shown, matches, _ = extract_of("The Dvořák concerto", search_of("dvorak"))
    assert [shown[a:b] for a, b in matches] == ["Dvořák"]


def test_a_long_text_is_not_read_on_past_its_extract() -> None:
    text = "needle " * 20_000
    shown, matches, _ = extract_of(text, search_of("needle"))
    assert len(shown) == 300
    assert len(matches) == 43


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        ("Friday", "Friday"),
        ({"answers": [{"selected": ["Tue", "Wed"]}, {"other": "Soon"}]}, "Tue\nWed\nSoon"),
        ({"reply": "Later", "approved": None, "n": 3}, "Later"),
        ([None, True, 5, "x"], "x"),
        (None, ""),
    ],
)
def test_an_answer_is_the_text_it_holds_in_order(answer: JsonValue, text: str) -> None:
    assert answer_text(answer) == text


@pytest.mark.parametrize(("text", "words"), [("", ["a"]), ("some words", []), ("---", ["a"])])
def test_a_text_without_words_or_a_query_without_any_scores_nothing(
    text: str, words: list[str]
) -> None:
    assert score_of(text, words) == 0.0


def test_a_text_scores_by_the_share_of_its_words_the_query_names() -> None:
    assert score_of("a b c d", ["a", "c"]) == 0.5
    assert score_of("invoice invoices other", ["inv"]) == pytest.approx(2 / 3)
