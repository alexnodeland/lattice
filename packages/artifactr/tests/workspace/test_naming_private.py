"""The naming job in a private chat, on every storage: it reads and saves there, and tells no one
what was said (ADR-0123, ADR-0124).

The job is the Runner's own handle in the chat, which reads what the person it works for does, in
that chat alone. What it logs, counts and traces is what it is for a shared chat: types and
numbers, never the chat's words or the name it chose.
"""

import logging

import pytest

from artifactr.agent import Naming, Runner
from artifactr.core import CreateThread, SystemActor, ThreadRenamed
from artifactr.workspace import Privately, Storage, Workspace, Workspaces
from tests.agent.conftest import Gate, Script, make_agent, say, settled, started
from tests.agent.test_naming import FIRST_LINE, Names, Observed, _renames
from tests.workspace.test_private_rows import ALICE, BOB, HER_THREAD, SCOPE, _do

SECRET = "my vault's recovery phrase is violet"
CHOSEN = "Vault recovery phrase"


async def _her_chat(storage: Storage) -> None:
    """A chat private to Alice, as storage makes one until the commands that do arrive."""
    await _do(
        storage,
        CreateThread(thread_id=HER_THREAD, title=FIRST_LINE, stand_in=True),
        Privately(threads={HER_THREAD: "alice"}),
    )


async def _name_it(
    storage: Storage, ws: Workspace, names: Names, seen: Observed
) -> tuple[Runner[Gate], Names]:
    runner = Runner(
        make_agent(Script(say("Noted."))),
        app=Gate(),
        model_for=names.lookup,
        naming=Naming(model="small"),
        **seen.options,
    )
    try:
        await started(await runner.send(ws, HER_THREAD, SECRET)).wait()
        await settled(HER_THREAD, runner)
    finally:
        await runner.drain()
        await runner.aclose()
    return runner, names


async def test_the_job_reads_and_names_a_private_chat_and_says_nothing_of_it(
    storage: Storage, caplog: pytest.LogCaptureFixture
) -> None:
    await _her_chat(storage)
    ws = await Workspaces(storage).open(SCOPE.tenant_id, SCOPE.workspace_id, actor=ALICE)
    names, seen = Names(CHOSEN), Observed()
    with caplog.at_level(logging.DEBUG, logger="artifactr"):
        await _name_it(storage, ws, names, seen)
    assert names.asked().count("violet") == 1, "it read what she wrote, in her chat"
    assert [(actor, event.title) for actor, event in _renames(await ws.read())] == [
        (SystemActor(name="runner"), CHOSEN)
    ]
    assert (await ws.thread(HER_THREAD)).title == CHOSEN
    # What it left behind says nothing of the chat: not what she wrote, not the name chosen.
    assert seen.outcomes() == {"named": 1}
    ours = [record for record in caplog.records if record.name.startswith("artifactr")]
    leaked = [
        word
        for word in ("violet", "recovery", CHOSEN)
        if any(word in record.getMessage() for record in ours)
        or any(
            word in str(value)
            for span in seen.spans.get_finished_spans()
            for value in (span.attributes or {}).values()
        )
    ]
    assert leaked == []
    assert all(
        not isinstance(event, ThreadRenamed) or event.thread_id == HER_THREAD
        for _, event in _renames(await ws.read())
    )


async def test_another_person_never_reads_the_name_or_that_it_happened(storage: Storage) -> None:
    await _her_chat(storage)
    ws = await Workspaces(storage).open(SCOPE.tenant_id, SCOPE.workspace_id, actor=ALICE)
    await _name_it(storage, ws, Names(CHOSEN), Observed())
    bob = await Workspaces(storage).open(SCOPE.tenant_id, SCOPE.workspace_id, actor=BOB)
    assert _renames(await bob.read()) == []
    assert {thread.id for thread in await bob.threads()} == set()
