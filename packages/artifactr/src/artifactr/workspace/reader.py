"""Whose private chats and files a handle reads, which is apart from whom it acts as (ADR-0122)."""

import dataclasses
from collections.abc import Mapping

from artifactr.core import Actor, ThreadId, UserActor


@dataclasses.dataclass(frozen=True, slots=True)
class Reader:
    """Whose private chats and files a handle on a workspace reads: nobody's, unless it says.

    It is only ever narrowed, never widened, on the way from one handle to another. It names what
    is asked, not what was found: whether a thread is private, and whose, is looked up as the
    handle is used, so one kept while a chat is shared reads nothing private from then on.
    """

    person: str | None = None
    """The id of the person whose private chats and files are read."""

    everyone: bool = False
    """Whether everybody's are, as the application's own jobs need."""

    within: frozenset[ThreadId] = frozenset()
    """The threads the handle works in, which no handle made from it leaves. With any, it reads a
    person's private chats and files only if each of these threads is private to that person."""

    def by(self, actor: Actor) -> "Reader":
        """The same where the actor is the person themself, and nobody's for anyone else.

        An agent acting for the person is someone else: what it reads, others may be told. It stays
        within its threads, whoever acts. A keeper's within some reads a person's own in them, as a
        handle of theirs would: the threads say whether they are that person's.
        """
        if isinstance(actor, UserActor) and (
            actor.id == self.person or (self.everyone and self.within)
        ):
            return Reader(person=actor.id, within=self.within)
        return Reader(within=self.within)

    def inside(self, thread_id: ThreadId) -> "Reader":
        """The same, narrowed to a thread as well."""
        return dataclasses.replace(self, within=self.within | {thread_id})


NOBODY = Reader()
"""Reads what everyone in the workspace may read, and nothing private."""

EVERYONE = Reader(everyone=True)
"""Reads everybody's private chats and files: a keeper's."""


def reader_of(actor: Actor) -> Reader:
    """What a handle opened as an actor reads: a person's own, and nobody's for anyone else."""
    return Reader(person=actor.id) if isinstance(actor, UserActor) else NOBODY


@dataclasses.dataclass(frozen=True, slots=True)
class Seen:
    """What a :class:`Reader` comes to once the privacy of the threads it is within is known.

    It is what a storage filters by, in each transaction: a person's own, everyone's, or nobody's.
    """

    person: str | None = None
    """The one person whose private rows are read, if any."""

    everyone: bool = False
    """Whether all private rows are read."""

    def reads(self, private_to: str | None) -> bool:
        """Whether a row private to ``private_to``, or to no one, is read."""
        return private_to is None or self.everyone or private_to == self.person


def lookup_needed(reader: Reader) -> bool:
    """Whether :func:`resolve` needs the privacy of the reader's threads.

    Only a reader of someone's private rows that is within some threads does. One of nobody's reads
    nothing private, whatever its threads are, and one with no threads reads as it says: neither
    costs a look at any row.
    """
    return bool(reader.within) and (reader.everyone or reader.person is not None)


def resolve(reader: Reader, private_to: Mapping[ThreadId, str | None]) -> Seen:
    """Work out what a reader reads, from whose each of its threads is (ADR-0122's table).

    Args:
        reader: The reader of a handle.
        private_to: For each thread the reader is within: the person it is private to, or ``None``
            where it is shared, or isn't there. Only read where :func:`lookup_needed`.
    """
    if not reader.everyone and reader.person is None:
        return Seen()
    if not reader.within:
        return Seen(person=None if reader.everyone else reader.person, everyone=reader.everyone)
    owners = {private_to.get(thread_id) for thread_id in reader.within}
    if reader.everyone:
        # Within threads that are all one person's, a keeper reads as that person does.
        return Seen(person=next(iter(owners))) if len(owners) == 1 else Seen()
    return Seen(person=reader.person) if owners == {reader.person} else Seen()
