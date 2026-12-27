"""Whose private chats and files a handle reads, which is apart from whom it acts as (ADR-0122)."""

import dataclasses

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
