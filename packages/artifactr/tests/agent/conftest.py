"""A scripted model and fixtures for agent tests: no test calls a model API."""

import asyncio
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Callable,
    Collection,
    Iterator,
    Sequence,
)
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, override

import pytest
from pydantic_ai import (
    Agent,
    FunctionToolset,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RunContext,
    TextContent,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.models.function import AgentInfo, FunctionModel

from artifactr.agent import ArtifactWorkspace, RunHandle, Runner, Sent, Session, function_model
from artifactr.core import (
    Actor,
    AgentActor,
    Envelope,
    Run,
    RunStatus,
    SystemActor,
    Thread,
    ThreadId,
    UserActor,
)
from artifactr.workspace import (
    Access,
    HistoryChunk,
    InMemoryStorage,
    Limits,
    Reader,
    Scope,
    Workspace,
    Workspaces,
)
from lattice_core.settings import COMPACT_KEEP, SettingsDefaults
from tests.artifact_types import Checklist, Note

ALICE = UserActor(id="alice", name="Alice")

KEEPS_LITTLE = SettingsDefaults(operator={COMPACT_KEEP: 10})
NEWEST_TWO = Limits(KEEPS_LITTLE)
"""Limits by which the newest two turns of a chat of a few short ones stay whole when it is
compacted, and no more: 40% of it, the default, may be most of them (ADR-0116)."""

Step = ModelResponse | Callable[[list[ModelMessage]], ModelResponse]


def say(text: str) -> ModelResponse:
    return ModelResponse(parts=[TextPart(text)])


def call(tool: str, call_id: str = "call_1", **args: Any) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(tool_name=tool, args=args, tool_call_id=call_id)])


def asking(question: str) -> dict[str, Any]:
    """``ask_user``'s arguments for one question, which takes words of a person's own."""
    options = [{"label": "Monday"}, {"label": "Tuesday", "recommended": True}]
    return {
        "questions": [{"question": question, "header": "Day", "options": options, "other": True}]
    }


def ask(call_id: str = "call_1", question: str = "Which day?") -> ModelResponse:
    """A call to ``ask_user`` with one question."""
    return call("ask_user", call_id, **asking(question))


def in_words(words: str) -> dict[str, Any]:
    """An answer to :func:`asking`'s question, in a person's own words."""
    return {"answers": [{"other": words}]}


class Script:
    """A model that answers each request with the next scripted step, recording requests."""

    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.requests: list[list[ModelMessage]] = []
        self.infos: list[AgentInfo] = []
        """What each request offered the model: its tools, among them."""

    @property
    def model(self) -> FunctionModel:
        return function_model(self._respond)

    def _respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.requests.append(list(messages))
        self.infos.append(info)
        step = self.steps.pop(0)
        return step(messages) if callable(step) else step

    def instructions(self, request: int) -> str:
        last = self.requests[request][-1]
        assert isinstance(last, ModelRequest)
        return last.instructions or ""

    def tool_returns(self, request: int) -> list[str]:
        """The tool results sent to the model in a request, answers in their words."""
        last = self.requests[request][-1]
        assert isinstance(last, ModelRequest)
        return [_words(p.content) for p in last.parts if isinstance(p, ToolReturnPart)]

    def prompt_texts(self, request: int) -> list[str]:
        """Every user-prompt text in a request's messages, each of a prompt's several apart, but
        what it was told of the workspace's state (:meth:`told`)."""
        return [
            str(text)
            for message in self.requests[request]
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart)
            for text in ([part.content] if isinstance(part.content, str) else part.content)
            if not isinstance(text, TextContent)
        ]

    def told(self, request: int) -> list[str]:
        """What a request's messages tell of the workspace's state, oldest first."""
        return [
            text.content
            for message in self.requests[request]
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
            for text in part.content
            if isinstance(text, TextContent)
        ]

    def conversation(self) -> list[str]:
        """The thread's messages as the model last saw them, in order: prompts and steering."""
        return self.prompt_texts(len(self.requests) - 1)

    def answers(self) -> list[str]:
        """The tool results the model last saw, in order: its questions' answers among them, in
        their words, a reply's or a person's own (:func:`in_words`)."""
        return [
            _words(part.content)
            for message in self.requests[-1]
            if isinstance(message, ModelRequest)
            for part in message.parts
            if part.part_kind == "tool-return"
        ]


def _words(content: Any) -> str:
    match content:
        case {"reply": str(reply)}:
            return reply
        case [{"other": str(words)}]:
            return words
        case _:
            return str(content)


class Recorder:
    """One model for two processes' agents: it replies at once, and records each new prompt."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        answered = max(
            (i for i, message in enumerate(messages) if isinstance(message, ModelResponse)),
            default=-1,
        )
        self.prompts += [
            str(part.content)
            for message in messages[answered + 1 :]
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart)
        ]
        return ModelResponse(parts=[TextPart("ok")])


class Gate:
    """Lets a test hold a tool call open until it chooses to release it."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def wait(self) -> None:
        self.entered.set()
        await self.release.wait()


