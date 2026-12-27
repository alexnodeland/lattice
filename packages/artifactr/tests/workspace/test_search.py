"""What was said in a chat is found by its words, the same on every storage (ADR-0121).

Every test runs on memory, SQLite and PostgreSQL, with and without row-level security. A query is
text and never syntax; a thing said is found as the log shows it, and a result whose text names
what is hidden from the reader is not found.
"""

import threading
from typing import Any

import pytest
from pydantic import JsonValue

from artifactr.core import (
    MAX_QUERY,
    MAX_SAID,
    MOST_HITS,
    AgentActor,
    AnswerDeferred,
    CreateThread,
    DeferredRequest,
    RunPaused,
    RunStarted,
    Searched,
    TenantId,
    ToolCalled,
    ToolReturned,
    UserActor,
    ValidationFailed,
    Visibility,
    WorkspaceId,
)
from artifactr.core.actors import Actor
from artifactr.core.said import Search, extract_of
from artifactr.workspace import Storage, Workspace, Workspaces
from tests.artifact_types import Note
from tests.workspace.conftest import ALICE

BOB = UserActor(id="bob", name="Bob")
RUN = "run_1"


async def _say(ws: Workspace, thread_id: str, *texts: str) -> list[int]:
    """Post each text as a message; the ``seq`` of each."""
    return [(await ws.post_message(thread_id, text)).seq or 0 for text in texts]


async def _tool(
    ws: Workspace,
    thread_id: str,
    name: str,
    summary: str,
    whole: str | None = None,
    *,
    call: str = "c1",
    artifact_id: str | None = None,
) -> int:
    """Record a tool's call and its result, as the thread's agent; the result's ``seq``."""
    agent = ws.as_actor(AgentActor(thread_id=thread_id, run_id=RUN, on_behalf_of=ALICE))
    if await agent.runs(thread_id=thread_id, status="running") == []:
        await agent.record(RunStarted(run_id=RUN, thread_id=thread_id))
    named = {
        "run_id": RUN,
        "thread_id": thread_id,
        "tool_call_id": call,
        "artifact_id": artifact_id,
    }
    await agent.record(ToolCalled.model_validate({**named, "tool_name": name}))
    returned = ToolReturned.model_validate(
        {**named, "tool_name": name, "status": "ok", "summary": summary}
    )
    return (await agent.record(returned, whole=whole)).seq or 0


async def _found(ws: Workspace, thread_id: str, query: str, limit: int = 10) -> list[str]:
    """The extracts of what a search finds, in order."""
    return [hit.extract for hit in (await ws.search(thread_id, query, limit=limit)).hits]


@pytest.fixture
async def thread(ws: Workspace) -> str:
    return (await ws.create_thread("Planning")).id


# ─── what a word is ───────────────────────────────────────────────────────────


async def test_a_word_finds_what_has_it_in_any_case_and_without_its_accent(
    ws: Workspace, thread: str
) -> None:
    await _say(ws, thread, "Please send the Invoice", "Un café au lait", "Nothing here")
    assert await _found(ws, thread, "invoice") == ["Please send the Invoice"]
    assert await _found(ws, thread, "INVOICE") == ["Please send the Invoice"]
    assert await _found(ws, thread, "cafe") == ["Un café au lait"]
    assert await _found(ws, thread, "CAFÉ") == ["Un café au lait"]


async def test_the_last_word_also_matches_as_a_beginning_and_no_other_does(
    ws: Workspace, thread: str
) -> None:
    await _say(ws, thread, "the invoice for the meeting", "the invoices of the year")
    assert await _found(ws, thread, "invoic") == [
        "the invoices of the year",
        "the invoice for the meeting",
    ]
    assert await _found(ws, thread, "invoice meet") == ["the invoice for the meeting"]
    assert await _found(ws, thread, "invoic meeting") == [], "only the last is a beginning"


async def test_every_word_must_be_there_in_any_order(ws: Workspace, thread: str) -> None:
    await _say(ws, thread, "the budget for may", "the budget for june", "may was cold")
    assert await _found(ws, thread, "may budget") == ["the budget for may"]
    assert await _found(ws, thread, "budget") == ["the budget for june", "the budget for may"]


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("X-1200", "part X-1200 is late"),
        ("1200", "part X-1200 is late"),
        ("usr local", "run /usr/local/bin/tool"),
        ("foo_bar", "set foo_bar to 1"),
        ("bar", "set foo_bar to 1"),
        ("a b", "a@b.co wrote"),
    ],
)
async def test_words_are_runs_of_letters_and_digits(
    ws: Workspace, thread: str, query: str, text: str
) -> None:
    await _say(ws, thread, text, "something else entirely")
    assert await _found(ws, thread, query) == [text]


