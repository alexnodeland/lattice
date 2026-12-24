"""Online evaluation: evalr's evaluators judge turns after they end, and give feedback."""

import asyncio
import logging
from typing import Any, cast

import pytest
from pydantic import BaseModel
from pydantic_ai import DeferredToolRequests

from artifactr.agent import EndedTurn, Runner
from artifactr.core import (
    Applied,
    ArtifactArchived,
    ArtifactChanged,
    ArtifactCreated,
    ArtifactTarget,
    EvaluatorActor,
    FeedbackGiven,
    Thread,
    ThreadTarget,
    TurnTarget,
    create_artifact,
)
from artifactr.evals import OnlineEvaluator, TargetContext, TaskCompletion, completion_transcript
from artifactr.workspace import Workspace
from evalr.core import FunctionEvaluator, HandOff, Verdict
from evalr.measures import Transcript
from evalr.memory import InMemoryScoreSink
from evalr.online import Budget, OnlineResult
from tests.agent.conftest import Gate, Script, ask, call, make_agent, say, started
from tests.artifact_types import Accuracy, Helpfulness, Note
from tests.evals.conftest import Said, said
from tests.telemetry.conftest import Recorder, trace_id


def build(context: TargetContext) -> Said:
    return Said(said=said(context.transcript))


def helpful(judged: Said) -> Helpfulness:
    return Helpfulness(rating=5 if judged.said[-1].endswith("Done.") else 2)


def judge(recorder: Recorder, name: str = "helpful") -> FunctionEvaluator[Said, Helpfulness]:
    return FunctionEvaluator(
        helpful,
        verdict_type=Helpfulness,
        name=name,
        version="1",
        tracer_provider=recorder.tracer_provider,
    )


class Kept:
    """Forwards turns to an online evaluator, keeping the evaluations it starts."""

    def __init__(self, online: OnlineEvaluator[Any]) -> None:
        self.online = online
        self.started: list[asyncio.Task[OnlineResult]] = []

    def submit(self, turn: EndedTurn) -> None:
        task = self.online.submit(turn)
        if task is not None:
            self.started.append(task)

    async def results(self) -> list[OnlineResult]:
        """Every evaluation's result, oldest first, once all have finished."""
        await self.online.drain()
        return [task.result() for task in self.started]


async def verdicts(workspace: Workspace) -> list[tuple[str, FeedbackGiven]]:
    return [
        (envelope.actor.participant, envelope.event)
        for envelope in await workspace.read()
        if isinstance(envelope.event, FeedbackGiven)
    ]