class HeldStorage(InMemoryStorage):
    """Storage that holds calls where a test asks it to, each at a :class:`Gate`.

    ``held`` holds every release of a claim until the gate is released. The others hold the
    next call of their kind, once: a claim, a read of a cursor, a read of the log's head, a
    read of a thread's paused runs (as a claimant plans), a read of a thread's history (as a
    turn begins, before its run starts), a read of a thread that has a run (as one has just
    started), a subscription (as a run's watcher starts), and a read of a thread's log, once it
    has returned (as a claimant has read what it plans from). It counts claims, and refuses one past
    ``MAX_CLAIMS``, so a claimant that never stops fails its test rather than hanging it.
    """

    MAX_CLAIMS = 50

    def __init__(self) -> None:
        super().__init__()
        self.held: Gate | None = None
        self.held_claim: Gate | None = None
        self.held_read: Gate | None = None
        self.held_runs: Gate | None = None
        self.held_history: Gate | None = None
        self.held_subscribe: Gate | None = None
        self.held_head: Gate | None = None
        self.held_thread: Gate | None = None
        self.held_log: Gate | None = None
        self.claims = 0

    @override
    async def release_lease(self, scope: Scope, key: str, holder: str, *, reader: Reader) -> None:
        if self.held is not None:
            await self.held.wait()
        await super().release_lease(scope, key, holder, reader=reader)

    @override
    async def acquire_lease(
        self, scope: Scope, key: str, holder: str, ttl: timedelta, *, reader: Reader
    ) -> bool:
        self.claims += 1
        if self.claims > self.MAX_CLAIMS:
            raise RuntimeError(f"claimed {self.claims} times")
        if (gate := self.held_claim) is not None:
            self.held_claim = None
            await gate.wait()
        return await super().acquire_lease(scope, key, holder, ttl, reader=reader)

    @override
    async def cursor(self, scope: Scope, name: str, *, reader: Reader) -> int:
        if (gate := self.held_read) is not None:
            self.held_read = None
            await gate.wait()
        return await super().cursor(scope, name, reader=reader)

    @override
    async def head_seq(self, scope: Scope, *, reader: Reader) -> int:
        if (gate := self.held_head) is not None:
            self.held_head = None
            await gate.wait()
        return await super().head_seq(scope, reader=reader)

    @override
    async def read(
        self,
        scope: Scope,
        *,
        reader: Reader,
        after_seq: int = 0,
        before_seq: int | None = None,
        threads: Collection[ThreadId] | None = None,
        limit: int | None = None,
        last: int | None = None,
    ) -> list[Envelope]:
        found = await super().read(
            scope,
            after_seq=after_seq,
            before_seq=before_seq,
            threads=threads,
            limit=limit,
            last=last,
            reader=reader,
        )
        if threads and (gate := self.held_log) is not None:
            self.held_log = None
            await gate.wait()
        return found

    @override
    async def thread(self, scope: Scope, thread_id: ThreadId, *, reader: Reader) -> Thread | None:
        gate = self.held_thread
        if gate is not None and await super().runs(
            scope, thread_id=thread_id, status="running", reader=reader
        ):
            self.held_thread = None
            await gate.wait()
        return await super().thread(scope, thread_id, reader=reader)

    @override
    async def runs(
        self,
        scope: Scope,
        *,
        reader: Reader,
        thread_id: ThreadId | None = None,
        status: RunStatus | None = None,
    ) -> list[Run]:
        if status == "paused" and (gate := self.held_runs) is not None:
            self.held_runs = None
            await gate.wait()
        return await super().runs(scope, thread_id=thread_id, status=status, reader=reader)

    @override
    async def history(
        self, scope: Scope, thread_id: ThreadId, *, reader: Reader
    ) -> Sequence[HistoryChunk]:
        if (gate := self.held_history) is not None:
            self.held_history = None
            await gate.wait()
        return await super().history(scope, thread_id, reader=reader)

    @override
    async def subscribe(
        self, scope: Scope, *, reader: Reader, after_seq: int = 0
    ) -> AsyncGenerator[Envelope]:
        if (gate := self.held_subscribe) is not None:
            self.held_subscribe = None
            await gate.wait()
        async for envelope in super().subscribe(scope, after_seq=after_seq, reader=reader):
            yield envelope


async def settle() -> None:
    """Let the tasks that are ready run, such as a run's watcher delivering what was posted."""
    for _ in range(5):
        await asyncio.sleep(0)


