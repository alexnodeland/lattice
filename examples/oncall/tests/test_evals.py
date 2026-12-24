"""The evaluation loop, offline: feedback to a dataset, a judge as a rule, replays and measures.

Every model is a scripted one, and the judge is a function: nothing calls a provider.
"""

from datetime import timedelta

import pytest
from conftest import START, FakeClock, Script, call, triage

from oncall.app import Oncall
from oncall.evals import (
    Alert,
    Incident,
    TriageInput,
    TriageQuality,
    dataset,
    measures,
    replay,
    triage_correct,
)
from oncall.events import AlertFired
from oncall.triage import triage_action
from reflexr import UserActor
from reflexr.core import EvaluatorActor, FeedbackGiven, RunTarget
from reflexr.workspace import Workspace

MESSAGES = ["5xx rate above 5%", "p99 latency above 2s", "5xx rate above 5%"]


async def alerts(oncall: Oncall, *messages: str, service: str = "api") -> Workspace:
    """Fire one alert per message at ``service`` and let the reactor work through the chain."""
    workspace = await oncall.workspaces.open("demo", "prod", actor=UserActor(id="alice"))
    await workspace.publish_many(
        [AlertFired(service=service, severity=8, message=message) for message in messages]
    )
    await oncall.reactor.settle()
    return workspace


async def test_the_judge_rule_records_a_verdict_beside_the_engineers(
    oncall: Oncall, script: Script
) -> None:
    script.steps += triage(severity=8)
    workspace = await alerts(oncall, *MESSAGES)

    [triaged] = await workspace.runs(rule="oncall:triage")
    [judged] = await workspace.runs(rule="oncall:judge-triage")
    assert judged.status == "succeeded"
    [verdict] = [e for e in await workspace.read() if isinstance(e.event, FeedbackGiven)]
    assert verdict.actor == EvaluatorActor(name="triage-judge", version="1")
    assert verdict.event == FeedbackGiven(
        feedback_type="triage_quality",
        target=RunTarget(run_id=triaged.id),
        value={"correct": True},
    )
    assert [r.rule for r in await workspace.runs()].count("oncall:judge-triage") == 1, (
        "the judge does not judge itself"
    )


async def test_engineers_feedback_becomes_a_dataset_without_the_judges_verdicts(
    oncall: Oncall, script: Script
) -> None:
    script.steps += triage(severity=5)  # too low for alerts of 8: the judge says wrong
    workspace = await alerts(oncall, *MESSAGES)
    [triaged] = await workspace.runs(rule="oncall:triage")
    given = await workspace.give_feedback(
        TriageQuality(correct=True), on=RunTarget(run_id=triaged.id)
    )

    examples = await dataset(workspace)

    [example] = list(examples)
    assert (example.id, example.verdict) == (given.id, TriageQuality(correct=True))
    assert example.input == TriageInput(
        service="api",
        alerts=[Alert(severity=8, message=m) for m in MESSAGES],
        incident=Incident(severity=5, summary="api is failing"),
    )
    assert example.metadata["given_by"] == "user:alice"
    verdicts = [e for e in await workspace.read() if isinstance(e.event, FeedbackGiven)]
    assert [
        (e.actor.kind, e.event.value) for e in verdicts if isinstance(e.event, FeedbackGiven)
    ] == [
        ("evaluator", {"correct": False}),
        ("user", {"correct": True}),
    ]


async def test_a_candidate_agent_is_replayed_over_the_dataset_and_judged(
    oncall: Oncall, script: Script
) -> None:
    script.steps += triage(severity=8)
    workspace = await alerts(oncall, *MESSAGES)
    [triaged] = await workspace.runs(rule="oncall:triage")
    await workspace.give_feedback(TriageQuality(correct=True), on=RunTarget(run_id=triaged.id))
    examples = await dataset(workspace)

    careless = Script(*triage(severity=2))
    noisy = Script(call("final_result", severity=3, summary="noise"))
    results = [
        await replay(triage_action(candidate.model), examples) for candidate in (careless, noisy)
    ]

    incidents = [[i.output.incident for i in r.items if i.output] for r in results]
    assert incidents == [[Incident(severity=2, summary="api is failing")], [None]]
    assert [
        [v.value for v in r.verdicts("triage-judge", verdict_type=TriageQuality).values()]
        for r in results
    ] == [[TriageQuality(correct=False)], [TriageQuality(correct=False)]]
    assert "5xx rate above 5%" in careless.sent(0)[0], "the candidate saw the example's alerts"


@pytest.mark.parametrize(
    ("messages", "incident", "correct"),
    [
        (["a", "b"], Incident(severity=8, summary="s"), True),
        (["a", "b"], Incident(severity=10, summary="s"), True),
        (["a", "b"], Incident(severity=5, summary="s"), False),
        (["a", "b"], None, False),
        (["flapping", "flapping"], None, True),
        (["flapping", "flapping"], Incident(severity=8, summary="s"), False),
    ],
)
def test_the_judge_wants_incidents_for_real_bursts_of_fair_severity(
    messages: list[str], incident: Incident | None, correct: bool
) -> None:
    triage_input = TriageInput(
        service="api",
        alerts=[Alert(severity=8, message=m) for m in messages],
        incident=incident,
    )
    assert triage_correct(triage_input) == TriageQuality(correct=correct)


async def test_the_log_measures_rule_outcomes_and_time_to_resolution(
    oncall: Oncall, script: Script, clock: FakeClock
) -> None:
    script.steps += triage()
    workspace = await oncall.workspaces.open("demo", "prod", actor=UserActor(id="alice"))
    await workspace.publish_many(
        [AlertFired(service="api", severity=8, message=m) for m in MESSAGES]
    )
    clock.advance(90)
    await oncall.reactor.settle()

    found = await measures(workspace)

    assert {rule: (o.runs, o.succeeded, o.dead_lettered) for rule, o in found.outcomes.items()} == {
        "oncall:triage": (1, 1, 0),
        "oncall:judge-triage": (1, 1, 0),
        "oncall:runbook": (1, 1, 0),
    }
    [resolution] = found.resolution.values()
    assert resolution == timedelta(seconds=90)
    assert START + resolution == clock.now
