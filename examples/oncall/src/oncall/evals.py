"""Evaluating oncall: from engineers' feedback to a judge, online verdicts, replays and measures.

On-call engineers say whether the triage agent got a burst of alerts right: a
:class:`TriageQuality` on its run, given with reflexr's ``give_feedback`` command.

1. :func:`dataset` turns that feedback into an evalr dataset. :func:`triage_input` builds each
   example's input from the run: the alerts that fired it, and the incident it opened, if any.
2. :func:`triage_judge` judges the same input with a function, and :func:`judge_action` runs it
   as an action: the ``oncall:judge-triage`` rule (:data:`oncall.rules.judge_rule`) judges each
   triage run as it succeeds, and records the verdict as feedback from the judge, beside people's.
3. :func:`replay` replays the dataset's alerts against a candidate triage agent in an isolated
   workspace, and judges what it does.
4. :func:`measures` reads rule outcomes and the time to resolution from the log.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from pydantic import BaseModel, Field

from evalr import Dataset, Example, ExperimentResult, FunctionEvaluator, collect
from evalr.memory import InMemoryExperimentTracker
from oncall.events import EVENTS, AlertFired, IncidentOpened, IncidentResolved
from oncall.rules import triage_rule
from oncall.services import OncallDeps
from reflexr import Feedback
from reflexr.core import Envelope, Event, RunSucceeded, RunTarget
from reflexr.evals import (
    EvaluatorAction,
    FeedbackContext,
    LogFeedbackSource,
    Replay,
    RuleOutcomes,
    RunRecord,
    replay_task,
    rule_outcomes,
    run_record,
    time_to_resolution,
)
from reflexr.workspace import Action, Reaction, Workspace

TOLERANCE = 2
"""How far the incident's severity may be from the worst alert's, for the judge."""


class TriageQuality(Feedback, name="triage_quality", targets={"run"}):
    """An engineer's verdict on a triage run: did the agent decide right about the alerts?"""

    correct: bool
    """Whether it opened an incident when it should have, and with a fair severity."""


class Alert(BaseModel):
    """One alert that fired a triage run."""

    severity: int = Field(ge=1, le=10)
    message: str


class Incident(BaseModel):
    """The incident the triage run opened."""

    severity: int = Field(ge=1, le=10)
    summary: str


class TriageInput(BaseModel):
    """What a triage judge reads: the alerts of a burst, and what the agent made of them."""

    service: str
    alerts: list[Alert]
    incident: Incident | None = Field(
        default=None, description="The incident the agent opened; none if it called the burst noise"
    )


def _triage_input(
    service: str, matched: Sequence[Envelope], emitted: Sequence[Envelope]
) -> TriageInput:
    alerts = [
        Alert(severity=e.event.severity, message=e.event.message)
        for e in matched
        if isinstance(e.event, AlertFired)
    ]
    opened = [e.event for e in emitted if isinstance(e.event, IncidentOpened)]
    incident = Incident(severity=opened[0].severity, summary=opened[0].summary) if opened else None
    return TriageInput(service=service, alerts=alerts, incident=incident)


def triage_input(context: FeedbackContext[TriageQuality]) -> TriageInput:
    """Build the input from the run a piece of feedback is about.

    It is the input builder for the dataset; :func:`judged_input` builds the same thing for the
    judge rule, and :func:`replayed` for a replay, so the judge reads the same in each.
    """
    assert context.run is not None, "feedback is given on runs"
    return record_input(context.run)


def record_input(record: RunRecord) -> TriageInput:
    """The input for a run: its service, the alerts that fired it, and the incident it opened."""
    return _triage_input(str(record.run.scope["service"]), record.matched, record.emitted)


def _judged_run_id(reaction: Reaction[OncallDeps]) -> str:
    event = reaction.events[-1].event
    assert isinstance(event, RunSucceeded)
    return event.run_id


async def judged_input(reaction: Reaction[OncallDeps]) -> TriageInput:
    """The judge rule's input: the triage run whose success fired the rule."""
    return record_input(await run_record(reaction.workspace, _judged_run_id(reaction)))


