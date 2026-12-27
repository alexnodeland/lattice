"""A chat that is nearly full compacts by itself, before a turn's first request (ADR-0114).

The model is behind a real client and a gateway that counts what it is sent, so a chat here fills
as one does: by what was said in it. Each test says how many times the model was asked for a
summary, since each one costs what a whole request does.
"""

import asyncio
import itertools
import json
import re
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, override

import httpx2
import pytest
from pydantic_ai import Agent, DeferredToolRequests, FunctionToolset

from artifactr.agent import ArtifactWorkspace, Liveness, Runner, Session
from artifactr.agent.compaction import Cover, grown_old
from artifactr.agent.session import history_chunks
from artifactr.agent.turn_limit import TurnRequestsReached
from artifactr.core import (
    Actor,
    AnswerDeferred,
    Carried,
    CompactThread,
    Envelope,
    RunEnded,
    RunStarted,
    SetFocus,
    SetThreadMode,
    SetThreadSetting,
    StopRun,
    SystemActor,
    Thread,
    ThreadCompacted,
    UndoCompaction,
    UserActor,
    Visibility,
    acting_for,
)
from artifactr.litellm import LiteLLMGateway
from artifactr.sql import SqlStorage, create_schema
from artifactr.workspace import (
    Access,
    InMemoryStorage,
    Limits,
    Storage,
    Workspace,
    Workspaces,
)
from lattice_core.context import ContextWindow, estimate_tokens
from lattice_core.litellm import litellm_model
from lattice_core.settings import (
    COMPACT_AUTO,
    COMPACT_KEEP,
    CONTEXT_MAX,
    KNOWN_SETTINGS,
    TURN_REQUESTS,
    AmountMap,
    FailedRead,
    SettingsDefaults,
    Value,
    context_max,
    registry,
)
from tests.agent.conftest import (
    ALICE,
    KEEPS_LITTLE,
    Gate,
    asking,
    in_words,
    settle,
    started,
)
from tests.agent.test_shown import (
    FAILS,
    LEFT_OUT,
    Step,
    chunks,
    tools_change_once_to_gain_the_lookup,
)
from tests.artifact_types import Checklist, Note
from tests.databases import SQL_BACKENDS, empty_database

BOB = UserActor(id="bob", name="Bob")
MAXIMUM, START, TENTH = 10_000, 8_000, 1_000
"""What the model reads, where 80% of it is, and what a compaction has to be worth."""

LARGE = 100_000
"""What a larger model reads."""

FIXED = 300
"""What the gateway counts for the instructions and the tools."""

ASKS = "<summary-request>"
"""What the request for a summary says, near its end, and nothing a chat keeps does.

With lattice's gateway capability, as an application has it, it is streamed as a turn's is."""

type Writes = Callable[["Room", str], Awaitable[Step]]


def words(number: int, tokens: int) -> str:
    """What someone says in a turn: a sentence to quote, and enough after it to weigh this."""
    return f"Point {number} is settled. " + "word " * round(tokens * 3.6 / 5)


async def summary(_room: "Room", body: str) -> str:
    """What a model writes of what it was sent, and of nothing else: it can't know more."""
    knows = " by someone who earns 100" if "Salaries: 100" in body else ""
    said = dict.fromkeys(re.findall(r"Point \d+ is settled", body))
    lines = [f'goal | A point was made{knows} | "{quote}"' for quote in said]
    if knows:
        lines.append('facts | The pay | "Salaries: 100"')
    return "\n".join(lines)


async def nothing(_room: "Room", _body: str) -> str:
    return "There is nothing I would add."


async def unfounded(_room: "Room", body: str) -> str:
    """Lines whose quotes are in no message, and one that isn't a line.

    It is what a model of 4 billion parameters wrote when this was tried with one: of the lines in
    four answers, the checks kept 0 of 9, 4 of 5, 1 of 5 and 0 of 5.
    """
    points = len(set(re.findall(r"Point \d+ is settled", body)))
    return "\n".join(
        [
            "Here is a summary:",
            *(f'goal | Secret {n} | "We settled point {n}"' for n in range(points)),
        ]
    )


async def fails(_room: "Room", _body: str) -> str:
    return FAILS


async def calls(_room: "Room", _body: str) -> Step:
    return ("read_artifact", {"artifact_id": "n2"})


async def hangs(_room: "Room", _body: str) -> str:
    await asyncio.sleep(60)
    raise AssertionError("nobody waits this long")


def text_of(message: Mapping[str, Any]) -> str:
    content = message.get("content") or ""
    if not isinstance(content, str):
        content = "\n".join(part["text"] for part in content)
    made = [call["function"]["arguments"] for call in message.get("tool_calls") or ()]
    return "\n".join([content, *made])


