"""Renaming a chat: the title's rules, the event that keeps the old name, and what does nothing."""

import pytest
from pydantic import ValidationError

from artifactr.commands import ARGUMENTS
from artifactr.core import (
    THREAD_TITLE_MAX,
    Actor,
    CommitResult,
    NotFound,
    Recorded,
    RenameThread,
    State,
    Thread,
    ThreadRenamed,
    UserActor,
    commit,
    needs,
)

ALICE = UserActor(id="alice", name="Alice")


def _state(title: str = "Quick question") -> State:
    return State(threads={"t1": Thread(id="t1", title=title)})


def _rename(title: str, state: State | None = None, actor: Actor = ALICE) -> CommitResult:
    return commit(RenameThread(thread_id="t1", title=title), state or _state(), actor=actor)


def test_a_rename_records_the_new_name_beside_the_old_one() -> None:
    result = _rename("Launch plan")
    assert result.events == (
        ThreadRenamed(thread_id="t1", title="Launch plan", previous="Quick question"),
    )
    assert [thread.title for thread in result.threads] == ["Launch plan"]
    assert isinstance(result.outcome, Recorded)


def test_a_rename_of_an_untitled_chat_keeps_an_empty_old_name() -> None:
    [event] = _rename("Launch plan", _state("")).events
    assert isinstance(event, ThreadRenamed)
    assert event.previous == ""


def test_the_same_name_records_nothing_as_the_same_mode_doesnt() -> None:
    result = _rename("Quick question")
    assert (result.events, result.threads) == ((), ())
    assert isinstance(result.outcome, Recorded)


def test_a_name_that_only_differs_in_its_whitespace_is_the_same_name() -> None:
    assert _rename("  Quick \n question ").events == ()


def test_a_name_is_one_line() -> None:
    assert RenameThread(thread_id="t1", title="  Launch \n\t plan  ").title == "Launch plan"


def test_a_name_is_as_long_as_a_chat_started_by_its_first_line_gets() -> None:
    assert RenameThread(thread_id="t1", title="x" * THREAD_TITLE_MAX).title == "x" * 80
    with pytest.raises(ValidationError):
        RenameThread(thread_id="t1", title="x" * (THREAD_TITLE_MAX + 1))


def test_the_length_is_that_of_the_name_as_it_is_written_as_the_arguments_count_it() -> None:
    padded = "x" * 40 + " \n " * 20 + "y" * 39
    assert len(padded) > THREAD_TITLE_MAX
    with pytest.raises(ValidationError):
        RenameThread(thread_id="t1", title=padded)
    with pytest.raises(ValidationError):
        ARGUMENTS["artifactr.rename_thread"].model_validate({"thread_id": "t1", "title": padded})


@pytest.mark.parametrize("title", ["", "   ", "\n\t"])
def test_a_name_is_never_empty(title: str) -> None:
    with pytest.raises(ValidationError):
        RenameThread(thread_id="t1", title=title)


def test_a_name_is_text() -> None:
    with pytest.raises(ValidationError):
        RenameThread.model_validate({"thread_id": "t1", "title": 5})


def test_a_missing_chat_is_not_found() -> None:
    state = State(threads={"t9": None})  # looked for, and not there
    with pytest.raises(NotFound):
        commit(RenameThread(thread_id="t9", title="x"), state, actor=ALICE)


def test_a_rename_needs_its_thread_alone() -> None:
    wanted = needs(RenameThread(thread_id="t1", title="x"), actor=ALICE)
    assert wanted.threads == frozenset({"t1"})
    assert wanted.artifacts == wanted.messages == wanted.proposals == wanted.runs == frozenset()


def test_the_catalog_says_the_greatest_length_core_does() -> None:
    schema = ARGUMENTS["artifactr.rename_thread"].model_json_schema()
    assert schema["properties"]["title"]["maxLength"] == THREAD_TITLE_MAX