# ─── a query is text and never syntax ─────────────────────────────────────────

CORPUS = [
    "the quick brown fox",
    "invoice 42 is due",
    "OR AND NOT NEAR",
    'say "hello" to col:on',
    "50% off, 100%_done",
    "path C:\\temp\\file",
]


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ('"', ['say "hello" to col:on']),
        ('"hello', ['say "hello" to col:on']),
        ("OR", ["OR AND NOT NEAR"]),
        ("AND OR", ["OR AND NOT NEAR"]),
        ("-fox", ["the quick brown fox"]),
        ("NEAR(quick fox)", []),
        ("quick OR fox", []),
        ("quick*", ["the quick brown fox"]),
        ("col:on", ['say "hello" to col:on']),
        ("*", []),
        ("(", []),
        ("50%", ["50% off, 100%_done"]),
        ("%", ["50% off, 100%_done"]),
        ("_", ["50% off, 100%_done"]),
        ("\\", ["path C:\\temp\\file"]),
        ("C:\\temp", ["path C:\\temp\\file"]),
        ("'; DROP TABLE artifactr_said; --", []),
        ("{", []),
        ("a:b:c", []),
        ("^fox", ["the quick brown fox"]),
    ],
)
async def test_a_query_is_text_and_never_syntax(
    ws: Workspace, thread: str, query: str, found: list[str]
) -> None:
    await _say(ws, thread, *CORPUS)
    assert await _found(ws, thread, query) == found


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("本語", "日本語のテキスト"),
        ("ice", "the invoice"),
        ("-12/C", "part AB-12/C"),
        ("%_", "100%_done"),
        ("ГОВОР", "ДОГОВОР№12"),
    ],
)
async def test_where_no_row_has_the_words_the_query_is_looked_for_as_typed(
    ws: Workspace, thread: str, query: str, text: str
) -> None:
    await _say(ws, thread, text, "5 other words", "x y")
    assert await _found(ws, thread, query) == [text]


async def test_a_percent_or_an_underscore_is_looked_for_as_what_it_is(
    ws: Workspace, thread: str
) -> None:
    await _say(ws, thread, "one", "two", "ten percent%", "snake_case")
    assert await _found(ws, thread, "%") == ["ten percent%"]
    assert await _found(ws, thread, "_") == ["snake_case"]


# ─── order, pages, limits ─────────────────────────────────────────────────────


async def test_the_best_match_comes_first_and_the_newer_first_among_equals(
    ws: Workspace, thread: str
) -> None:
    long = "please remember that we talked about the invoice for a long time yesterday"
    await _say(ws, thread, long, "invoice", "budget", "budget")
    assert await _found(ws, thread, "invoice") == ["invoice", long]
    hits = (await ws.search(thread, "budget")).hits
    assert [hit.seq for hit in hits] == sorted((hit.seq for hit in hits), reverse=True)
    assert len(hits) == 2


async def test_pages_go_on_where_the_last_one_ended_and_the_last_has_no_next(
    ws: Workspace, thread: str
) -> None:
    seqs = await _say(ws, thread, *["alpha"] * 12, "other")
    alphas = seqs[:12][::-1]
    first = await ws.search(thread, "alpha", limit=5)
    assert [hit.seq for hit in first.hits] == alphas[:5]
    assert first.next is not None
    second = await ws.search(thread, "alpha", limit=5, before=first.next)
    assert [hit.seq for hit in second.hits] == alphas[5:10]
    assert second.next is not None
    third = await ws.search(thread, "alpha", limit=5, before=second.next)
    assert [hit.seq for hit in third.hits] == alphas[10:]
    assert third.next is None
    typed = await ws.search(thread, "lph", limit=5)
    assert typed.next is not None
    assert [hit.seq for hit in typed.hits] == alphas[:5], "as typed pages too"
    rest = await ws.search(thread, "lph", limit=50, before=typed.next)
    assert [hit.seq for hit in rest.hits] == alphas[5:]
    assert rest.next is None