async def test_turns_are_judged_as_they_end_and_verdicts_are_feedback(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")
    sink = InMemoryScoreSink()
    online = OnlineEvaluator([judge(recorder)], input=build, sinks=[sink])
    kept = Kept(online)
    runner = Runner(
        make_agent(Script(say("Done."))), app=Gate(), evaluators=[kept], **recorder.providers
    )
    handle = started(await runner.send(traced, thread.id, "Draft"))
    await handle.wait()
    [result] = await kept.results()
    assert (result.key, result.errors) == (handle.run_id, ())
    assert await verdicts(traced) == [
        (
            "evaluator:helpful@1",
            FeedbackGiven(
                feedback_type="helpfulness",
                target=TurnTarget(run_id=handle.run_id),
                value={"rating": 5, "reason": None},
                thread_id=thread.id,
                run_id=handle.run_id,
            ),
        )
    ]
    assert [score.name for score in sink.scores.values()] == ["helpfulness.rating"]
    # The evaluation, and the feedback it gave, are in the turn's trace.
    turn = trace_id(recorder.span("invoke_workflow turn"))
    assert trace_id(recorder.span("evalr.evaluate helpful")) == turn
    assert trace_id(recorder.span("artifactr.commit give_feedback")) == turn


async def test_evaluation_never_holds_up_the_turn(traced: Workspace, recorder: Recorder) -> None:
    thread = await traced.create_thread("Launch")
    release = asyncio.Event()

    async def slow(judged: Said) -> Helpfulness:
        await release.wait()
        return helpful(judged)

    online = OnlineEvaluator(
        [FunctionEvaluator(slow, verdict_type=Helpfulness, name="slow")], input=build
    )
    runner = Runner(make_agent(Script(say("Done."))), app=Gate(), evaluators=[online])
    handle = started(await runner.send(traced, thread.id, "Draft"))
    await handle.wait()
    assert runner.running(thread.id) is None
    assert await verdicts(traced) == []
    release.set()
    await online.drain()
    assert [who for who, _ in await verdicts(traced)] == ["evaluator:slow@1"]


async def test_failures_are_recorded_and_the_turn_goes_on(
    traced: Workspace, recorder: Recorder, caplog: pytest.LogCaptureFixture
) -> None:
    thread = await traced.create_thread("Launch")

    def broken(judged: Said) -> Helpfulness:
        raise RuntimeError("the judge is down")

    def unsure(judged: Said) -> Helpfulness:
        raise HandOff

    def wrong_target(judged: Said) -> Accuracy:
        return Accuracy(correct=True)

    online = OnlineEvaluator(
        [
            FunctionEvaluator(broken, verdict_type=Helpfulness),
            FunctionEvaluator(unsure, verdict_type=Helpfulness),
            FunctionEvaluator(wrong_target, verdict_type=Accuracy),
            judge(recorder),
        ],
        input=build,
    )
    kept = Kept(online)
    runner = Runner(make_agent(Script(say("Done."))), app=Gate(), evaluators=[kept])
    with caplog.at_level(logging.WARNING, logger="artifactr.evals"):
        handle = started(await runner.send(traced, thread.id, "Draft"))
        await handle.wait()
        [result] = await kept.results()
    assert (await traced.run(handle.run_id)).status == "completed"
    assert result.handed_off == ("unsure",)
    assert result.errors == (
        "broken: RuntimeError: the judge is down",
        "wrong_target: ValidationFailed: accuracy feedback is given on artifact, not on a turn",
    )
    assert [who for who, _ in await verdicts(traced)] == ["evaluator:helpful@1"]
    assert [record.getMessage() for record in caplog.records] == [
        f"evaluating run {handle.run_id} failed: {error}" for error in result.errors
    ]


async def test_an_input_that_cannot_be_built_is_a_recorded_failure(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")

    async def unbuildable(context: TargetContext) -> Said:
        raise LookupError("no transcript")

    kept = Kept(OnlineEvaluator([judge(recorder)], input=unbuildable))
    runner = Runner(make_agent(Script(say("Done."))), app=Gate(), evaluators=[kept])
    handle = started(await runner.send(traced, thread.id, "Draft"))
    await handle.wait()
    [result] = await kept.results()
    assert (result.key, result.sampled) == (handle.run_id, True)
    assert result.errors == ("input: LookupError: no transcript",)
    assert await verdicts(traced) == []


class Plain(BaseModel):
    good: bool


class Impostor:
    """An evaluator that claims to give feedback, but gives a plain model."""

    name = "impostor"
    version = "1"
    verdict_type = Helpfulness

    async def evaluate(self, input: Said, /) -> Verdict[Helpfulness]:
        plain = Verdict[Plain](value=Plain(good=True), evaluator=self.name, version=self.version)
        return cast(Verdict[Helpfulness], plain)


async def test_a_verdict_that_is_not_feedback_is_a_recorded_failure(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")
    kept = Kept(OnlineEvaluator([Impostor()], input=build))
    runner = Runner(make_agent(Script(say("Done."))), app=Gate(), evaluators=[kept])
    await started(await runner.send(traced, thread.id, "Draft")).wait()
    [result] = await kept.results()
    assert result.errors == ("impostor: TypeError: Plain is not a feedback type",)


async def test_only_sampled_turns_that_ended_as_asked_are_judged(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")
    asking = make_agent(
        Script(ask(question="Which day?"), say("Done.")),
        ask=True,
        output_type=[str, DeferredToolRequests],
    )
    completed = OnlineEvaluator([judge(recorder)], input=build)
    paused = OnlineEvaluator([judge(recorder, "on-pause")], input=build, outcomes={"paused"})
    never = OnlineEvaluator([judge(recorder, "never")], input=build, sample_rate=0.0)
    runner = Runner(asking, app=Gate(), evaluators=[completed, paused, never])
    await started(await runner.send(traced, thread.id, "Plan")).wait()
    await started(await runner.send(traced, thread.id, "Monday")).wait()
    await asyncio.gather(completed.drain(), paused.drain(), never.drain())
    assert [who for who, _ in await verdicts(traced)] == [
        "evaluator:on-pause@1",
        "evaluator:helpful@1",
    ]


async def test_a_budget_limits_the_evaluations(traced: Workspace, recorder: Recorder) -> None:
    thread = await traced.create_thread("Launch")
    online = OnlineEvaluator([judge(recorder)], input=build, budget=Budget(max_evaluations=1))
    kept = Kept(online)
    runner = Runner(make_agent(Script(say("Done."), say("Done."))), app=Gate(), evaluators=[kept])
    await started(await runner.send(traced, thread.id, "Draft")).wait()
    await online.drain()
    await started(await runner.send(traced, thread.id, "Again")).wait()
    first, second = await kept.results()
    assert first.skipped == ()
    assert second.skipped == ("helpful",)
    assert len(await verdicts(traced)) == 1
    assert online.evaluation.budget is not None
    assert online.evaluation.budget.evaluations == 1


async def test_threads_are_judged_for_task_completion(
    traced: Workspace, recorder: Recorder
) -> None:
    thread: Thread = await traced.create_thread("Launch")

    def completed(transcript: Transcript) -> TaskCompletion:
        return TaskCompletion(completed=transcript.result is not None, quality=4, reason="Drafted")

    online = OnlineEvaluator(
        [FunctionEvaluator(completed, verdict_type=TaskCompletion, name="completion")],
        input=completion_transcript,
        on="thread",
    )
    drafting = call("create_artifact", kind="note", data={"text": "Ship Monday"})
    script = Script(drafting, say("Done."))
    kept = Kept(online)
    runner = Runner(make_agent(script), app=Gate(), evaluators=[kept])
    await started(await runner.send(traced, thread.id, "Draft a launch note")).wait()
    [result] = await kept.results()
    assert result.key == thread.id
    [(who, given)] = await verdicts(traced)
    assert who == EvaluatorActor(name="completion", version="1").participant
    assert given.target == ThreadTarget(thread_id=thread.id)
    assert given.value == {"completed": True, "quality": 4, "reason": "Drafted"}


class Revised(BaseModel):
    version: int
    text: str


def revision(context: TargetContext) -> Revised:
    assert context.revision is not None
    assert isinstance(context.target, ArtifactTarget)
    return Revised(version=context.revision.version, text=str(context.revision.data.get("text")))


def accurate(judged: Revised) -> Accuracy:
    return Accuracy(correct=judged.text != "Wrong")


def revision_judge(recorder: Recorder) -> FunctionEvaluator[Revised, Accuracy]:
    return FunctionEvaluator(
        accurate, verdict_type=Accuracy, name="accurate", tracer_provider=recorder.tracer_provider
    )


def drafting(*texts: str) -> Script:
    """A turn that creates a note for each text."""
    created = [
        call("create_artifact", call_id=f"c{n}", kind="note", data={"text": text})
        for n, text in enumerate(texts)
    ]
    return Script(*created, say("Done."))


async def revisions_of(workspace: Workspace, run_id: str) -> list[ArtifactTarget]:
    return [
        ArtifactTarget(artifact_id=envelope.event.artifact_id, version=envelope.event.version)
        for envelope in await workspace.read()
        if envelope.run_id == run_id
        and isinstance(envelope.event, ArtifactCreated | ArtifactChanged)
    ]


async def test_each_revision_a_turn_made_is_judged_and_given_feedback(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")
    online = OnlineEvaluator([revision_judge(recorder)], input=revision, on="revision")
    kept = Kept(online)
    runner = Runner(
        make_agent(drafting("Ship Monday", "Wrong")),
        app=Gate(),
        evaluators=[kept],
        **recorder.providers,
    )
    handle = started(await runner.send(traced, thread.id, "Draft"))
    await handle.wait()
    [result] = await kept.results()
    first, second = await revisions_of(traced, handle.run_id)
    assert (result.key, result.sampled, result.errors) == (handle.run_id, True, ())
    assert len(result.verdicts) == 2
    given = await verdicts(traced)
    assert [(who, event.target, event.value["correct"]) for who, event in given] == [
        ("evaluator:accurate@1", first, True),
        ("evaluator:accurate@1", second, False),
    ]
    assert {event.feedback_type for _, event in given} == {"accuracy"}
    # The evaluation, and the feedback, are in the turn's trace, as for a turn.
    turn = trace_id(recorder.span("invoke_workflow turn"))
    assert trace_id(recorder.spans("evalr.evaluate accurate")[0]) == turn


async def test_a_turn_that_made_no_revision_is_not_judged_on_any(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")
    kept = Kept(OnlineEvaluator([revision_judge(recorder)], input=revision, on="revision"))
    runner = Runner(make_agent(Script(say("Done."))), app=Gate(), evaluators=[kept])
    handle = started(await runner.send(traced, thread.id, "Hello"))
    await handle.wait()
    [result] = await kept.results()
    assert (result.key, result.sampled, result.verdicts) == (handle.run_id, False, ())
    assert await verdicts(traced) == []


async def test_revisions_are_sampled_one_by_one_by_run_artifact_and_version(
    traced: Workspace, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    thread = await traced.create_thread("Launch")
    online = OnlineEvaluator(
        [revision_judge(recorder)], input=revision, on="revision", sample_rate=0.5
    )
    # The ids are random, so a real sample is now and then all of them, or none: take every other.
    asked: dict[str, bool] = {}
    monkeypatch.setattr(
        online.evaluation, "sampled", lambda key: asked.setdefault(key, len(asked) % 2 == 0)
    )
    kept = Kept(online)
    runner = Runner(
        make_agent(drafting("a", "b", "c", "d", "e", "f")), app=Gate(), evaluators=[kept]
    )
    handle = started(await runner.send(traced, thread.id, "Draft"))
    await handle.wait()
    [result] = await kept.results()
    made = await revisions_of(traced, handle.run_id)
    keys = [f"{handle.run_id}:{target.artifact_id}:{target.version}" for target in made]
    assert list(asked) == keys
    chosen = [target for target, key in zip(made, keys, strict=True) if asked[key]]
    assert len(chosen) == len(made) // 2
    assert [event.target for _, event in await verdicts(traced)] == chosen
    assert len(result.verdicts) == len(chosen)


async def test_one_budget_is_shared_by_the_revisions(traced: Workspace, recorder: Recorder) -> None:
    thread = await traced.create_thread("Launch")
    online = OnlineEvaluator(
        [revision_judge(recorder)],
        input=revision,
        on="revision",
        budget=Budget(max_evaluations=1),
    )
    kept = Kept(online)
    runner = Runner(make_agent(drafting("a", "b", "c")), app=Gate(), evaluators=[kept])
    await started(await runner.send(traced, thread.id, "Draft")).wait()
    [result] = await kept.results()
    assert len(result.verdicts) == 1
    assert result.skipped == ("accurate", "accurate")
    assert len(await verdicts(traced)) == 1


async def test_a_revision_failure_is_recorded_with_its_revision(
    traced: Workspace, recorder: Recorder, caplog: pytest.LogCaptureFixture
) -> None:
    thread = await traced.create_thread("Launch")

    def input_for(context: TargetContext) -> Revised:
        if str(context.revision and context.revision.data.get("text")) == "Wrong":
            raise LookupError("no text")
        return revision(context)

    def not_on_artifacts(judged: Revised) -> Helpfulness:
        return Helpfulness(rating=3)

    online = OnlineEvaluator(
        [FunctionEvaluator(not_on_artifacts, verdict_type=Helpfulness, name="turn-only")],
        input=input_for,
        on="revision",
    )
    kept = Kept(online)
    runner = Runner(make_agent(drafting("Wrong", "Fine")), app=Gate(), evaluators=[kept])
    with caplog.at_level(logging.WARNING, logger="artifactr.evals"):
        handle = started(await runner.send(traced, thread.id, "Draft"))
        await handle.wait()
        [result] = await kept.results()
    wrong, fine = await revisions_of(traced, handle.run_id)
    assert result.errors == (
        f"{wrong.artifact_id}@1: input: LookupError: no text",
        f"{fine.artifact_id}@1: turn-only: ValidationFailed: "
        "helpfulness feedback is given on message, thread, turn, not on a artifact",
    )
    assert await verdicts(traced) == []


async def test_only_the_revisions_of_this_turns_run_are_judged(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")
    # A person's revision, and an earlier run's, are in the log but not this turn's.
    await traced.commit(create_artifact(Note(text="By a person"), thread_id=thread.id))
    online = OnlineEvaluator([revision_judge(recorder)], input=revision, on="revision")
    kept = Kept(online)
    runner = Runner(
        make_agent(Script(*drafting("Earlier").steps, *drafting("Later").steps)),
        app=Gate(),
        evaluators=[kept],
    )
    earlier = started(await runner.send(traced, thread.id, "First"))
    await earlier.wait()
    later = started(await runner.send(traced, thread.id, "Second"))
    await later.wait()
    first, second = await kept.results()
    [mine] = await revisions_of(traced, later.run_id)
    assert len(first.verdicts) == len(second.verdicts) == 1
    assert [event.target for _, event in await verdicts(traced)][-1] == mine


async def test_an_archived_artifact_is_a_revision_the_turn_made(
    traced: Workspace, recorder: Recorder
) -> None:
    thread = await traced.create_thread("Launch")
    made = await traced.commit(create_artifact(Note(text="Old"), thread_id=thread.id))
    assert isinstance(made, Applied)
    archiving = Script(call("archive_artifact", artifact_id=made.artifact_id), say("Done."))

    def plain(context: TargetContext) -> Said:
        return Said(said=[])

    def fine(judged: Said) -> Accuracy:
        return Accuracy(correct=True)

    online = OnlineEvaluator(
        [FunctionEvaluator(fine, verdict_type=Accuracy, name="accurate")],
        input=plain,
        on="revision",
    )
    kept = Kept(online)
    runner = Runner(make_agent(archiving), app=Gate(), evaluators=[kept])
    handle = started(await runner.send(traced, thread.id, "Archive it"))
    await handle.wait()
    [result] = await kept.results()
    [archived] = [
        e.event
        for e in await traced.read()
        if e.run_id == handle.run_id and isinstance(e.event, ArtifactArchived)
    ]
    assert len(result.verdicts) == 1
    [(_, given)] = await verdicts(traced)
    assert given.target == ArtifactTarget(
        artifact_id=archived.artifact_id, version=archived.version
    )