async def judged_run(reaction: Reaction[OncallDeps]) -> RunTarget:
    """What the judge's verdict is about: the triage run whose success fired the rule."""
    return RunTarget(run_id=_judged_run_id(reaction))


def worst(alerts: Sequence[Alert]) -> int:
    """The highest severity among alerts."""
    return max(alert.severity for alert in alerts)


def triage_correct(triage: TriageInput) -> TriageQuality:
    """The function judge: a burst that says different things is an incident, of fair severity.

    One check repeating itself is noise, and the agent should not open an incident for it.
    """
    is_incident = len({alert.message for alert in triage.alerts}) > 1
    if triage.incident is None:
        return TriageQuality(correct=not is_incident)
    fair = abs(triage.incident.severity - worst(triage.alerts)) <= TOLERANCE
    return TriageQuality(correct=is_incident and fair)


def triage_judge() -> FunctionEvaluator[TriageInput, TriageQuality]:
    """The judge of triage runs: a function here, and a model's judge in a real application."""
    return FunctionEvaluator(
        triage_correct, verdict_type=TriageQuality, name="triage-judge", version="1"
    )


def judge_action() -> EvaluatorAction[OncallDeps, TriageInput, TriageQuality]:
    """The judge as an action: judges the run and records its verdict as the judge's feedback."""
    return EvaluatorAction(
        triage_judge(), input=judged_input, target=judged_run, name="judge-triage"
    )


async def dataset(workspace: Workspace) -> Dataset[TriageInput, TriageQuality]:
    """Engineers' triage feedback in a workspace, as an evalr dataset.

    The judge's own verdicts are left out: it must not be measured against itself.
    """
    source = LogFeedbackSource(
        workspace,
        feedback_type=TriageQuality,
        input_type=TriageInput,
        input=triage_input,
        include_evaluators=False,
    )
    return await collect("oncall-triage", source)


def alerts(example: Example[TriageInput, TriageQuality]) -> list[Event]:
    """The events to replay for an example: its alerts, in order."""
    return [
        AlertFired(service=example.input.service, severity=a.severity, message=a.message)
        for a in example.input.alerts
    ]


def replayed(replay: Replay) -> TriageInput:
    """What a replayed triage did, read as a live run is, so the same judge judges it."""
    [done] = replay.runs
    by_seq = {envelope.seq: envelope for envelope in replay.log}
    matched = [by_seq[seq] for seq in done.matched]
    return _triage_input(str(done.scope["service"]), matched, replay.emitted)


async def replay(
    action: Action[OncallDeps], examples: Dataset[TriageInput, TriageQuality]
) -> ExperimentResult[TriageInput]:
    """Replay each example's alerts against a candidate triage action, and judge what it does.

    Args:
        action: The candidate, such as :func:`oncall.triage.triage_action` on another model.
        examples: The dataset, from :func:`dataset`.
    """
    task = replay_task(
        rule=triage_rule,
        action=action,
        deps=OncallDeps(),
        events=alerts,
        output=replayed,
        event_types=EVENTS,
    )
    return await InMemoryExperimentTracker().run_experiment(
        "oncall-triage", dataset=examples, task=task, evaluators=[triage_judge()]
    )


def resolves(envelope: Envelope) -> bool:
    """Whether an envelope is an incident's resolution."""
    return isinstance(envelope.event, IncidentResolved)


@dataclass(frozen=True)
class Measures:
    """oncall's end-to-end measures, from its log.

    Attributes:
        outcomes: How each rule's runs ended: succeeded, retried, dead-lettered, intervened in.
        resolution: The time from the first event of each resolved causal chain to its
            incident's resolution, by correlation id.
    """

    outcomes: dict[str, RuleOutcomes]
    resolution: dict[str, timedelta]


async def measures(workspace: Workspace) -> Measures:
    """Measure each rule's outcomes and each incident's time to resolution from the log."""
    return Measures(
        outcomes=await rule_outcomes(workspace),
        resolution=await time_to_resolution(workspace, resolves=resolves),
    )
