"""How full a thread is: what its last request used, and what was said since (ADR-0108).

The log already says what each model request used (ADR-0096), so the measured part is read from
it, and only what has been said since is estimated. The sum and its ratio to the model's window
are lattice-core's :func:`~lattice_core.context.context_fill`, which the compaction to come asks
too.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Final

from pydantic import BaseModel, ConfigDict

from artifactr.core.events import (
    Envelope,
    MessagePosted,
    RunEnded,
    RunPaused,
    RunStarted,
    Section,
    StepUsage,
    SummaryLine,
    ThreadCompacted,
)
from artifactr.core.ids import CompactionId, RunId
from artifactr.core.limits import ThreadLimits, TooFull, reply_room
from lattice_core.context import (
    BYTES_PER_TOKEN,
    ContextFill,
    ContextWindow,
    context_fill,
    estimate_tokens,
)

__all__ = [
    "PAGE",
    "CompactionDue",
    "ThreadContext",
    "ThreadUsage",
    "compaction_due",
    "faded",
    "full_for",
    "line_tokens",
    "takes_more",
    "thread_context",
    "thread_usage",
]

PAGE: Final = 200
"""How many of a thread's envelopes a read takes at a time, newest first, while it looks for the
last request that measured the thread."""


class ThreadUsage(BaseModel):
    """What a thread's log says of its size: the last request's count, and what came after."""

    model_config = ConfigDict(frozen=True)

    measured_tokens: int | None = None
    """What the thread's last model request used, its prompt and its answer, as the provider
    counted them; ``None`` where no request has been counted, including every run recorded before
    ADR-0096 counted each request."""
    measured_model: str | None = None
    """The model that request asked for, as ``run_started`` says, by the host's name for it;
    ``None`` for the agent's own. Meaningless where nothing was measured."""
    run_id: RunId | None = None
    """The run that request belonged to."""
    estimated_tokens: int = 0
    """An estimate of the messages posted since that request's run ended, or of every message,
    where none was measured. What a compaction since that request took out is taken off, by the
    compaction's own estimate (ADR-0110), so it is below 0 where more was taken out than said."""
    compacted: bool = False
    """Whether someone compacted the thread since that request, or while its run was under way: its
    count may then be of the thread as it was before (ADR-0115). A person's change of the summary
    is no such thing."""
    changed_tokens: int = 0
    """What people's changes of the thread's summary added to it since that request, less what they
    took out, and what undoing a compaction put back (ADR-0117). Each is measured before and
    after, so a thread is as well known after one as before it."""
    answer_tokens: int = 0
    """Of ``measured_tokens``, that request's answer, where the provider didn't say that any of it
    was reasoning; 0 where it did. A model that thinks may have thought for some of it, which the
    next request doesn't carry."""
    uncounted: bool = False
    """Whether the last run that made requests had none counted (ADR-0120): the provider answered
    and left its usage out, which the log records as 0 input tokens. The thread has then grown by
    an amount nobody knows, so an older run's count isn't used either; ``run_id`` says that run,
    and ``estimated_tokens`` is of the messages since its end only."""