class Room:
    """A thread, the people in it, and the model that answers it."""

    def __init__(
        self,
        *,
        maximum: int | None = MAXIMUM,
        hidden: Mapping[str, set[str]] | None = None,
        refuses: Callable[[Actor, Access], bool] = lambda _actor, _access: False,
        settings: Any = None,
        storage: Storage | None = None,
        liveness: Liveness | None = None,
        writes: Writes = summary,
        counts: bool = True,
        raises: bool = False,
        small: int | None = None,
        own_model: str | None = "local",
    ) -> None:
        self.maximum, self.hidden, self.refuses = maximum, dict(hidden or {}), refuses
        self.writes, self.counts = writes, counts
        self.sent: list[dict[str, Any]] = []
        self.asked: list[int] = []
        """Which of the requests, from 1, asked for a summary."""

        self.steps: list[Step] = []
        """What the model answers next; "Ok." once there is no more."""

        self.raises, self.small = raises, small
        self.held: Gate | None = None
        """Holds an answer that is no summary, once it is asked for."""

        self.strict = False
        """Whether the model refuses what it can't read, as a provider does."""

        self.thinks, self.says_so = 0, False
        """The tokens it thinks for in each answer, and whether the gateway says they were."""

        self.said = 0
        self.storage = storage or InMemoryStorage()
        self.workspaces = Workspaces(
            self.storage,
            types=[Note, Checklist],
            hidden=self._hidden,
            authorize=self._authorize,
            limits=Limits(
                settings or KEEPS_LITTLE,
                context_max=context_max(("large", "local", "small"), high=1_000_000),
                window_of=self._window,
                own_model=own_model,
            ),
        )
        self.client = httpx2.AsyncClient(transport=httpx2.MockTransport(self._answer))
        tools = FunctionToolset[Session[None]]()

        @tools.tool_plain
        def look_up(tokens: int) -> str:
            """Look something up elsewhere."""
            return "It says 7. " + "row " * round(tokens * 3.6 / 4)

        agent = Agent(
            self._model("local"),
            deps_type=Session[None],
            output_type=[str, DeferredToolRequests],
            toolsets=[tools],
            capabilities=[ArtifactWorkspace(types=[Note, Checklist], ask=True), LiteLLMGateway()],
        )
        self.runner = Runner(agent, app=None, model_for=self._model, liveness=liveness)

    def _model(self, name: str) -> Any:
        return litellm_model(name, api_base="http://gateway", api_key="k", http_client=self.client)

    async def _hidden(self, _tenant: str, _workspace: str, actor: Actor) -> Visibility:
        person = acting_for(actor) or actor
        ids = self.hidden.get(person.id, set()) if isinstance(person, UserActor) else set[str]()
        return Visibility(artifacts=frozenset(ids))

    async def _authorize(
        self, _tenant: str, _workspace: str | None, actor: Actor, access: Access
    ) -> bool:
        return not self.refuses(actor, access)

    async def _window(self, model: str | None) -> ContextWindow:
        most = {"small": self.small, "large": LARGE}.get(model or "", self.maximum)
        return ContextWindow(tokens=most, source=None if most is None else "operator")

    async def _answer(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.sent.append(body)
        number = len(self.sent)
        prompt = FIXED + estimate_tokens(*(text_of(message) for message in body["messages"]))
        if any(ASKS in text_of(message) for message in body["messages"]):
            self.asked.append(number)
            step = await self.writes(self, json.dumps(body["messages"]))
        else:
            if self.held is not None:
                await self.held.wait()
            step = self.steps.pop(0) if self.steps else "Ok."
        if step == FAILS:
            return httpx2.Response(400, json={"error": {"message": "the model fell over"}})
        if self.strict and self.maximum is not None and prompt > self.maximum:
            return httpx2.Response(400, json={"error": {"message": "the prompt is too long"}})
        answered = [*chunks(step, number)]
        if self.thinks:
            thought = {"role": "assistant", "reasoning_content": "Hm."}
            choice = {"index": 0, "delta": thought, "finish_reason": None}
            answered.insert(0, {**answered[0], "choices": [choice]})
        if self.counts:
            wrote = max(5, estimate_tokens(step) if isinstance(step, str) else 0) + self.thinks
            usage: dict[str, Any] = {
                "prompt_tokens": prompt,
                "completion_tokens": wrote,
                "total_tokens": prompt + wrote,
            }
            if self.says_so:
                usage["completion_tokens_details"] = {"reasoning_tokens": self.thinks}
            answered.append({**answered[-1], "choices": [], "usage": usage})
        events = [*(json.dumps(chunk) for chunk in answered), "[DONE]"]
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(f"data: {event}\n\n" for event in events),
        )

    async def as_(self, person: Actor) -> Workspace:
        return await self.workspaces.open("tenant", "ws", actor=person)

    async def open(self) -> "Room":
        self.thread: Thread = await (await self.as_(ALICE)).create_thread("Launch")
        return self

    async def follow(self, *artifacts: str) -> None:
        focus = SetFocus(thread_id=self.thread.id, artifact_ids=artifacts)
        await (await self.as_(ALICE)).commit(focus)

    async def begin(
        self, tokens: int = 1_400, *steps: Step, by: Actor = ALICE, model: str | None = None
    ) -> Any:
        """A turn, begun: someone says so many tokens, and the model answers with these."""
        self.said += 1
        self.steps += steps
        ws, said = await self.as_(by), words(self.said, tokens)
        return started(await self.runner.send(ws, self.thread.id, said, model=model))

    async def turn(self, tokens: int = 1_400, *steps: Step, **how: Any) -> str:
        """A whole turn, and the messages its first request was sent with."""
        sent = len(self.sent)
        await (await self.begin(tokens, *steps, **how)).wait()
        await self.runner.drain()
        first = next(n for n in range(sent + 1, len(self.sent) + 1) if n not in self.asked)
        return json.dumps(self.sent[first - 1]["messages"])

    async def log(self, person: Actor | None = None) -> list[Envelope]:
        ws = await self.as_(person or SystemActor())
        return list(await ws.read(threads=[self.thread.id]))

    async def compactions(self, person: Actor | None = None) -> list[ThreadCompacted]:
        events = [envelope.event for envelope in await self.log(person)]
        return [event for event in events if isinstance(event, ThreadCompacted)]

    async def used(self) -> int:
        fill = (await (await self.as_(ALICE)).thread_context(self.thread.id)).fill
        assert fill.used_tokens is not None
        return fill.used_tokens

    def starts_afresh(self) -> list[int]:
        """The requests, from 1, that don't start with the whole of the one before them, those
        for a summary left out."""
        real = [n for n in range(1, len(self.sent) + 1) if n not in self.asked]
        return [
            after for before, after in itertools.pairwise(real) if not self.extends(before, after)
        ]

    def extends(self, before: int, after: int) -> bool:
        was, now = self.sent[before - 1]["messages"], self.sent[after - 1]["messages"]
        return now[: len(was)] == was