async def test_what_is_written_elsewhere_between_two_pages_changes_neither_them_nor_next(
    ws: Workspace, thread: str
) -> None:
    """A score is of the row alone: another chat's words move none, as a ranking over the whole
    database would (artifactr ADR-0121)."""
    await _say(ws, thread, *["alpha " * n + "filler " * (6 - n) for n in (1, 3, 2, 3, 1, 2, 3, 1)])

    async def paged(*, noisy: bool) -> list[tuple[tuple[int, ...], str | None]]:
        got: list[tuple[tuple[int, ...], str | None]] = []
        before = None
        while True:
            page = await ws.search(thread, "alpha", limit=2, before=before)
            got.append((tuple(hit.seq for hit in page.hits), page.next))
            if page.next is None:
                return got
            before = page.next
            if noisy:
                other = (await ws.create_thread(f"Other {len(got)}")).id
                await _say(ws, other, *["alpha alpha alpha alpha " * 4] * 5)

    quiet = await paged(noisy=False)
    assert await paged(noisy=True) == quiet
    assert len(quiet) == 4


async def test_a_page_that_ends_exactly_with_the_matches_has_no_next(
    ws: Workspace, thread: str
) -> None:
    await _say(ws, thread, "alpha", "alpha")
    page = await ws.search(thread, "alpha", limit=2)
    assert (len(page.hits), page.next) == (2, None)


@pytest.mark.parametrize(
    ("query", "limit", "before"),
    [
        ("", 10, None),
        ("   ", 10, None),
        ("x" * (MAX_QUERY + 1), 10, None),
        ("x", 0, None),
        ("x", MOST_HITS + 1, None),
        ("x", 10, "nonsense"),
        ("x", 10, "w.nope.3"),
        ("x", 10, "q.1.0.3"),
        ("x", 10, "w.nan.3"),
        ("x", 10, "w.inf.3"),
        ("x", 10, "t.-inf.3"),
        ("x", 10, "w.-0.5.3"),
        ("x", 10, "w.0.5.-3"),
        ("x", 10, "w.0.5.9223372036854775808"),
        ("x", 10, "w.0.5.99999999999999999999999"),
        ("a\x00b", 10, None),
    ],
)
async def test_a_query_that_is_empty_or_too_long_or_a_page_out_of_range_is_refused(
    ws: Workspace, thread: str, query: str, limit: int, before: str | None
) -> None:
    with pytest.raises(ValidationFailed):
        await ws.search(thread, query, limit=limit, before=before)


# ─── what a hit says ──────────────────────────────────────────────────────────


async def test_a_hit_says_who_said_it_when_and_in_which_run(ws: Workspace, thread: str) -> None:
    [seq] = await _say(ws, thread, "the launch is on Tuesday")
    notice = await ws.post_message(thread, "Tuesday is a holiday", kind="notice")
    result = await _tool(ws, thread, "web_fetch", "Tuesday: the hall is free", whole="Tuesday x")
    page = await ws.search(thread, "tuesday")
    by_seq = {hit.seq: hit for hit in page.hits}
    assert set(by_seq) == {seq, notice.seq or 0, result}
    assert (by_seq[seq].kind, by_seq[seq].actor, by_seq[seq].tool) == ("message", ALICE, None)
    assert by_seq[notice.seq or 0].kind == "notice"
    assert (by_seq[result].kind, by_seq[result].tool, by_seq[result].run_id) == (
        "result",
        "web_fetch",
        RUN,
    )
    assert isinstance(by_seq[result].actor, AgentActor)
    assert by_seq[seq].ts <= by_seq[result].ts


async def test_an_extract_is_of_at_most_300_characters_around_the_first_match(
    ws: Workspace, thread: str
) -> None:
    text = "lorem ipsum " * 100 + "needle " + "dolor sit " * 100
    await _say(ws, thread, text)
    [hit] = (await ws.search(thread, "needle")).hits
    assert len(hit.extract) == 300
    assert [hit.extract[a:b] for a, b in hit.matches] == ["needle"]


async def test_every_match_in_an_extract_has_its_offsets_and_no_markup_is_added(
    ws: Workspace, thread: str
) -> None:
    await _say(ws, thread, "Budget for May, and the budget for June")
    [hit] = (await ws.search(thread, "budget")).hits
    assert hit.extract == "Budget for May, and the budget for June"
    assert [hit.extract[a:b] for a, b in hit.matches] == ["Budget", "budget"]
    [typed] = (await ws.search(thread, "et for")).hits
    assert [typed.extract[a:b] for a, b in typed.matches] == ["et for", "et for"]


# ─── what a tool returned ─────────────────────────────────────────────────────