def thread_usage(envelopes: Iterable[Envelope], *, kept: bool = False) -> ThreadUsage:
    """Read a thread's size from its log: the last counted request, and the messages after it.

    ``envelopes`` are one thread's, oldest first. The last request is the last step with a
    duration of the latest run that recorded steps, ended or paused: a stopped or failed run's
    extra step for what no response ended isn't a request. Its answer counts with its prompt,
    since the next request carries it, less the tokens the model spent reasoning where the
    provider says so (``reasoning_tokens``): a reasoning model's thinking is not sent back.

    What the estimate covers is the messages posted after that run's end, notices included. A
    tool's result is part of a run, and so of its measurement; a message that reached the run
    after its last request, or was posted while it ran, is left out.

    A compaction (ADR-0110) makes the next request shorter than the last one counted, by about
    what it estimated it took out. That is taken off until a request is counted again, and the
    count, which holds the instructions and the tools, stays the basis. An estimate may be well
    over in some languages, so the whole is never put below the messages the compaction leaves.
    With no request counted, those messages are all that is known.

    A person's change of the summary (ADR-0117) is counted apart too, since it doesn't make the
    thread's size unknown, as a compaction does.

    What was done to the thread while a run was under way is told by when its last request was
    sent. After that, the count is of the thread as it was before, so it is as if it was done
    after the run. Before it, the count has it. A compaction may still have been a moment too late
    to be read by that request, so the size isn't taken as known by it.

    An undo makes the size known again, unless what it puts back comes of a compaction since the
    count: the thread is then what was counted, but for what the estimates say it has more or less
    of. So whether it is known goes by which version it is, and not by which is longer: or going
    back to one a line shorter would let any message into a full thread.

    A request that was answered with 0 input tokens wasn't counted (ADR-0120): no prompt is empty,
    so the provider left its usage out. In the latest run that made requests, the last request that
    was counted measures the thread, if any was. If none was, the thread is ``uncounted``, and an
    older run's count isn't used, as the thread has grown since by an amount nobody knows. What was
    said, freed and left since starts again at that run's end, as at a count, and a later counted
    request makes the size known again. A request that was stopped or failed (no duration) is none.

    With ``kept``, a run that failed or was stopped counts nothing: the thread's history keeps
    none of its messages, so the next request may be far shorter than its last one was. One
    that reached its limit of requests was stopped and kept them all (ADR-0119), so it counts.
    """
    asked: dict[RunId, str | None] = {}
    measured: tuple[StepUsage | None, str | None, RunId] | None = None  # None: uncounted
    said: list[str] = []
    during: dict[RunId, list[tuple[datetime, ThreadCompacted]]] = {}  # by each active run
    since = _Since()
    for envelope in envelopes:
        event = envelope.event
        if isinstance(event, RunStarted):
            asked[event.run_id] = event.model
            during[event.run_id] = []  # one that goes on: its next request is after all of them
        elif isinstance(event, RunEnded | RunPaused):
            versions = during.pop(event.run_id, [])
            lost = kept and isinstance(event, RunEnded) and not event.kept
            steps = () if event.usage is None or lost else event.usage.steps
            requests = [step for step in steps if step.duration_ms is not None]
            if requests:
                counted = [n for n, step in enumerate(requests) if step.input_tokens > 0]
                last = requests[counted[-1]] if counted else None
                measured = (last, asked.get(event.run_id), event.run_id)
                said, since = [], _Since()
                # The last counted request was sent at least as long before the run's end as the
                # requests from it on took.
                taken = sum(r.duration_ms or 0 for r in requests[counted[-1] if counted else 0 :])
                sent = envelope.ts - timedelta(milliseconds=taken)
                for at, version in versions:
                    since.takes(version, said=0, counted=at <= sent)
        elif isinstance(event, ThreadCompacted):
            since.takes(event, said=len(said))
            for versions in during.values():
                versions.append((envelope.ts, event))
        elif isinstance(event, MessagePosted):
            said.append(event.content)
    least = since.left + estimate_tokens(*said[since.said :])
    if measured is None:
        return ThreadUsage(estimated_tokens=least)
    last, model, run_id = measured
    if last is None:
        return ThreadUsage(run_id=run_id, estimated_tokens=least, uncounted=True)
    carried = max(last.output_tokens - last.reasoning_tokens, 0)
    tokens = last.input_tokens + carried
    unknown = since.latest in since.compacted
    return ThreadUsage(
        measured_tokens=tokens,
        measured_model=model,
        run_id=run_id,
        estimated_tokens=max(estimate_tokens(*said) - since.freed, least - tokens),
        compacted=unknown,
        changed_tokens=since.edited if unknown else -since.freed,
        answer_tokens=0 if last.reasoning_tokens else carried,
    )


@dataclass
class _Since:
    """What compactions, and changes of them, did to a thread since its last request's count."""

    latest: CompactionId | None = None
    """The version in effect, if any was made since."""

    compacted: set[CompactionId] = field(default_factory=set[CompactionId])
    """The versions that come of a compaction since: with one of them, the size isn't known."""

    said: int = 0
    """How many messages of those since were there as the version in effect was made."""

    left: int = 0
    """The tokens of the messages that it left."""

    freed: int = 0
    edited: int = 0
    """What people's edits of the summary added, which ``freed`` has too."""

    def takes(self, event: ThreadCompacted, *, said: int, counted: bool = False) -> None:
        """Take one more version. ``counted`` is one the last request was sent after."""
        self.latest = event.compaction_id
        if counted:  # but perhaps not read by it, unless it made room for its own run
            unknown = event.change != "edited" and event.automatic is None
        else:
            unknown = event.change is None
        if unknown or event.made_from in self.compacted:
            self.compacted.add(self.latest)
        if counted:
            return
        self.said, self.left = said, event.tokens_after
        more = event.tokens_after - event.tokens_before
        self.freed -= more
        self.edited += more if event.change == "edited" else 0