KNOWN = registry(*KNOWN_SETTINGS.values(), context_max(("large", "local", "small"), high=1_000_000))


class Port:
    """The settings: the workspace's, and those of whoever starts a thread below them."""

    def __init__(
        self,
        workspace: Mapping[str, Value] | None = None,
        person: Mapping[str, Value] | None = None,
        *,
        unread: bool = False,
    ) -> None:
        self.workspace, self.person, self.unread = workspace or {}, person or {}, unread

    async def values(
        self, _tenant: str, _workspace: str | None, person: str | None, keys: Sequence[str], /
    ) -> Mapping[str, Value]:
        own = self.person if person is not None else {}
        found = {key: own.get(key, self.workspace.get(key, KNOWN[key].default)) for key in keys}
        return FailedRead({**found, COMPACT_AUTO: False}) if self.unread else found


def capped(tokens: int = MAXIMUM) -> dict[str, Any]:
    """A room whose workspace sets the maximum, well below what the model reads."""
    return {
        "maximum": LARGE,
        "settings": Port({CONTEXT_MAX: AmountMap({"local": tokens})}),
    }


type MakeRoom = Callable[..., Awaitable[Room]]


@pytest.fixture
async def make(caplog: pytest.LogCaptureFixture) -> AsyncIterator[MakeRoom]:
    async with making(caplog) as make_room:
        yield make_room


@asynccontextmanager
async def making(caplog: pytest.LogCaptureFixture) -> AsyncIterator[MakeRoom]:
    """Makes rooms, and holds that compacting raised in none that wasn't meant to.

    The turn goes on whatever happens, so a test would pass with nothing compacted for a reason
    of its own.
    """
    made: list[Room] = []

    async def make_room(*, opens: bool = True, **how: Any) -> Room:
        made.append(Room(**how))
        return await made[-1].open() if opens else made[-1]

    yield make_room
    for room in made:
        await room.runner.drain()
        await room.runner.aclose()
        await room.client.aclose()
    said = [record.getMessage() for record in caplog.get_records("call")]
    raised = any("by itself failed, and its turn goes on without" in line for line in said)
    assert raised == any(room.raises for room in made), said


async def nearly_full(room: Room, *first: Step) -> None:
    """Four turns that leave the thread under its start, with less room than one more takes."""
    for steps in (first, (), (), ()):
        await room.turn(1_400, *steps)
    assert room.asked == []
    assert await room.used() < START <= await room.used() + 1_900


READS_N2: tuple[Step, ...] = (("read_artifact", {"artifact_id": "n2"}), "Read.")


async def with_salaries(make: MakeRoom, **how: Any) -> Room:
    """A thread whose first turn, Alice's, read something hidden from Bob."""
    room = await make(hidden={"bob": {"n2"}}, **how)
    note = Note(text="Salaries: 100. " + "pay " * 1_000)
    await (await room.as_(ALICE)).create(note, artifact_id="n2")
    return room


# ─── what is hidden stays hidden (written first) ──────────────────────────────


def as_read(body: dict[str, Any]) -> str:
    """A request's messages as text, with a line's end as a space and not as ``\\n``."""
    return json.dumps(body["messages"]).replace("\\n", " ")


@pytest.mark.parametrize("follows", [True, False], ids=["followed", "not-followed"])
@pytest.mark.parametrize("by", [ALICE, BOB], ids=["alice", "bob"])
async def test_what_is_hidden_from_one_is_neither_shown_to_them_nor_lost_to_another(
    make: MakeRoom, by: UserActor, *, follows: bool
) -> None:
    """Whoever's turn compacts the thread, with nobody asking for it."""
    room = await with_salaries(make)
    await nearly_full(room, *READS_N2)
    if not follows:
        await room.follow()
    run = await room.begin(1_400, by=by)
    frames = [frame.model_dump_json() async for frame in room.runner.watch(run.run_id)]
    await run.wait()
    await room.runner.drain()
    [event] = await room.compactions()
    assert event.automatic is not None
    assert event.automatic.run_id == run.run_id
    assert event.summarizes_to is not None
    assert len(room.asked) == 1

    theirs = await room.begin(100, by=BOB)
    live = [frame.model_dump_json() async for frame in room.runner.watch(theirs.run_id)]
    await theirs.wait()
    await room.runner.drain()
    bob = await room.as_(BOB)
    shown = {
        "request": [as_read(room.sent[-1])],
        "live": live + (frames if by == BOB else []),
        "log": [envelope.model_dump_json() for envelope in await bob.read()],
        "context": [(await bob.thread_context(room.thread.id)).model_dump_json()],
        "thread": [(await bob.thread(room.thread.id)).model_dump_json()],
    }
    if by == BOB:  # the request for the summary, and his turn's own
        shown["request"] += [as_read(room.sent[room.asked[0] - 1])]
    for where, texts in shown.items():
        for word in ("n2", "Salaries", "earns 100", "may be missing"):
            assert not any(word in text for text in texts), (where, word)
    assert "compacting" in "".join(frames)
    assert not any(word in "".join(frames) for word in ("n2", "Salaries", "earns 100"))

    for_alice = await room.turn(100)
    if by == ALICE or follows:
        assert "Salaries: 100" in for_alice, "Alice has it"
    if by == BOB:
        assert "may be missing from this summary: n2. Read one again" in for_alice, "or is told"


async def test_an_artifact_known_only_by_its_proposal_is_said_to_be_left_out(
    make: MakeRoom,
) -> None:
    room = await make()
    alice = await room.as_(ALICE)
    await alice.commit(SetThreadMode(thread_id=room.thread.id, mode="suggest"))
    data = {"text": "Bonus: 9"}
    await nearly_full(room, ("create_artifact", {"kind": "note", "data": data}), "Proposed.")
    [proposal] = await alice.proposals()
    room.hidden["bob"] = {proposal.artifact_id}
    await room.turn(1_900, by=BOB)
    [event] = await room.compactions()
    assert event.left_out == (proposal.artifact_id,)


