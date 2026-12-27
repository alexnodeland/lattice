"""Keep the text of what was said in each chat, to search it by its words (ADR-0121).

One row for each message, notice, tool result and answer to the agent's questions, in
``artifactr_said``. PostgreSQL has a generated ``tsvector`` of the ``simple`` configuration
beside each; SQLite has an FTS5 table of its own, kept by a trigger. No index is made over the
words: a search is in one thread, whose rows the key finds, and under row-level security
PostgreSQL could not use one.

The rows of the chats from before are filled here, from the log, in batches: each message whole,
and each result as far as the log kept it, which is its first 2,000 characters. Whole old results
were only in the model's history, which would have to be read message by message in Python in
the upgrade's own transaction, so they stay as the log has them. Nothing runs afterwards, and
what a process of the release before writes after the log is read here is never searchable: stop
those processes before upgrading (docs/artifactr/guides/storage.md).

The policy of 0006 is made for the new table, and would hide all the rows here, since no tenant is
named: it is switched off for the upgrade's own transaction, and a role it holds is refused
instead, and the migration fails rather than being recorded with nothing done.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-26
"""

import unicodedata
from collections.abc import Sequence
from typing import Any, cast

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BATCH = 500
"""How many events are read, and rows made, at a time."""

MOST = 100_000
"""The most characters kept of one thing said."""

SEARCHES = frozenset({"search_conversation", "read_conversation", "read_summaries"})
"""The agent's tools that look a chat up: their results aren't kept as said."""

TABLE = "artifactr_said"
FTS = "artifactr_said_fts"
CURRENT = "current_setting('lattice.tenant_id', true)"


def _accents() -> tuple[str, str]:
    """The lower case letters of Latin-1 that have an accent, and each one without it."""
    found: dict[str, str] = {}
    for code in range(0xC0, 0x100):
        letter = chr(code).lower()
        plain = "".join(
            c for c in unicodedata.normalize("NFD", letter) if not unicodedata.combining(c)
        )
        if plain != letter and len(plain) == 1:
            found.setdefault(letter, plain)
    return "".join(found), "".join(found.values())


def upgrade() -> None:
    """Make the table, and fill it from the log."""
    op.create_table(
        TABLE,
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("thread_id", sa.String(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint(
            "tenant_id", "workspace_id", "thread_id", "seq", name=op.f("pk_artifactr_said")
        ),
    )
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        letters, plain = _accents()
        words = (
            "to_tsvector('simple', translate(lower(regexp_replace(text, '[^[:alnum:]]+', ' ', "
            f"'g')), '{letters}', '{plain}'))"
        )
        connection.exec_driver_sql(
            f"ALTER TABLE {TABLE} ADD COLUMN words tsvector GENERATED ALWAYS AS ({words}) STORED"
        )
        connection.exec_driver_sql(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        connection.exec_driver_sql(
            f"CREATE POLICY {TABLE}_tenant ON {TABLE}"
            f" USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
        )
        connection.execute(sa.text("SET LOCAL row_security = off"))
    else:  # SQLite, the only other database artifactr supports
        connection.exec_driver_sql(
            f"CREATE VIRTUAL TABLE {FTS} USING fts5("
            "tenant_id UNINDEXED, workspace_id UNINDEXED, thread_id UNINDEXED, seq UNINDEXED, "
            "text, tokenize = 'unicode61 remove_diacritics 2')"
        )
        connection.exec_driver_sql(
            f"CREATE TRIGGER {FTS}_insert AFTER INSERT ON {TABLE} BEGIN "
            f"INSERT INTO {FTS} (tenant_id, workspace_id, thread_id, seq, text) "
            "VALUES (new.tenant_id, new.workspace_id, new.thread_id, new.seq, new.text); END"
        )
    _fill(connection)


def _fill(connection: sa.Connection) -> None:
    """Make a row of each message, notice, result and answer that the log has, a batch at a time."""
    events = sa.table(
        "artifactr_events",
        sa.column("tenant_id", sa.String()),
        sa.column("workspace_id", sa.String()),
        sa.column("seq", sa.BigInteger()),
        sa.column("thread_id", sa.String()),
        sa.column("event_type", sa.String()),
        sa.column("envelope", sa.JSON()),
    )
    said = sa.table(
        TABLE,
        sa.column("tenant_id", sa.String()),
        sa.column("workspace_id", sa.String()),
        sa.column("thread_id", sa.String()),
        sa.column("seq", sa.BigInteger()),
        sa.column("kind", sa.String()),
        sa.column("text", sa.String()),
    )
    # In the order of the log's own key, so that all the batches together read it once.
    place = (events.c.tenant_id, events.c.workspace_id, events.c.seq)
    speaking = (
        sa.select(*place, events.c.thread_id, events.c.event_type, events.c.envelope)
        .where(
            events.c.event_type.in_(("message_posted", "tool_returned", "deferred_answered")),
            events.c.thread_id.is_not(None),
        )
        .order_by(*place)
        .limit(BATCH)
    )
    batch = connection.execute(speaking).all()
    while batch:
        rows = [row for event in batch if (row := _row(*event)) is not None]
        if rows:
            connection.execute(sa.insert(said), rows)
        reached = sa.tuple_(*(sa.literal(part) for part in batch[-1][:3]))
        batch = connection.execute(speaking.where(sa.tuple_(*place) > reached)).all()


def _row(
    tenant_id: str,
    workspace_id: str,
    seq: int,
    thread_id: str,
    event_type: str,
    envelope: dict[str, Any],
) -> dict[str, Any] | None:
    """What an event of the log said, as a row, or None where it said nothing."""
    event: dict[str, Any] = envelope.get("event", {})
    if event_type == "message_posted":
        kind, text = event.get("kind") or "message", event.get("content")
    elif event_type == "deferred_answered":
        # A person's answer to what the agent asked, in their words (ask_user's questions).
        if event.get("tool_name") != "ask_user":
            return None
        kind, text = "answer", _words(event.get("answer"))
    elif event.get("tool_name") not in SEARCHES:
        kind, text = "result", event.get("summary")
    else:
        return None
    if not isinstance(text, str):
        return None
    text = text.replace("\x00", "")[:MOST]
    if not text.strip():
        return None
    return {
        "tenant_id": tenant_id,
        "workspace_id": workspace_id,
        "thread_id": thread_id,
        "seq": seq,
        "kind": kind,
        "text": text,
    }


def _words(answer: object) -> str:
    """The text an answer holds, in order: the labels chosen, their own words, their reply."""
    if isinstance(answer, str):
        return answer
    if isinstance(answer, list):
        return "\n".join(part for each in cast("list[object]", answer) if (part := _words(each)))
    if isinstance(answer, dict):
        values = cast("dict[str, object]", answer).values()
        return "\n".join(part for each in values if (part := _words(each)))
    return ""


def downgrade() -> None:
    """Drop the table, and with it the policy and the words."""
    if op.get_bind().dialect.name == "sqlite":
        op.execute(f"DROP TABLE IF EXISTS {FTS}")
    op.drop_table(TABLE)
