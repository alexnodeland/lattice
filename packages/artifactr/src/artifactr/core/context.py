"""How full a thread is: what its last request used, and what was said since (ADR-0108).

The log already says what each model request used (ADR-0096), so the measured part is read from
it, and only what has been said since is estimated. The sum and its ratio to the model's window
are lattice-core's :func:`~lattice_core.context.context_fill`, which the compaction to come asks
too.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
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
    With no request counted, those messages are all that is known. A run that began before the
    compaction and ended after it counts as a request after it; one whose last request was sent
    before is counted high, the safe side.

    A person's change of the summary (ADR-0117) is counted apart too, since it doesn't make the
    thread's size unknown, as a compaction does. One made while a run was under way counts as in
    its last request, which may be a little low: too low lets a message through, and too high
    could refuse every message there is.

    An undo makes the size known again, unless what it puts back comes of a compaction since the
    count: the thread is then what was counted, but for what the estimates say it has more or less
    of. So whether it is known goes by which version it is, and not by which is longer: or going
    back to one a line shorter would let any message into a full thread.

    With ``kept``, a run that failed or was stopped counts nothing: the thread's history keeps
    none of its messages, so the next request may be far shorter than its last one was.
    """
    asked: dict[RunId, str | None] = {}
    measured: tuple[StepUsage, str | None, RunId] | None = None
    said: list[str] = []
    active: set[RunId] = set()
    crossed: set[RunId] = set()  # the active runs someone compacted the thread during
    doubtful = False  # whether the count was made while someone compacted the thread
    loose: set[CompactionId] = set()  # the versions since that come of a compaction
    latest: CompactionId | None = None  # the version since that is in effect
    since = 0  # how many of `said` were there at the last compaction
    freed = left = 0  # what compactions took out since the count, and what the last one left
    edited = 0  # what people's edits of the summary added since the count
    for envelope in envelopes:
        event = envelope.event
        if isinstance(event, RunStarted):
            asked[event.run_id] = event.model
            active.add(event.run_id)
            crossed.discard(event.run_id)  # it goes on: its next request is after the compaction
        elif isinstance(event, RunEnded | RunPaused):
            active.discard(event.run_id)
            lost = kept and isinstance(event, RunEnded) and event.status != "completed"
            steps = () if event.usage is None or lost else event.usage.steps
            requests = [step for step in steps if step.duration_ms is not None]
            if requests:
                measured = (requests[-1], asked.get(event.run_id), event.run_id)
                said, since, freed, left, edited = [], 0, 0, 0, 0
                doubtful, latest = event.run_id in crossed, None
                loose.clear()
        elif isinstance(event, ThreadCompacted):
            freed += event.tokens_before - event.tokens_after
            since, left, latest = len(said), event.tokens_after, event.compaction_id
            if event.change is None or event.made_from in loose:
                loose.add(latest)
            if event.change == "edited":
                edited += event.tokens_after - event.tokens_before
            elif event.automatic is None:  # by itself, it comes before its run's first request
                crossed |= active
        elif isinstance(event, MessagePosted):
            said.append(event.content)
    least = left + estimate_tokens(*said[since:])
    if measured is None:
        return ThreadUsage(estimated_tokens=least)
    last, model, run_id = measured
    carried = max(last.output_tokens - last.reasoning_tokens, 0)
    tokens = last.input_tokens + carried
    return ThreadUsage(
        measured_tokens=tokens,
        measured_model=model,
        run_id=run_id,
        estimated_tokens=max(estimate_tokens(*said) - freed, least - tokens),
        compacted=doubtful or latest in loose,
        changed_tokens=edited if latest in loose else -freed,
        answer_tokens=0 if last.reasoning_tokens else carried,
    )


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