class ThreadContext(BaseModel):
    """How full a thread is for the model that will answer its next message."""

    model_config = ConfigDict(frozen=True)

    model: str | None = None
    """The model the fullness is for: the one the next message asks for, or ``None`` for the
    agent's own."""
    measured_model: str | None = None
    """The model the last measured request asked for; ``None`` for the agent's own, or where
    nothing was measured."""
    fill: ContextFill
    """How full it is of what the model can read: the measured part and the estimated part apart
    (ADR-0108)."""

    limits: ThreadLimits | None = None
    """The limits in effect: whether it is compacted by itself, from where, its maximum, who set
    each, and the most anyone in the chat can set (ADR-0113). A workspace's read always says
    them; ``None`` is a context built without, as every one was before they were."""

    fraction_of_maximum: float | None = None
    """How full it is of the maximum in use, which may be less than the model can read: 1.0 is
    full. ``None`` where nothing measured it, or there is no maximum."""

    changed_tokens: int = 0
    """What people's changes of its summary, and undoing a compaction, added since the last
    measured request, less what they took out (ADR-0117). ``fill``'s estimated part has it too."""

    @property
    def counted_tokens(self) -> int | None:
        """What the last measured request would use with its summary as it is now.

        It has nothing that was said since, and is ``None`` where nothing was measured.
        """
        used = self.fill.measured_tokens
        return None if used is None else used + self.changed_tokens


TENTH: Final = 10
"""A compaction by itself has to be worth a tenth of a thread's maximum (ADR-0114): one part in
this many is what it must leave below the start, what it must free once a model was asked, and
what must have grown old since a model was last asked."""