async def test_a_result_the_log_cut_at_2000_characters_is_found_by_a_word_at_50000(
    ws: Workspace, thread: str
) -> None:
    whole = "filler " * 7100 + "zebrafish " + "more " * 100
    assert whole.index("zebrafish") > 49_000
    seq = await _tool(ws, thread, "web_fetch", whole[:2000], whole)
    assert [hit.seq for hit in (await ws.search(thread, "zebrafish")).hits] == [seq]
    [logged] = [e for e in await ws.read(threads=[thread]) if e.seq == seq]
    assert isinstance(logged.event, ToolReturned)
    assert "zebrafish" not in logged.event.summary, "the log has only the cut"


async def test_a_result_is_kept_up_to_100000_characters(ws: Workspace, thread: str) -> None:
    whole = "word " * 30_000 + "beyond"
    await _tool(ws, thread, "web_fetch", whole[:2000], whole)
    assert await _found(ws, thread, "beyond") == []
    assert len(await _found(ws, thread, "word")) == 1


async def test_a_result_with_no_whole_text_is_found_by_the_logs_cut(
    ws: Workspace, thread: str
) -> None:
    seq = await _tool(ws, thread, "web_fetch", "the cut says gazelle")
    assert [hit.seq for hit in (await ws.search(thread, "gazelle")).hits] == [seq]


async def test_what_the_search_tools_return_is_not_found_by_a_later_search(
    ws: Workspace, thread: str
) -> None:
    for call, name in enumerate(("search_conversation", "read_conversation", "read_summaries")):
        await _tool(ws, thread, name, "a record of gazelle", call=f"s{call}")
    await _tool(ws, thread, "web_fetch", "a page about gazelle", call="f1")
    assert [hit.tool for hit in (await ws.search(thread, "gazelle")).hits] == ["web_fetch"]


async def test_a_nul_character_in_a_result_is_dropped_and_the_rest_found(
    ws: Workspace, thread: str
) -> None:
    await _tool(ws, thread, "web_fetch", "binary", "before\x00after kookaburra")
    assert len(await _found(ws, thread, "kookaburra")) == 1
    assert len(await _found(ws, thread, "beforeafter")) == 1


async def test_something_empty_says_nothing(ws: Workspace, thread: str) -> None:
    await _tool(ws, thread, "web_fetch", "", "  \n ")
    assert await ws.said(thread, around=1, limit=50) == []


async def test_a_persons_answer_to_the_agents_questions_is_found_as_an_answer(
    ws: Workspace, thread: str
) -> None:
    agent = ws.as_actor(AgentActor(thread_id=thread, run_id=RUN, on_behalf_of=ALICE))
    await agent.record(RunStarted(run_id=RUN, thread_id=thread))
    question: dict[str, JsonValue] = {
        "questions": [
            {
                "question": "Which day?",
                "header": "Day",
                "options": [{"label": "Monday"}, {"label": "Tuesday"}],
                "other": True,
            }
        ]
    }
    asked = DeferredRequest(tool_call_id="q1", tool_name="ask_user", kind="question", args=question)
    await agent.record(RunPaused(run_id=RUN, thread_id=thread, requests=(asked,)))
    given = AnswerDeferred(
        run_id=RUN, tool_call_id="q1", answer={"answers": [{"other": "Whenever the crane is free"}]}
    )
    answered = await ws.commit(given)
    assert answered.seq is not None
    [hit] = (await ws.search(thread, "crane")).hits
    assert (hit.kind, hit.seq, hit.actor) == ("answer", answered.seq, ALICE)
    assert hit.extract == "Whenever the crane is free"


# ─── what was said around ─────────────────────────────────────────────────────


async def test_what_was_said_around_one_is_read_in_order(ws: Workspace, thread: str) -> None:
    seqs = await _say(ws, thread, *[f"line {n}" for n in range(1, 11)])
    around = await ws.said(thread, around=seqs[5], limit=4)
    assert [line.seq for line in around] == seqs[3:7]
    assert [line.text for line in around] == ["line 4", "line 5", "line 6", "line 7"]
    assert (around[0].kind, around[0].actor) == ("message", ALICE)
    start = await ws.said(thread, around=seqs[0], limit=5)
    assert [line.seq for line in start] == seqs[0:3], "what there is, where the start is near"
    end = await ws.said(thread, around=seqs[-1], limit=6)
    assert [line.seq for line in end] == seqs[-4:]
    assert [line.seq for line in await ws.said(thread, around=0, limit=3)] == seqs[:2]