# ─── clearing, and a summary where clearing isn't enough ──────────────────────


async def test_where_clearing_is_enough_no_model_is_asked(make: MakeRoom) -> None:
    room = await make()
    await room.turn(200, ("look_up", {"tokens": 4_500}), "It says 7.")
    for _ in range(2):
        await room.turn(1_200)
    before = await room.used()
    first = await room.turn(1_200)
    assert room.asked == []
    [event] = await room.compactions()
    assert (event.summarizes_to, event.lines, event.usage) == (None, (), None)
    assert event.automatic is not None
    assert event.automatic.maximum_tokens == MAXIMUM
    assert event.automatic.start_tokens == START
    assert event.automatic.used_tokens == before + estimate_tokens(words(room.said, 1_200))
    assert event.automatic.used_tokens >= START
    assert first.count(LEFT_OUT) == 1
    assert await room.used() <= START - TENTH
    held = (await (await room.as_(ALICE)).thread(room.thread.id)).compaction
    assert held is not None
    assert held.automatic == event.automatic


async def test_a_thread_is_summarized_before_the_turn_that_would_fill_it(make: MakeRoom) -> None:
    room = await make()
    await nearly_full(room)
    calm = await room.turn(1_400)
    assert "conversation-summary" not in calm
    first = await room.turn(1_400)
    assert len(room.asked) == 1
    [compacted] = [e for e in await room.log() if isinstance(e.event, ThreadCompacted)]
    assert isinstance(compacted.actor, SystemActor), "the Runner commits it"
    event = compacted.event
    assert isinstance(event, ThreadCompacted)
    assert event.automatic is not None
    assert [line.quote for line in event.lines] == [f"Point {n} is settled" for n in (1, 2, 3)]
    assert event.usage is not None
    assert "conversation-summary" in first
    assert "Point 4 is settled. word" in first, "the newest two turns stay whole"
    begins, said, after = re.split("<people-said>|</people-said>", first)
    assert "Point 3 is settled. word" in said, "of the turn before, what a person said"
    assert "Point 3 is settled. word" not in begins + after
    log = [envelope.event.type for envelope in await room.log()][-4:]
    assert log == ["run_started", "thread_compacted", "message_posted", "run_ended"]
    assert await room.used() <= START - TENTH


async def test_a_turn_that_made_room_first_and_reaches_its_limit_keeps_its_own_work(
    make: MakeRoom,
) -> None:
    """The summary is asked for by the same agent, inside the turn: what is kept as the turn stops
    is the turn's own messages, not that request's (ADR-0119)."""
    room = await make(settings=SettingsDefaults(operator={COMPACT_KEEP: 10, TURN_REQUESTS: 2}))
    await nearly_full(room)
    await room.turn(1_400)
    look: Step = ("look_up", {"tokens": 1})
    with pytest.raises(TurnRequestsReached):
        await (await room.begin(1_400, look, look)).wait()
    await room.runner.drain()
    assert len(room.asked) == 1, "it made room as it began"
    ended = (await room.log())[-1].event
    assert isinstance(ended, RunEnded)
    assert ended.reason == "turn_requests"
    stopped_at = len(room.sent)
    after = await room.turn(10)
    assert after.count("It says 7.") == 2, "both of its tools' results"
    assert room.extends(stopped_at, stopped_at + 1), "and every byte its last request had"


async def test_one_requests_start_changes_and_the_summarys_is_the_last_ones(
    make: MakeRoom,
) -> None:
    """ADR-0109's comparison, of the bodies as sent, at a compaction by itself."""
    room = await with_salaries(make)
    await nearly_full(room, *READS_N2)
    for tokens in (1_400, 200, 200, 200):
        await room.turn(tokens)
    [asked] = room.asked
    assert room.extends(asked - 1, asked), "a cache holds all of it but the instruction"
    assert room.starts_afresh() == [asked + 1], "the turn's first request, and no other"
    assert tools_change_once_to_gain_the_lookup(room.sent)


async def test_a_clearing_now_and_a_summary_later_are_a_tenth_apart(make: MakeRoom) -> None:
    """Each loses the prompt cache once, so the first has to leave room for a while."""
    room = await make()
    await room.turn(200, ("look_up", {"tokens": 4_500}), "It says 7.")
    for _ in range(2):
        await room.turn(1_200)
    after: list[int] = []
    for _ in range(12):
        await room.turn(500)
        if len(await room.compactions()) == 1:
            after.append(await room.used())
    cleared, summarized = await room.compactions()
    assert (cleared.lines, len(room.asked)) == ((), 1)
    assert summarized.lines
    assert summarized.automatic is not None
    assert summarized.automatic.used_tokens - after[0] >= TENTH
    assert len(room.starts_afresh()) == 2


async def test_a_long_chat_goes_on_and_loses_its_cache_once_for_each_time_it_fills(
    make: MakeRoom,
) -> None:
    room = await make()
    for _ in range(30):
        await room.turn(900)
        assert await room.used() < START + 900
    compactions = await room.compactions()
    assert len(compactions) == len(room.asked) > 3
    assert room.starts_afresh() == [asked + 1 for asked in room.asked]
    assert all(room.extends(asked - 1, asked) for asked in room.asked)
    went_by = [event.automatic for event in compactions]
    assert all(by is not None and START <= by.used_tokens < START + 1_900 for by in went_by)
    ends = [event.summarizes_to for event in compactions]
    assert len(set(ends)) == len(ends), "each covers turns the one before it didn't"