@dataclass(frozen=True)
class Asked:
    """What a handle asked to do, whom it acted as, and whose private chats and files it reads."""

    actor: Actor
    access: Access
    reader: Reader

    @property
    def at_work(self) -> bool:
        """Whether the Runner or a thread's agent asked it."""
        return isinstance(self.actor, AgentActor) or self.actor == SystemActor(name="runner")

    @property
    def narrowed(self) -> bool:
        """Whether its handle is narrowed to the thread it works in, and no other, as each must be.

        An agent's thread is its actor's. The Runner's is the one it asks about; it alone may ask
        without one, which threads there are and which thread a run is in, before it knows one to
        be narrowed to.
        """
        within = self.reader.within
        if isinstance(self.actor, AgentActor):
            return within == {self.actor.thread_id}
        if self.access.thread_id is not None:
            return within == {self.access.thread_id}
        looking = self.access.action in {"artifactr:read_threads", "artifactr:read_runs"}
        return len(within) == 1 or (looking and not within)


@pytest.fixture(autouse=True)
def asked(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Asked]]:
    """All that the test's handles ask to do, in order; whatever is at work in a thread is narrowed.

    A handle that isn't would read nothing in a private chat, or read one from a shared chat
    (ADR-0122). Nothing can be made private yet, so nothing else would tell. It is looked at once
    the test is over: the Runner logs what goes wrong in the background, and goes on.
    """
    asks: list[Asked] = []
    check = Workspace.__dict__["_authorize"]

    async def authorize(workspace: Workspace, access: Access) -> None:
        asks.append(Asked(workspace.actor, access, workspace.reader))
        await check(workspace, access)

    monkeypatch.setattr(Workspace, "_authorize", authorize)
    yield asks
    loose = [each for each in asks if each.at_work and not each.narrowed]
    assert not loose, "work in a thread by a handle that isn't narrowed to it: use acting_in()"


@pytest.fixture
def gate() -> Gate:
    return Gate()


@pytest.fixture
def app_tools(gate: Gate) -> FunctionToolset[Session[Gate]]:
    tools = FunctionToolset[Session[Gate]]()

    @tools.tool
    async def hold(ctx: RunContext[Session[Gate]]) -> str:
        """Wait until the test releases the gate."""
        await ctx.deps.app.wait()
        return "released"

    return tools


@pytest.fixture
def storage() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture
async def ws(storage: InMemoryStorage) -> Workspace:
    return await Workspaces(storage, limits=NEWEST_TWO).open("tenant", "ws", actor=ALICE)


@pytest.fixture
async def thread(ws: Workspace) -> Thread:
    return await ws.create_thread("Launch")


def make_agent(
    script: Script,
    *,
    tools: Sequence[FunctionToolset[Session[Gate]]] = (),
    ask: bool = False,
    notices: bool = False,
    output_type: Any = str,
    capabilities: Sequence[AbstractCapability[Session[Gate]]] = (),
) -> Agent[Session[Gate], Any]:
    return Agent(
        script.model,
        deps_type=Session[Gate],
        output_type=output_type,
        toolsets=list(tools),
        capabilities=[
            ArtifactWorkspace(types=[Note, Checklist], ask=ask, notices=notices),
            *capabilities,
        ],
    )


def make_runner(agent: Agent[Session[Gate], Any], gate: Gate) -> Runner[Gate]:
    return Runner(agent, app=gate)


type MakeRunner = Callable[..., Runner[Gate]]
"""Makes a runner of an agent, with the runner's other arguments."""


@pytest.fixture
async def runners(gate: Gate, _no_task_left: None) -> AsyncIterator[MakeRunner]:
    """Make runners that are closed as the test ends, so one that is stuck fails the test.

    They are closed before `_no_task_left` cancels what is left: a runner still open would
    start a turn for each it cancels. Each is first let finish handing its threads over, since
    a hand-over cancelled mid-query would leave a SQL connection checked out. `drain()` waits
    for the hand-overs, not for the turns they start, which `aclose()` still cancels.
    """
    made: list[Runner[Gate]] = []

    def make(agent: Agent[Session[Gate], Any], **options: Any) -> Runner[Gate]:
        runner = Runner(agent, app=gate, **options)
        made.append(runner)
        return runner

    yield make
    for runner in made:
        await runner.drain()
        await runner.aclose()


async def settled(thread_id: str, *runners: Runner[Gate]) -> None:
    """Wait until no runner has a hand-over pending or a run in the thread."""
    while True:
        for runner in runners:
            await runner.drain()
        runs = [handle.task for runner in runners if (handle := runner.running(thread_id))]
        if not runs:
            return
        await asyncio.gather(*runs, return_exceptions=True)


def types(envelopes: Sequence[Envelope]) -> list[str]:
    return [envelope.event.type for envelope in envelopes]


def started(sent: Sent) -> RunHandle:
    """The run a message or answer started or resumed."""
    assert sent.run is not None, "expected the message to start or resume a run"
    return sent.run


def event_as[E](envelope: Envelope, event_type: type[E]) -> E:
    assert isinstance(envelope.event, event_type), f"{envelope.event.type} is not {event_type}"
    return envelope.event
