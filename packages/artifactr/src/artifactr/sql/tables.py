"""artifactr's tables, as SQLAlchemy declarative models.

Every table's primary key starts with the tenant and the workspace, so every row belongs to one
tenant's workspace and every query is scoped by it (ADR-0011). Entities are stored as the JSON
of their Pydantic models, next to the columns that reads filter and order by. The type is
``JSON`` everywhere, not PostgreSQL's ``JSONB``, which would reorder the keys of dicts in
artifact data. Table names start with ``artifactr_`` so they can share a database with the
application's own tables.
"""

from datetime import datetime
from typing import Any, override

from sqlalchemy import (
    DDL,
    JSON,
    BigInteger,
    DateTime,
    Index,
    LargeBinary,
    MetaData,
    Table,
    event,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from artifactr.sql.words import FTS_CREATE, FTS_DROP, FTS_TRIGGER, postgres_words

VERSION_TABLE = "artifactr_alembic_version"
"""Where Alembic records artifactr's schema version, apart from the application's own."""


class Base(DeclarativeBase):
    """The declarative base of artifactr's tables."""

    metadata = MetaData(naming_convention={"pk": "pk_%(table_name)s"})


metadata = Base.metadata
"""The schema the migrations build, and that :func:`artifactr.sql.create_schema` creates."""


PRIVATE_TABLES: tuple[str, ...] = (
    "artifactr_artifacts",
    "artifactr_revisions",
    "artifactr_proposals",
    "artifactr_threads",
    "artifactr_runs",
    "artifactr_events",
    "artifactr_history",
    "artifactr_said",
    "artifactr_messages",
)
"""The tables whose rows can be private to a person, in a ``private_to`` column (ADR-0124)."""


class ScopedRow(Base):
    """A row that belongs to one tenant's workspace."""

    __abstract__ = True

    # Negative sort orders put these columns first, so they lead every primary key and a
    # workspace's rows are one range of its index.
    tenant_id: Mapped[str] = mapped_column(primary_key=True, sort_order=-3)
    workspace_id: Mapped[str] = mapped_column(primary_key=True, sort_order=-2)


class PrivateRow(ScopedRow):
    """A row that can be private to a person (ADR-0124)."""

    __abstract__ = True

    private_to: Mapped[str | None] = mapped_column(default=None)
    """The person whose private row this is, or null where everyone in the workspace may read it.
    What a row says of a thread or an artifact is as private as that is: a run's is its thread's,
    a revision's its artifact's, an event's its subject's."""


class WorkspaceRow(ScopedRow):
    """A workspace: the row every transaction locks, and its counters."""

    __tablename__ = "artifactr_workspaces"

    head_seq: Mapped[int] = mapped_column(BigInteger)
    """The ``seq`` of the log's latest envelope, or 0."""

    last_position: Mapped[int] = mapped_column(BigInteger)
    """The position given to the most recently created row, or 0."""


class EntityRow(PrivateRow):
    """An entity that is replaced as it changes, and listed in the order it was created."""

    __abstract__ = True

    id: Mapped[str] = mapped_column(primary_key=True, sort_order=-1)
    position: Mapped[int] = mapped_column(BigInteger, sort_order=-1)
    """Creation order within the workspace, from :attr:`WorkspaceRow.last_position`."""

    @declared_attr.directive
    @classmethod
    @override
    def __table_args__(cls) -> tuple[Index]:
        return (Index(f"ix_{cls.__tablename__}_position", "tenant_id", "workspace_id", "position"),)


class ArtifactRow(EntityRow):
    """An artifact's current version."""

    __tablename__ = "artifactr_artifacts"

    kind: Mapped[str]
    version: Mapped[int]
    archived: Mapped[bool]
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_by: Mapped[Any] = mapped_column(JSON)
    """The actor as JSON, validated into an ``Actor`` by ``load_versioned``."""

    origin_private_to: Mapped[str | None] = mapped_column(default=None)
    """The person whose private chat last changed it, where it is not private itself: ``updated_by``
    and what came with the change are left out for everyone else."""


class RevisionRow(PrivateRow):
    """One immutable version of an artifact."""

    __tablename__ = "artifactr_revisions"

    artifact_id: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    body: Mapped[dict[str, Any]] = mapped_column(JSON)
    origin_private_to: Mapped[str | None] = mapped_column(default=None)
    """The person whose private chat made the change, where the revision isn't private itself."""


class ProposalRow(EntityRow):
    """A proposal."""

    __tablename__ = "artifactr_proposals"

    status: Mapped[str]
    body: Mapped[dict[str, Any]] = mapped_column(JSON)
    origin_private_to: Mapped[str | None] = mapped_column(default=None)
    """The person whose private chat made the proposal, where it is not private itself."""


class ThreadRow(EntityRow):
    """A thread."""

    __tablename__ = "artifactr_threads"

    body: Mapped[dict[str, Any]] = mapped_column(JSON)


class RunRow(EntityRow):
    """An agent run."""

    __tablename__ = "artifactr_runs"

    thread_id: Mapped[str]
    status: Mapped[str]
    body: Mapped[dict[str, Any]] = mapped_column(JSON)


class MessageRow(PrivateRow):
    """A message id used in a workspace. What the message says is only in the log."""

    __tablename__ = "artifactr_messages"

    id: Mapped[str] = mapped_column(primary_key=True)


class EventRow(PrivateRow):
    """One envelope in a workspace's log, with the columns reads of some threads filter on."""

    __tablename__ = "artifactr_events"
    __table_args__ = (
        # What a reader of nobody's reads, and what a person's own are, are two ranges of two
        # indexes: the log's end is found without walking what others keep private (ADR-0124).
        Index(
            "ix_artifactr_events_shared",
            "tenant_id",
            "workspace_id",
            "seq",
            postgresql_where=text("private_to IS NULL"),
            sqlite_where=text("private_to IS NULL"),
        ),
        Index("ix_artifactr_events_private", "tenant_id", "workspace_id", "private_to", "seq"),
    )

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_type: Mapped[str]
    """The event's type, which says whether it is workspace-scoped."""

    thread_id: Mapped[str | None]
    """The thread the event belongs to or originated in, as on its envelope."""

    envelope: Mapped[dict[str, Any]] = mapped_column(JSON)

    origin_private_to: Mapped[str | None] = mapped_column(default=None)
    """The person whose private chat did it, where the event is not private itself."""


class HistoryRow(PrivateRow):
    """A chunk of a thread's serialized model messages."""

    __tablename__ = "artifactr_history"
    __table_args__ = (
        Index("ix_artifactr_history_thread", "tenant_id", "workspace_id", "thread_id", "position"),
    )

    position: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    thread_id: Mapped[str]
    seq: Mapped[int] = mapped_column(BigInteger)
    """The log's head when the chunk was saved."""
    messages: Mapped[bytes] = mapped_column(LargeBinary)


class LeaseRow(ScopedRow):
    """An exclusive, expiring claim on a key, such as a thread."""

    __tablename__ = "artifactr_leases"

    key: Mapped[str] = mapped_column(primary_key=True)
    holder: Mapped[str]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CursorRow(ScopedRow):
    """How far a named consumer of the log, such as a feedback mirror, has got."""

    __tablename__ = "artifactr_cursors"

    name: Mapped[str] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger)
    """The ``seq`` of the last envelope the consumer is done with."""


