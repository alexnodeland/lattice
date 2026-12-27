"""Whether a thread is too full for a message, and what could make it fit (ADR-0115).

Only the thread's history says what compacting it could free, so this is worked out here and not
in core. No model is asked. One answer serves three questions, so that they can't disagree:
whether a message is refused, what a turn does by itself to make room, and what a refusal offers.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic_ai import ModelMessage, ModelMessagesTypeAdapter, ModelResponse, ThinkingPart

from artifactr.agent.compaction import (
    AROUND,
    AS_LITTLE_AS_CAN_BE,
    Keeps,
    Written,
    added_to,
    cleared,
    cover_of,
    cut_of,
    grown_old,
    message_tokens,
    newest_turn,
    told_again,
    view,
)
from artifactr.agent.summary import instruction, listed
from artifactr.core import (
    Carried,
    CompactionId,
    Cut,
    Thread,
    ThreadContext,
    ThreadLimits,
    ThreadUsage,
    TooFull,
    full_for,
    new_compaction_id,
)
from artifactr.core.context import TENTH, line_tokens
from artifactr.workspace import HistoryChunk
from lattice_core.context import estimate_tokens

__all__ = ["Compactable", "Fullness"]


class Compactable:
    """What compacting a thread now could free, in tokens, by estimate.

    Args:
        thread: The thread, as whoever it is compacted for sees it.
        saved: Its history.
        context: How full it is, with the limits in effect: how it is compacted, and how much of
            it stays.
        compaction_id: The compaction's id, which the estimate is made under.
        message: The tokens of the message that is to be sent next, which has to fit too.
        least: Whether to keep as little as can be, to know what the thread can be brought to.
    """

    def __init__(
        self,
        thread: Thread,
        saved: Sequence[HistoryChunk],
        context: ThreadContext,
        compaction_id: CompactionId | None = None,
        *,
        message: int = 0,
        least: bool = False,
    ) -> None:
        self.chunks: list[list[ModelMessage]] = [
            ModelMessagesTypeAdapter.validate_json(chunk.messages) for chunk in saved
        ]
        self._seqs = [chunk.seq for chunk in saved]
        self._in_effect = thread.compaction
        self._id = compaction_id or new_compaction_id()
        self._again = told_again(self.chunks, thread.compaction, thread.focus)
        self.keeps = self._keeps(context, message, least=least)
        self._old = grown_old(self.chunks, thread.compaction, self.keeps)
        self.covers = cover_of(self.chunks, thread.compaction, self.keeps)
        """Where a new summary would end, or ``None`` where there is nothing for one to cover."""

        self.clearing = self.cut()
        """What leaving old tool results out would cut, if there are any."""

        self.cleared = self.frees(self.clearing)
        """What that frees."""

        shortest = None if self.covers is None else self.cut(AS_LITTLE_AS_CAN_BE)
        self.at_best = self.frees(shortest)
        """What it frees with a summary as short as one gets; 0 with nothing to cover."""

    def cut(self, written: Written | None = None, carries: Sequence[Carried] = ()) -> Cut | None:
        """Where to cut the thread, with what was written of its summary."""
        return cut_of(
            self.chunks,
            self._in_effect,
            self._id,
            keeps=self.keeps,
            covers=self.covers,
            written=written,
            carries=carries,
        )

    def _keeps(self, context: ThreadContext, message: int, *, least: bool) -> Keeps | None:
        """How much of the thread each part of it may take once it is compacted (ADR-0116).

        It goes by the messages as a request sends them now, and by no more of them than there
        would be where the thread is compacted by itself: one that outgrew that keeps no more. And
        it leaves what a compaction by itself must, a tenth of the maximum below the start, beside
        the message, the instructions, the tools, the artifacts that are shown again and a
        summary's own wording.
        """
        if context.limits is None:
            return None
        limits, room = context.limits, None
        flat = [message for chunk in self.chunks for message in chunk]
        size = message_tokens(view(flat, self._in_effect, search=True))
        start, most = limits.compact_at.tokens, limits.context_max.value
        if start is not None and most is not None:
            beside = max((context.counted_tokens or 0) - size, 0) + self._again + AROUND
            room = max(start - -(-most // TENTH) - beside - message, 0)
            size = min(size, start)
        if least:
            room = 0
        newest = newest_turn(self.chunks)
        noted = 0
        if (was := self._in_effect) is not None:
            noted = sum(line_tokens(line) for line in was.lines if not line.faded)
            noted += estimate_tokens(added_to(was)) if was.added else 0
        how, percent = limits.compact_how.value, limits.compact_keep.value
        return Keeps.of(how, percent, size, room, newest, noted)

    def frees(self, cut: Cut | None) -> int:
        """What a cut frees, less the artifacts the thread shows again after it."""
        return 0 if cut is None else cut.tokens_before - cut.tokens_after - self._again

    @property
    def newest_old(self) -> int:
        """The ``seq`` of the newest chunk a new summary would cover, or 0."""
        return self._seqs[self._old[-1]] if self._old else 0

    def grown_since(self, seq: int) -> int:
        """The tokens of what has grown old since a summary was asked for up to ``seq``."""
        since = [m for i in self._old if self._seqs[i] > seq for m in self.chunks[i]]
        return message_tokens(cleared(since, self._in_effect))

    def unkept(self, seq: int, maximum: int) -> bool:
        """Whether a summary that was needed up to ``seq`` came to nothing, a short while ago.

        That is until a tenth of the maximum has grown old since, or until what it was to cover is
        summarized after all.
        """
        still = any(self._seqs[i] <= seq for i in self._old)
        return still and self.grown_since(seq) * TENTH < maximum

    def readable(self, context: ThreadContext) -> bool:
        """Whether the model could read the request for a summary.

        It is the thread's own next request, with one instruction at its end (ADR-0112).
        """
        if self.covers is None:
            return False
        window, used = context.fill.window.tokens, context.counted_tokens or 0
        older = listed([message for i in self._old for message in self.chunks[i]])
        earlier = self._in_effect is not None and self._in_effect.summarizes_to is not None
        asked = instruction("", older, earlier=earlier)
        return window is None or used + estimate_tokens(asked) < window

    def carried(self, usage: ThreadUsage) -> int:
        """What the next request carries of the last one counted: not what the model thought.

        A provider that doesn't say how much of an answer was thinking has it counted with the
        answer. Where the model did think, the answer is then worth what it says, by estimate.
        """
        answers = (m for chunk in self.chunks for m in chunk if isinstance(m, ModelResponse))
        last = next(reversed([*answers]), None)
        counted = usage.measured_tokens or 0
        if last is None or not any(isinstance(part, ThinkingPart) for part in last.parts):
            return counted
        return counted - max(usage.answer_tokens - message_tokens([last]), 0)

    def fullness(
        self, usage: ThreadUsage, context: ThreadContext, message: int, *, unkept: int
    ) -> "Fullness | None":
        """Whether the thread is too full for a message of this many tokens, where it is known.

        Args:
            usage: The thread's size by the last run it kept.
            context: The context that makes.
            message: The message's tokens.
            unkept: The ``seq`` up to which a summary was last needed, asked for and not kept.
        """
        fill = context.fill.model_copy(update={"measured_tokens": self.carried(usage)})
        full = full_for(context.model_copy(update={"fill": fill}), message)
        if full is None or context.limits is None:
            return None
        return Fullness(
            full=full,
            limits=context.limits,
            cleared=self.cleared,
            summarized=self.at_best if self.readable(context) else None,
            unkept=self.unkept(unkept, full.maximum),
        )


@dataclass(frozen=True)
class Fullness:
    """A thread that is too full for a message, and what compacting it could do about that."""

    full: TooFull
    limits: ThreadLimits
    cleared: int
    """The tokens that leaving old tool results out would free, which asks no model."""

    summarized: int | None
    """Those that a summary would, at best; ``None`` where the model couldn't be asked for one."""

    unkept: bool
    """Whether a summary was needed a short while ago and came to nothing."""

    @property
    def clears(self) -> bool:
        """Whether clearing alone makes the message fit."""
        return self.full.fits(self.cleared)

    @property
    def sums(self) -> bool:
        """Whether a summary could make it fit, if the model writes a short one."""
        return self.summarized is not None and self.full.fits(self.summarized)

    @property
    def by_itself(self) -> bool:
        """Whether the thread's next turn would try to make it fit, if it compacts by itself."""
        return self.clears or (self.sums and not self.unkept)

    @property
    def compacting(self) -> bool:
        """Whether compacting it on demand could make the message fit.

        A summary that came to nothing is offered again only where the model couldn't read the
        message otherwise: there is nothing else to do in the thread then.
        """
        again = not self.unkept or self.limits.context_max.source == "model"
        return self.clears or (self.sums and again)

    @property
    def raisable(self) -> bool:
        """Whether the thread may have a maximum that holds the message."""
        ceiling = self.limits.context_max.ceiling
        return ceiling is None or ceiling >= self.full.needed

    @property
    def refuses(self) -> bool:
        """Whether the message is refused.

        It isn't where the turn would make room by itself. Past what the model can read, it is.
        A maximum that somebody set is no lower, as it is read here, than what this thread can be
        brought to: a setting knows no thread, and one too low for this one would lock it. The
        thread's own is held to where it can be raised, since that is a way out too, unless a
        summary has just come to nothing: not everyone who may post may raise it.
        """
        if self.limits.compact_auto.value and self.by_itself:
            return False
        source = self.limits.context_max.source
        if source == "model":
            return True
        freed = self.cleared if self.unkept or self.summarized is None else self.summarized
        raises = source == "chat" and self.raisable and not self.unkept
        return self.full.takes_one(freed) or raises