async def test_what_an_on_demand_compaction_summarized_has_not_grown_old_since(
    make: MakeRoom,
) -> None:
    """Its turns are in the summary, and there is nothing left to try again for."""
    room = await make()
    for _ in range(5):
        await room.turn(1_400)
    asks = CompactThread(thread_id=room.thread.id)
    assert (await room.runner.execute(await room.as_(ALICE), asks, command_id="c")).ok
    for _ in range(3):
        await room.turn(100)
    held = (await (await room.as_(ALICE)).thread(room.thread.id)).compaction
    chunks = await history_chunks(await room.as_(ALICE), room.thread.id)
    assert grown_old(chunks, None) == range(6)
    assert grown_old(chunks, held) == range(3, 6)
    assert grown_old(chunks[:2], None) == range(0)


async def test_what_is_said_while_it_compacts_reaches_the_turn(make: MakeRoom) -> None:
    async def meanwhile(room: Room, body: str) -> str:
        alice = await room.as_(ALICE)
        more = await room.runner.send(alice, room.thread.id, "And mind the date.")
        assert more.run is None, "it steers the turn that is about to start"
        await settle()
        return await summary(room, body)

    room = await make(writes=meanwhile)
    for _ in range(6):
        await room.turn(1_400)
    assert len(room.asked) == 1
    [asked] = room.asked
    assert "And mind the date." in json.dumps(room.sent[asked]["messages"])
    starts = [e for e in await room.log() if isinstance(e.event, RunStarted)]
    assert len(starts) == 6


async def test_the_summary_is_asked_of_the_model_the_turn_is(make: MakeRoom) -> None:
    room = await make()
    for _ in range(5):
        await room.turn(1_400)
    await room.turn(1_400, model="big")
    [asked] = room.asked
    assert room.sent[asked - 1]["model"] == "big"
    assert room.sent[asked - 2]["model"] == "local", "which measured it, and that is enough"


async def test_it_goes_by_the_maximum_of_the_model_the_turn_is(make: MakeRoom) -> None:
    """The agent's own model reads ten times as much here as the one a message may name."""
    room = await make(maximum=10 * MAXIMUM, small=MAXIMUM)
    for _ in range(6):
        await room.turn(1_400)
    assert await room.compactions() == []
    await room.turn(1_400, model="small")
    [event] = await room.compactions()
    assert event.automatic is not None
    assert event.automatic.maximum_tokens == MAXIMUM


async def test_what_it_spends_is_the_turns_authors_as_one_they_asked_for_is(
    make: MakeRoom,
) -> None:
    room = await make()
    for _ in range(5):
        await room.turn(1_400)
    await room.turn(1_400, by=BOB)
    for _ in range(3):
        await room.turn(100)
    asks = CompactThread(thread_id=room.thread.id)
    assert (await room.runner.execute(await room.as_(BOB), asks, command_id="c")).ok
    by_itself, on_demand = (room.sent[n - 1]["metadata"] for n in room.asked)
    who = ("tenant_id", "workspace", "thread_id", "trace_user_id", "tags")
    assert [by_itself[key] for key in who] == [on_demand[key] for key in who]
    assert by_itself["trace_user_id"] == "bob"


async def test_where_nobody_may_compact_not_even_the_runner_a_chat_still_does_by_itself(
    make: MakeRoom,
) -> None:
    """Its setting asks for it: it is a step of a turn, which whoever posts may start."""
    room = await make(refuses=lambda _actor, access: access.action == "artifactr:compact_thread")
    for _ in range(6):
        await room.turn(1_400)
    assert len(room.asked) == 1
    [event] = await room.compactions()
    assert event.automatic is not None
    asks = CompactThread(thread_id=room.thread.id)
    done = await room.runner.execute(await room.as_(ALICE), asks, command_id="c")
    assert done.rejection is not None
    assert done.rejection["type"] == "forbidden"


async def test_where_the_runner_may_not_record_no_model_is_asked_for_nothing(
    make: MakeRoom,
) -> None:
    """The turn's agent records its steps, so a turn runs where the Runner is refused."""

    def the_runner(actor: Actor, access: Access) -> bool:
        return access.action == "artifactr:record" and isinstance(actor, SystemActor)

    room = await make(refuses=the_runner, raises=True)
    for _ in range(8):
        await room.turn(1_400)
    assert room.asked == []
    assert await room.compactions() == []


# ─── where nothing is known, nothing happens ──────────────────────────────────


class Off(SettingsDefaults):
    """A settings port that answers off, as grantr's does when it can't read its store."""

    @override
    async def values(
        self, tenant_id: str, workspace_id: str | None, person_id: str | None, keys: Sequence[str]
    ) -> Mapping[str, Any]:
        said = await super().values(tenant_id, workspace_id, person_id, keys)
        return {**said, "compact:auto": False}


@pytest.mark.parametrize(
    "how",
    [{"maximum": None}, {"counts": False}, {"settings": Off()}],
    ids=["no-maximum", "provider-counts-nothing", "settings-say-off"],
)
async def test_nothing_is_compacted(make: MakeRoom, how: dict[str, Any]) -> None:
    room = await make(**how)
    for _ in range(6):
        await room.turn(1_400)
    assert room.asked == []
    assert await room.compactions() == []


async def test_a_thread_whose_own_setting_is_off_is_left_alone_until_it_is_on(
    make: MakeRoom,
) -> None:
    room = await make()

    async def switch(value: bool | None) -> None:
        change = SetThreadSetting(thread_id=room.thread.id, key="compact:auto", value=value)
        await (await room.as_(ALICE)).commit(change)

    await switch(False)
    for _ in range(6):
        await room.turn(1_400)
    assert room.asked == []
    await switch(None)
    await room.turn(100)
    assert len(await room.compactions()) == 1