class SaidRow(PrivateRow):
    """What one envelope of a thread said, as text to search (ADR-0121).

    One row for each message, notice, tool result and answer to the agent's questions, written by
    the transaction that writes the envelope. A tool's result is kept whole, up to 100,000
    characters, where the log keeps 2,000.

    PostgreSQL keeps a generated ``words`` column beside it, and SQLite an FTS5 table of its own,
    both made as the table is (:mod:`artifactr.sql.words`); neither is a column of the model.
    No index is made over the words: a search is in one thread, whose rows the key finds.
    """

    __tablename__ = "artifactr_said"

    thread_id: Mapped[str] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    """The ``seq`` of the envelope that said it."""
    kind: Mapped[str]
    """``message``, ``notice`` or ``result``."""
    text: Mapped[str]


def _words_column(name: str) -> str:
    return (
        f"ALTER TABLE {name} ADD COLUMN words tsvector "
        f"GENERATED ALWAYS AS ({postgres_words()}) STORED"
    )


_said = SaidRow.__table__
assert isinstance(_said, Table)
event.listen(
    _said,
    "after_create",
    DDL(_words_column(SaidRow.__tablename__)).execute_if(dialect="postgresql"),
)
event.listen(_said, "after_create", DDL(FTS_CREATE).execute_if(dialect="sqlite"))
event.listen(_said, "after_create", DDL(FTS_TRIGGER).execute_if(dialect="sqlite"))
event.listen(_said, "before_drop", DDL(FTS_DROP).execute_if(dialect="sqlite"))