@dataclass(frozen=True)
class CompactionDue:
    """A thread at the size it is to be compacted at by itself, or above it, in tokens."""

    used: int
    start: int
    maximum: int

    @property
    def tenth(self) -> int:
        """The least a compaction by itself is worth: a tenth of the maximum, rounded up."""
        return -(-self.maximum // TENTH)

    def leaves_room(self, freed: int) -> bool:
        """Whether freeing this many leaves the thread a tenth of its maximum below the start.

        A compaction loses the prompt cache once, so one that frees less isn't worth it: the next
        turn or two would ask for another, and lose it again.
        """
        return self.used - freed <= self.start - self.tenth


def compaction_due(context: ThreadContext, *, message: int = 0) -> CompactionDue | None:
    """Whether a thread is to be compacted by itself before its next turn, by its size alone.

    Only where it is known to be: it is on, there is a maximum, and a request has measured the
    thread. One measured by another model counts, though its tokenizer counts differently: to
    compact a little early or late does no harm.

    Args:
        context: How full the thread is.
        message: The tokens of the message the turn is for. It counts even where the context
            doesn't: one posted while the last counted run went on is left out of that
            (:func:`thread_usage`).
    """
    limits, used = context.limits, context.fill.used_tokens
    if limits is None or not limits.compact_auto.value or used is None:
        return None
    used = max(used, (context.counted_tokens or 0) + message)
    start, most = limits.compact_at.tokens, limits.context_max.value
    if start is None or most is None or used < start:
        return None
    return CompactionDue(used=used, start=start, maximum=most)


def full_for(context: ThreadContext, message: int) -> TooFull | None:
    """Whether a thread is too full for a message of this many tokens, where that is known.

    ``context`` is by the last run the thread kept (:func:`thread_usage`). What it goes by is the
    last request's count, what people changed of its summary since, and the message, and not
    :attr:`~lattice_core.context.ContextFill.used_tokens`: that has every message since, and the
    notices among them, which the agent isn't told of unless its application asks, and those whose
    turn was refused reach no request. Only a request counts the thread again, so a thread they
    filled would stay full for good (ADR-0115).

    ``None`` wherever any of it isn't known: nothing measured the thread, or another model did,
    the settings couldn't be read, or there is no maximum. A request that used more than the model
    is said to read shows that figure to be wrong, so that isn't known either.
    """
    known = _known(context, message)
    return None if known is None or known.fits(0) else known


def takes_more(context: ThreadContext, more: int) -> bool:
    """Whether a thread could still take a message and answer it with this many tokens more.

    It is the check a message has (:func:`full_for`), of a message as long as what is kept for a
    reply, and as there, what isn't known refuses nothing. But it goes by what a compaction freed
    since the last count too. A message is let through after any compaction, since its request
    counts the thread again; a change of a summary makes none.
    """
    known, used = _known(context, 0), context.fill.used_tokens
    return known is None or used is None or replace(known, used=used).takes_one(-more)


def would_compact(context: ThreadContext, more: int) -> bool:
    """Whether a thread this many tokens longer would be compacted by itself at its next message.

    That is one as long as what is kept for a reply, as for :func:`takes_more`; and where the
    thread's size or its limits aren't known, none would.
    """
    limits, used = context.limits, context.fill.used_tokens
    if limits is None or not limits.compact_auto.value or used is None:
        return False
    start, most = limits.compact_at.tokens, limits.context_max.value
    return start is not None and most is not None and used + more + reply_room(most) >= start


def _known(context: ThreadContext, message: int) -> TooFull | None:
    """How full a thread is with a message, or ``None`` wherever any of it isn't known."""
    limits, fill = context.limits, context.fill
    if limits is None or limits.unread or fill.basis != "measured":
        return None
    counted, most = fill.measured_tokens, limits.context_max.value
    used = context.counted_tokens
    if counted is None or used is None or most is None:
        return None
    if limits.context_max.source == "model" and counted > most:
        return None
    return TooFull(used=used, message=message, maximum=most)


def thread_context(
    usage: ThreadUsage,
    *,
    model: str | None,
    window: ContextWindow,
    limits: ThreadLimits | None = None,
    own_model: str | None = None,
) -> ThreadContext:
    """How full a thread is for ``model``, which holds ``window``.

    Args:
        usage: What the thread's log says (:func:`thread_usage`).
        model: The model the next message asks for, ``None`` for the agent's own.
        window: What that model holds, or unknown.
        limits: The thread's limits in effect (:func:`~artifactr.core.limits_in_effect`), which
            the context then says too.
        own_model: The host's name for the agent's own model, if it has one. A thread measured
            by it, asked for as ``None``, is then measured for it by its name too, and the other
            way round.
    """
    asked, measured = (own_model if m is None else m for m in (model, usage.measured_model))
    fill = context_fill(
        window,
        measured_tokens=usage.measured_tokens,
        estimated_tokens=usage.estimated_tokens,
        same_model=asked == measured,
        uncounted=usage.uncounted,
    )
    used, most = fill.used_tokens, None if limits is None else limits.context_max.value
    return ThreadContext(
        model=model,
        measured_model=usage.measured_model,
        fill=fill,
        limits=limits,
        fraction_of_maximum=None if used is None or most is None else used / most,
        changed_tokens=usage.changed_tokens,
    )


_FADES: Final[tuple[Section, ...]] = ("replies", "facts", "open", "decided", "goal", "limits")
"""The order in which a summary's sections fade. How a reply began says least, an exact value can be
looked up again, and what must not be done is what a chat can least afford to lose (ADR-0116)."""


def line_tokens(line: SummaryLine) -> int:
    """What a line adds, by estimate, to the message it is sent in with the others."""
    sent = f'- {line.text} (said: "{line.quote}")\n'
    return math.ceil(len(sent.encode()) / BYTES_PER_TOKEN)


def faded(lines: Sequence[SummaryLine], most: int | None) -> tuple[SummaryLine, ...]:
    """A summary's lines, with those that no longer fit marked as ``faded``.

    The oldest of a section goes first, and a section is gone before the next one fades. A line is
    never dropped or rewritten, and one that has faded stays so: it was gone from the chat's start
    already, and to bring it back would change that start again.

    Args:
        lines: Every line in effect, oldest first.
        most: The most tokens those that are sent may take, or ``None`` for no such limit.
    """
    if most is None:
        return tuple(lines)
    sizes = [line_tokens(line) for line in lines]
    left = sum(size for size, line in zip(sizes, lines, strict=True) if not line.faded)
    gone: set[int] = set()
    for section in _FADES:
        for number, line in enumerate(lines):
            if left > most and line.section == section and not line.faded:
                gone.add(number)
                left -= sizes[number]
    return tuple(
        line.model_copy(update={"faded": True}) if number in gone else line
        for number, line in enumerate(lines)
    )