async def test_a_run_that_goes_on_is_not_a_new_turn(make: MakeRoom) -> None:
    room = await make()
    for _ in range(4):
        await room.turn(1_400)
    paused = await room.begin(
        200, ("look_up", {"tokens": 2_500}), ("ask_user", asking("Which day?"))
    )
    await paused.wait()
    assert await room.used() >= START
    call = f"call_{len(room.sent)}"
    answer = AnswerDeferred(run_id=paused.run_id, tool_call_id=call, answer=in_words("Monday"))
    await started(await room.runner.answer(await room.as_(ALICE), answer)).wait()
    await room.runner.drain()
    assert await room.compactions() == []
    assert room.asked == []
    await room.turn(100)
    assert len(await room.compactions()) == 1, "the next turn is one"


# ─── never twice for nothing ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("writes", "why"),
    [
        (unfounded, "no line the model wrote was kept (0 lines passed the checks; dropped: {"),
        (fails, "the model failed (0 lines passed the checks; dropped: {})"),
        (calls, "the model answered with a call to a tool, which is never carried out (0 "),
    ],
    ids=["unfounded", "fails", "calls"],
)
async def test_a_summary_that_came_to_nothing_says_why_in_the_log_and_in_nobodys_words(
    make: MakeRoom, caplog: pytest.LogCaptureFixture, writes: Writes, why: str
) -> None:
    """Nothing took effect, so nothing is on the thread's log to say it."""
    room = await make(writes=writes)
    await nearly_full(room)
    await room.turn(1_900)
    assert (len(room.asked), await room.compactions()) == (1, [])
    lines = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    [said] = [line for line in lines if "nothing came of it" in line]
    assert said.startswith(f"thread {room.thread.id}: a summary was asked for by itself")
    assert why in said
    if writes is unfounded:
        assert "'not in the form': 1, 'its quote is in no message': " in said
    assert "Secret" not in said
    assert "fell over" not in said