async def test_what_was_said_around_is_whole_and_says_the_tool(ws: Workspace, thread: str) -> None:
    seq = await _tool(ws, thread, "web_fetch", "cut", "the whole " * 500)
    [line] = await ws.said(thread, around=seq, limit=1)
    assert (line.tool, line.run_id, len(line.text)) == ("web_fetch", RUN, len("the whole " * 500))


@pytest.mark.parametrize(("around", "limit"), [(1, 0), (1, MOST_HITS + 1), (-1, 10)])
async def test_said_refuses_a_limit_out_of_range_and_a_negative_seq(
    ws: Workspace, thread: str, around: int, limit: int
) -> None:
    with pytest.raises(ValidationFailed):
        await ws.said(thread, around=around, limit=limit)


async def test_a_missing_thread_has_nothing_said(ws: Workspace) -> None:
    assert await ws.search("thr_nowhere", "anything") == Searched()
    assert await ws.said("thr_nowhere", around=1) == []


async def test_what_was_said_in_one_thread_is_not_found_from_another(
    ws: Workspace, thread: str
) -> None:
    other = (await ws.create_thread("Other")).id
    await _say(ws, thread, "the secret word is gazelle")
    await _say(ws, other, "the other word is okapi")
    assert await _found(ws, other, "gazelle") == []
    assert await _found(ws, other, "okapi") == ["the other word is okapi"]


# ─── what is hidden ───────────────────────────────────────────────────────────

HIDDEN_ARTIFACT = "a_hidden"
HIDDEN_THREAD = "thr_closed"


async def _hide(tenant_id: TenantId, workspace_id: WorkspaceId, actor: Actor) -> Visibility:
    """Hide a chat and an artifact from Bob, and from an agent acting for him."""
    del tenant_id, workspace_id
    on_behalf = getattr(actor, "on_behalf_of", None)
    if actor == BOB or on_behalf == BOB:
        return Visibility(
            threads=frozenset({HIDDEN_THREAD}), artifacts=frozenset({HIDDEN_ARTIFACT})
        )
    return Visibility()


@pytest.fixture
async def alice_and_bob(storage: Storage) -> tuple[Workspace, Workspace, str]:
    workspaces = Workspaces(storage, types=[Note], hidden=_hide)
    alice = await workspaces.open("acme", "w1", actor=ALICE)
    await alice.create(Note(text="the budget"), artifact_id=HIDDEN_ARTIFACT)
    thread = (await alice.create_thread("Open")).id
    return alice, alice.as_actor(BOB), thread


async def test_a_restricted_chat_answers_as_a_missing_one(
    alice_and_bob: tuple[Workspace, Workspace, str],
) -> None:
    alice, bob, _ = alice_and_bob
    await alice.commit(CreateThread(thread_id=HIDDEN_THREAD))
    await _say(alice, HIDDEN_THREAD, "the plan is gazelle")
    assert await _found(alice, HIDDEN_THREAD, "gazelle") == ["the plan is gazelle"]
    assert await bob.search(HIDDEN_THREAD, "gazelle") == Searched()
    assert await bob.said(HIDDEN_THREAD, around=1) == await bob.said("thr_nowhere", around=1)
    for query in ("gazelle", "zzzz", "%"):
        assert await bob.search(HIDDEN_THREAD, query) == await bob.search("thr_nowhere", query)


async def test_a_message_that_quotes_a_hidden_artifact_is_as_the_log_shows_it(
    alice_and_bob: tuple[Workspace, Workspace, str],
) -> None:
    alice, bob, thread = alice_and_bob
    text = f"please read {HIDDEN_ARTIFACT} about the budget"
    await _say(alice, thread, text)
    shown = [getattr(e.event, "content", None) for e in await bob.read(threads=[thread])]
    assert text in shown
    assert await _found(bob, thread, "budget") == [text]


async def test_a_result_about_a_hidden_artifact_is_not_found_nor_one_that_names_it_beyond_the_cut(
    alice_and_bob: tuple[Workspace, Workspace, str],
) -> None:
    alice, bob, thread = alice_and_bob
    about = await _tool(
        alice, thread, "read_artifact", "the budget is 40", artifact_id=HIDDEN_ARTIFACT
    )
    beyond = "the budget has a total " + "filler " * 400 + f"copied from {HIDDEN_ARTIFACT}"
    assert HIDDEN_ARTIFACT not in beyond[:2000]
    far = await _tool(alice, thread, "web_fetch", beyond[:2000], beyond, call="c2")
    plain = await _tool(alice, thread, "web_fetch", "the budget is shared", call="c3")
    [logged] = [e for e in await bob.read(threads=[thread]) if e.seq == far]
    assert isinstance(logged.event, ToolReturned)
    assert logged.event.summary == beyond[:2000], "the log's cut does not name it"
    assert {about, far, plain} <= {hit.seq for hit in (await alice.search(thread, "budget")).hits}
    assert [hit.seq for hit in (await bob.search(thread, "budget")).hits] == [plain]
    seqs = [line.seq for line in await bob.said(thread, around=about, limit=50)]
    assert about not in seqs
    assert far not in seqs
    assert plain in seqs


