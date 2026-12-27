"""A name nobody chose stands in until a chat is named, and a name chosen always wins (ADR-0123)."""

from artifactr.core import (
    CommitResult,
    CreateThread,
    Recorded,
    RenameThread,
    State,
    Thread,
    ThreadCreated,
    ThreadRenamed,
    UserActor,
    commit,
)

ALICE = UserActor(id="alice", name="Alice")


def _rename(state: State, title: str, *, only_if_standing_in: bool = False) -> CommitResult:
    command = RenameThread(thread_id="t1", title=title, only_if_standing_in=only_if_standing_in)
    return commit(command, state, actor=ALICE)


def _state(title: str, *, stand_in: bool) -> State:
    return State(threads={"t1": Thread(id="t1", title=title, stand_in=stand_in)})


def test_a_chat_started_with_a_stand_in_says_so_in_its_event_and_its_state() -> None:
    result = commit(
        CreateThread(thread_id="t1", title="how do I", stand_in=True),
        State(threads={"t1": None}),
        actor=ALICE,
    )
    assert result.events == (ThreadCreated(thread_id="t1", title="how do I", stand_in=True),)
    [thread] = result.threads
    assert (thread.stand_in, thread.standing_in) == (True, True)


def test_a_chat_started_with_a_name_someone_chose_does_not() -> None:
    result = commit(
        CreateThread(thread_id="t1", title="Incident 7"), State(threads={"t1": None}), actor=ALICE
    )
    assert result.events == (ThreadCreated(thread_id="t1", title="Incident 7"),)
    [thread] = result.threads
    assert (thread.stand_in, thread.standing_in) == (False, False)


def test_a_chat_with_no_title_stands_in_too_even_if_it_never_said_so() -> None:
    assert Thread(id="t1").standing_in
    assert Thread(id="t1", title="Old chat").standing_in is False


def test_a_chat_from_before_this_is_left_alone() -> None:
    thread = Thread.model_validate({"id": "t1", "title": "Quick question"})
    assert (thread.stand_in, thread.standing_in) == (False, False)
    assert (
        ThreadCreated.model_validate(
            {"type": "thread_created", "thread_id": "t1", "title": "x"}
        ).stand_in
        is False
    )


def test_a_rename_that_only_if_standing_in_names_a_standing_in_chat_and_ends_it() -> None:
    result = _rename(_state("how do I", stand_in=True), "Convert CSV", only_if_standing_in=True)
    assert result.events == (
        ThreadRenamed(thread_id="t1", title="Convert CSV", previous="how do I"),
    )
    [thread] = result.threads
    assert (thread.title, thread.stand_in) == ("Convert CSV", False)


def test_a_rename_that_only_if_standing_in_changes_nothing_once_someone_named_it() -> None:
    result = _rename(_state("Mine", stand_in=False), "Convert CSV", only_if_standing_in=True)
    assert (result.events, result.threads) == ((), ())
    assert isinstance(result.outcome, Recorded)


def test_a_rename_that_only_if_standing_in_names_a_chat_with_no_title() -> None:
    result = _rename(_state("", stand_in=False), "Convert CSV", only_if_standing_in=True)
    assert [thread.title for thread in result.threads] == ["Convert CSV"]


def test_a_persons_rename_to_the_words_it_stands_in_with_is_a_choice_and_ends_it() -> None:
    # It records a rename, which nothing did before: so the application's own, which comes after,
    # finds the chat named.
    state = _state("how do I", stand_in=True)
    result = _rename(state, "how do I")
    assert result.events == (ThreadRenamed(thread_id="t1", title="how do I", previous="how do I"),)
    [thread] = result.threads
    assert thread.stand_in is False
    after = _rename(State(threads={"t1": thread}), "Convert CSV", only_if_standing_in=True)
    assert (after.events, after.threads) == ((), ())


def test_the_same_words_still_record_nothing_where_the_name_was_chosen() -> None:
    assert _rename(_state("Mine", stand_in=False), "Mine").events == ()