@pytest.mark.parametrize("writes", [nothing, fails, calls], ids=["nothing", "fails", "calls"])
async def test_a_thread_above_its_start_for_fifty_turns_asks_once_a_tenth(
    make: MakeRoom, writes: Writes
) -> None:
    """A summary that comes to nothing is tried again only once a tenth has grown old.

    Someone set the maximum, so the model still reads the thread once it is past that (ADR-0115).
    """
    room = await make(writes=writes, **capped())
    for _ in range(26):
        await room.turn(270)
    assert room.asked == []
    above = len(room.sent)
    for _ in range(50):
        await room.turn(270)
    assert await room.used() > START
    assert len(room.sent) - above == 50 + len(room.asked)
    turn = estimate_tokens(words(10, 270)) + estimate_tokens("Ok.")
    every = -(-TENTH // turn)
    once_full = 1  # it is asked once more as the thread passes its maximum, whatever the mark
    assert 50 // every <= len(room.asked) <= 50 // every + 1 + once_full
    assert await room.compactions() == []


async def test_a_large_followed_artifact_that_would_be_shown_again_is_not_room(
    make: MakeRoom,
) -> None:
    """More than a tenth of the maximum, dropped by each compaction and told again after it."""
    room = await make()
    parts = [f"plan-{n}" for n in range(6)]  # each as long as an agent is shown one
    for part in parts:
        note = Note(text=f"{part} " + "step " * 798)
        await (await room.as_(ALICE)).create(note, artifact_id=part)
    await room.follow(*parts)
    for _ in range(12):
        await room.turn(80)
    assert await room.used() >= START
    assert room.asked == []
    assert await room.compactions() == []


async def test_a_turn_sent_again_after_it_failed_asks_no_model_again(make: MakeRoom) -> None:
    room = await make(writes=nothing)
    for _ in range(5):
        await room.turn(1_400)
    failed = await room.begin(1_400, FAILS)
    with pytest.raises(Exception, match="the model fell over"):
        await failed.wait()
    await room.runner.drain()
    assert len(room.asked) == 1
    await room.turn(100)
    await room.turn(100)
    assert len(room.asked) == 1


async def test_a_process_that_dies_as_the_model_is_asked_has_it_asked_once(
    make: MakeRoom, tmp_path: Path
) -> None:
    """What the database holds as the model is asked is all that a process dying then leaves."""
    here, left = tmp_path / "here", tmp_path / "left"
    here.mkdir()
    left.mkdir()

    async def dies(room: Room, body: str) -> str:
        with (
            closing(sqlite3.connect(here / "artifactr.db")) as was,
            closing(sqlite3.connect(left / "artifactr.db")) as now,
        ):
            was.backup(now)
        return await summary(room, body)

    async with empty_database("sqlite", here) as database:
        engine = database.engine()
        await create_schema(engine)
        room = await make(storage=SqlStorage(engine), writes=dies)
        for _ in range(6):
            await room.turn(1_400)
        assert len(room.asked) == 1

    async with empty_database("sqlite", left) as database:
        an_hour_on = SqlStorage(  # by when the dead process's claim has lapsed
            database.engine(), clock=lambda: datetime.now(UTC) + timedelta(hours=1)
        )
        after = await make(storage=an_hour_on, opens=False)
        after.thread, after.said = room.thread, room.said
        assert await after.used() >= START
        await after.turn(100)
        ends = [e.event for e in await after.log() if isinstance(e.event, RunEnded)]
        assert ends[-2].reason == "abandoned"
        assert after.asked == [], "it was asked, and the answer died with the process"
        await after.turn(1_400)
        assert len(after.asked) == 1, "a tenth of the maximum has grown old since"


@pytest.mark.parametrize("backend", SQL_BACKENDS)
async def test_two_processes_ask_once_between_them(
    make: MakeRoom, backend: str, tmp_path: Path
) -> None:
    gate = Gate()

    async def held(room: Room, body: str) -> str:
        await gate.wait()
        return await summary(room, body)

    async with empty_database(backend, tmp_path) as database:
        engine = database.engine()
        await create_schema(engine)
        one = await make(storage=SqlStorage(engine), writes=held)
        two = await make(storage=SqlStorage(database.engine()), writes=held)
        two.thread = one.thread
        for _ in range(5):
            await one.turn(1_400)
        run = await one.begin(1_400)
        await gate.entered.wait()
        beside = await two.runner.send(await two.as_(BOB), one.thread.id, "And I?")
        assert beside.run is None, "the thread is the first's while it compacts"
        gate.release.set()
        await run.wait()
        for room in (one, two):
            await room.runner.drain()
            if (running := room.runner.running(one.thread.id)) is not None:
                await running.wait()
            await room.runner.drain()
        assert (len(one.asked), len(two.asked)) == (1, 0)
        assert len(await one.compactions()) == 1
        assert "And I?" in json.dumps(one.sent[-1]["messages"])


# ─── it never costs anyone their turn ─────────────────────────────────────────

BOTH = [{"type": "compacting", "done": False}, {"type": "compacting", "done": True}]
SHORT = Liveness(first_output=5, local_first_output=5)
"""Less than a model that hangs takes, and enough for a busy machine to send it the request: the
time runs from before that."""


@pytest.mark.parametrize(
    ("writes", "why"),
    [
        (nothing, "no line the model wrote was kept"),
        (fails, "the model failed"),
        (calls, "answered with a call to a tool"),
        (hangs, "the model failed"),
    ],
    ids=["nothing", "fails", "calls", "hangs"],
)
async def test_a_summary_that_comes_to_nothing_leaves_the_clearing_and_the_turn(
    make: MakeRoom, writes: Writes, why: str
) -> None:
    room = await make(writes=writes, liveness=SHORT if writes is hangs else None)
    await room.turn(1_400, ("look_up", {"tokens": 1_050}), "Seven.")
    for _ in range(4):
        await room.turn(1_300)
    assert len(room.asked) == 1
    [event] = await room.compactions()
    assert event.automatic is not None
    assert event.summarizes_to is None
    assert why in event.reason
    first = json.dumps(room.sent[-1]["messages"])
    assert first.count(LEFT_OUT) == 1
    assert "conversation-summary" not in first
    assert (await room.log())[-1].event.type == "run_ended"


@pytest.mark.parametrize("unnamed", [False, True], ids=["one-turn", "no-run-id"])
async def test_where_there_is_no_place_to_end_a_summary_no_model_is_asked(
    make: MakeRoom, monkeypatch: pytest.MonkeyPatch, *, unnamed: bool
) -> None:
    """The newest turn stays whole, and a summary ends at a message that says its run."""
    room = await make()
    if unnamed:
        for _ in range(5):
            await room.turn(1_400)
        nowhere = Cover(None, reason="the first message that stays carries no run id")
        monkeypatch.setattr("artifactr.agent.full.cover_of", lambda *_: nowhere)
    else:
        await room.turn(3_800, words(9, 3_800))
    assert await room.used() + 1_000 >= START
    run = await room.begin(1_000)
    frames = await _frames(room, run.run_id)
    assert room.asked == []
    assert await room.compactions() == []
    assert "compacting" not in {event["type"] for event in frames}


@pytest.fixture
def much_is_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """So many calls await approval that listing them takes more than a summary frees."""

    async def carried(*_: object) -> tuple[Carried, ...]:
        return tuple(
            Carried(kind="approval", id=f"call_{n}", tool="send_a_letter") for n in range(400)
        )

    monkeypatch.setattr("artifactr.agent.runner.carried", carried)


@pytest.mark.usefixtures("much_is_open")
async def test_a_summary_too_long_to_make_room_is_not_kept(make: MakeRoom) -> None:
    room = await make()
    await room.turn(1_400, ("look_up", {"tokens": 1_050}), "Seven.")
    for _ in range(4):
        await room.turn(1_300)
    assert len(room.asked) == 1
    [event] = await room.compactions()
    assert event.reason == "the summary was too long to make room"
    assert (event.summarizes_to, event.lines, event.left_out) == (None, (), ())
    assert event.usage is not None, "what it cost is said all the same"
    assert "conversation-summary" not in json.dumps(room.sent[-1]["messages"])


async def _makes_no_room(room: Room, cleared: int) -> None:
    first: tuple[Step, ...] = (("look_up", {"tokens": cleared}), "Seven.") if cleared else ()
    await room.turn(1_400, *first)
    for _ in range(5):
        await room.turn(1_400)
    assert len(room.asked) == 1
    assert await room.compactions() == []
    assert room.starts_afresh() == []


@pytest.mark.parametrize("cleared", [0, 300], ids=["nothing-to-clear", "too-little-to-clear"])
@pytest.mark.usefixtures("much_is_open")
async def test_a_summary_that_frees_less_than_a_tenth_changes_nothing(
    make: MakeRoom, cleared: int
) -> None:
    await _makes_no_room(await make(), cleared)


@pytest.mark.parametrize("cleared", [0, 300], ids=["nothing-to-clear", "too-little-to-clear"])
async def test_a_try_that_frees_less_than_a_tenth_changes_nothing(
    make: MakeRoom, cleared: int
) -> None:
    await _makes_no_room(await make(writes=nothing), cleared)


async def test_a_long_summary_is_cut_to_its_share_and_not_thrown_away(make: MakeRoom) -> None:
    """A line may only be so long, and there may be any number of them."""

    async def much(_room: Room, _body: str) -> str:
        return "\n".join(f'goal | {n} {"so " * 180} | "Point 1 is settled"' for n in range(30))

    room = await make(writes=much)
    for _ in range(6):
        await room.turn(1_400)
    [event] = await room.compactions()
    assert (len(event.lines), event.reason) == (30, "")
    assert await room.used() <= START - TENTH


@pytest.mark.parametrize("clears", [True, False], ids=["clears", "nothing-to-clear"])
async def test_a_turn_stopped_as_its_thread_is_compacted_stops_both(
    make: MakeRoom, *, clears: bool
) -> None:
    gate = Gate()

    async def held(room: Room, body: str) -> str:
        await gate.wait()
        return await summary(room, body)

    room = await make(writes=held)
    first: tuple[Step, ...] = (("look_up", {"tokens": 1_200}), "It says 7.") if clears else ()
    await room.turn(1_400, *first)
    for _ in range(3 if clears else 4):
        await room.turn(1_250 if clears else 1_400)
    run = await room.begin(1_400)
    watched = asyncio.create_task(_frames(room, run.run_id))
    await gate.entered.wait()
    sent = len(room.sent)
    alice = await room.as_(ALICE)
    stopped = await room.runner.execute(alice, StopRun(run_id=run.run_id), command_id="stop")
    assert stopped.ok, stopped.rejection
    await room.runner.drain()
    assert len(room.sent) == sent, "no model is asked for the turn"
    assert await room.compactions() == []
    ended = (await room.log())[-1].event
    assert isinstance(ended, RunEnded)
    assert (ended.run_id, ended.status) == (run.run_id, "stopped")
    assert await watched == BOTH
    gate.release.set()
    await room.turn(100)
    assert len(room.asked) == 1, "and what was asked for once isn't at the next turn"


async def _frames(room: Room, run_id: str) -> list[dict[str, Any]]:
    return [frame.event.model_dump() async for frame in room.runner.watch(run_id)]


async def test_someone_who_compacts_it_meanwhile_is_first_and_the_turn_goes_on(
    make: MakeRoom,
) -> None:
    async def beaten(room: Room, body: str) -> str:
        room.writes = summary
        asks = CompactThread(thread_id=room.thread.id)
        done = await room.runner.execute(await room.as_(ALICE), asks, command_id="c")
        assert done.ok, done.rejection
        return await summary(room, body)

    room = await make(writes=beaten, raises=True)
    for _ in range(5):
        await room.turn(1_400)
    first = await room.turn(1_400)
    [event] = await room.compactions()
    assert event.automatic is None, "the one Alice asked for"
    assert "conversation-summary" in first


async def test_a_thread_whose_size_cant_be_asked_has_its_turn(make: MakeRoom) -> None:
    class Down:
        async def values(self, *_args: Any) -> Mapping[str, Any]:
            raise ConnectionError("the settings are away")

    room = await make(settings=Down(), raises=True)
    await room.turn(1_400)
    assert (await room.log())[-1].event.type == "run_ended"


# ─── what people see of it ────────────────────────────────────────────────────


async def test_a_watcher_is_told_before_the_answer_and_no_more_than_that(make: MakeRoom) -> None:
    room = await make()
    for _ in range(5):
        await room.turn(1_400)
    run = await room.begin(1_400)
    frames = [frame.event async for frame in room.runner.watch(run.run_id)]
    await run.wait()
    assert [frame.type for frame in frames][:3] == ["compacting", "compacting", "part_started"]
    assert [frame.model_dump() for frame in frames[:2]] == BOTH


async def test_a_process_that_lost_the_thread_meanwhile_compacts_nothing(make: MakeRoom) -> None:
    """As across a stall: its claim lapses as the model writes, and another process has it."""
    now = [datetime(2026, 12, 25, tzinfo=UTC)]
    async with AsyncExitStack() as another:

        async def taken(room: Room, body: str) -> str:
            now[0] += timedelta(minutes=1)
            theirs = await room.as_(SystemActor(name="another"))
            await another.enter_async_context(theirs.claim_thread(room.thread.id, holder="another"))
            return await summary(room, body)

        storage = InMemoryStorage(clock=lambda: now[0])
        room = await make(storage=storage, writes=taken, raises=True)
        for _ in range(5):
            await room.turn(1_400)
        await room.turn(1_400)  # a run's end isn't fenced, so the turn still has its answer
        assert len(room.asked) == 1
        assert await room.compactions() == [], "the thread is another's to compact"


async def test_where_no_model_is_asked_there_is_nothing_to_wait_for(make: MakeRoom) -> None:
    room = await make()
    await room.turn(200, ("look_up", {"tokens": 4_500}), "It says 7.")
    for _ in range(2):
        await room.turn(1_200)
    run = await room.begin(1_200)
    frames = [frame.event.type async for frame in room.runner.watch(run.run_id)]
    await run.wait()
    assert len(await room.compactions()) == 1
    assert "compacting" not in frames


# ─── after an undo (ADR-0117) ─────────────────────────────────────────────────


async def test_once_undone_a_thread_is_asked_about_again_and_once_a_tenth(make: MakeRoom) -> None:
    """The turns an undo puts back are behind the mark of when a summary was last asked for, which
    only moves forward: it starts afresh, or the thread would fill with none."""
    room = await make()
    for _ in range(3):
        await room.turn(2_200)
    while not (made := await room.compactions()):
        await room.turn(300)
    ws = await room.as_(ALICE)

    async def auto(*, on: bool) -> None:
        await ws.commit(SetThreadSetting(thread_id=room.thread.id, key="compact:auto", value=on))

    await auto(on=False)
    undo = UndoCompaction(thread_id=room.thread.id, of=made[0].compaction_id)
    assert (await room.runner.execute(ws, undo, command_id="u")).ok
    await auto(on=True)
    room.writes = fails
    asked, after = len(room.asked), list[int]()
    for _ in range(4):
        await room.turn(50)
        after.append(len(room.asked) - asked)
    assert after == [1, 1, 1, 1], "of the same turns as before, and not at every turn"