async def test_nothing_says_how_many_were_left_out_a_page_is_full_and_the_last_is_the_end(
    alice_and_bob: tuple[Workspace, Workspace, str],
) -> None:
    alice, bob, thread = alice_and_bob
    shown: list[int] = []
    for number in range(6):
        await _tool(
            alice,
            thread,
            "read_artifact",
            f"budget {number}",
            artifact_id=HIDDEN_ARTIFACT,
            call=f"h{number}",
        )
        shown += await _say(alice, thread, f"budget talk {number}")
    got: list[int] = []
    page = await bob.search(thread, "budget", limit=2)
    while True:
        got += [hit.seq for hit in page.hits]
        if page.next is None:
            break
        assert len(page.hits) == 2, "a page is short only at the end"
        page = await bob.search(thread, "budget", limit=2, before=page.next)
    assert sorted(got) == sorted(shown)
    assert len((await alice.search(thread, "budget", limit=50)).hits) == 12


async def test_what_only_hidden_results_have_is_not_found_even_as_typed(
    alice_and_bob: tuple[Workspace, Workspace, str],
) -> None:
    alice, bob, thread = alice_and_bob
    await _tool(alice, thread, "read_artifact", "ledger:7-X/9", artifact_id=HIDDEN_ARTIFACT)
    assert len((await alice.search(thread, "7-X/9")).hits) == 1
    assert await bob.search(thread, "7-X/9") == Searched()
    assert await bob.search(thread, "ledger") == Searched()


async def test_a_result_as_long_as_a_row_keeps_is_withheld_from_anyone_with_a_hidden_artifact(
    alice_and_bob: tuple[Workspace, Workspace, str],
) -> None:
    alice, bob, thread = alice_and_bob
    full = "ledger " * 14_286  # 100,002 characters, of which a row keeps 100,000
    assert len(full) > MAX_SAID
    long = await _tool(alice, thread, "web_fetch", "ledger", full + HIDDEN_ARTIFACT, call="c1")
    short = await _tool(alice, thread, "web_fetch", "ledger", "ledger " * 14_000, call="c2")
    assert {long, short} <= {hit.seq for hit in (await alice.search(thread, "ledger")).hits}
    assert [hit.seq for hit in (await bob.search(thread, "ledger")).hits] == [short]
    around = {line.seq for line in await bob.said(thread, around=long, limit=10)}
    assert (long in around, short in around) == (False, True)


async def test_what_is_hidden_costs_a_read_for_every_fifty_one_rows_and_not_for_every_hit(
    alice_and_bob: tuple[Workspace, Workspace, str],
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice, bob, thread = alice_and_bob
    visible = await _tool(alice, thread, "web_fetch", "ledger", "ledger fine", call="v")
    for number in range(120):
        await _tool(
            alice, thread, "web_fetch", "ledger", f"ledger {HIDDEN_ARTIFACT}", call=f"h{number}"
        )
    rounds: list[int] = []
    real = storage.search

    async def counted(*args: Any, **named: Any) -> Any:
        rounds.append(named["limit"])
        return await real(*args, **named)

    monkeypatch.setattr(storage, "search", counted)
    assert [hit.seq for hit in (await bob.search(thread, "ledger", limit=1)).hits] == [visible]
    assert rounds == [51, 51, 51]


async def test_the_extracts_are_made_off_the_event_loop(
    alice_and_bob: tuple[Workspace, Workspace, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    alice, _, thread = alice_and_bob
    await _tool(alice, thread, "web_fetch", "ledger", "ledger " * 20, call="c1")
    threads: list[bool] = []
    real = extract_of

    def spied(text: str, search: Search) -> tuple[str, tuple[tuple[int, int], ...], int]:
        threads.append(threading.current_thread() is threading.main_thread())
        return real(text, search)

    monkeypatch.setattr("artifactr.workspace.workspace.extract_of", spied)
    assert (await alice.search(thread, "ledger")).hits
    assert threads == [False]
