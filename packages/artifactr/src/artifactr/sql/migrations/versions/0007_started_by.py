"""Record who started each thread, for the ones from before a thread kept it (ADR-0113).

A thread's body has ``started_by``, the person who started it, whose settings the thread follows.
Of an older thread that is known from the actor of its ``thread_created`` event. Only a person
who started it themselves counts, as when a thread is created now. One that an agent, a client
acting for a person or the application started keeps none, and so does one whose event isn't in
the log: it follows its workspace.

Nothing of the schema changes, only rows. The policies of 0006 hold every role but the tables'
owner, and would hide all the rows here, since no tenant is named: a role they hold is refused
instead, and the migration fails rather than being recorded with nothing done.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-25
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BATCH = 500
"""How many threads are read, and held, at a time."""


def upgrade() -> None:
    """Fill ``started_by`` where it is missing."""
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        connection.execute(sa.text("SET LOCAL row_security = off"))
    threads = sa.table(
        "artifactr_threads",
        sa.column("tenant_id", sa.String()),
        sa.column("workspace_id", sa.String()),
        sa.column("id", sa.String()),
        sa.column("body", sa.JSON()),
    )
    events = sa.table(
        "artifactr_events",
        sa.column("tenant_id", sa.String()),
        sa.column("workspace_id", sa.String()),
        sa.column("seq", sa.BigInteger()),
        sa.column("thread_id", sa.String()),
        sa.column("event_type", sa.String()),
        sa.column("envelope", sa.JSON()),
    )
    # A thread's id is its own only in its workspace: two tenants may use the same.
    of_its_event = sa.and_(
        threads.c.tenant_id == events.c.tenant_id,
        threads.c.workspace_id == events.c.workspace_id,
        threads.c.id == events.c.thread_id,
    )
    # In the order of the log's own key, so that all the batches together read it once.
    place = (events.c.tenant_id, events.c.workspace_id, events.c.seq)
    started_by_a_person = (
        sa.select(*place, threads.c.id, threads.c.body, events.c.envelope)
        .join_from(events, threads, of_its_event)
        .where(
            events.c.event_type == "thread_created",
            events.c.envelope[("actor", "kind")].as_string() == "user",
        )
        .order_by(*place)
        .limit(BATCH)
        # A process that still serves waits to change one of these, and doesn't undo this.
        .with_for_update(of=threads)
    )
    fill = (
        sa.update(threads)
        .where(
            threads.c.tenant_id == sa.bindparam("of_tenant"),
            threads.c.workspace_id == sa.bindparam("of_workspace"),
            threads.c.id == sa.bindparam("of_thread"),
        )
        .values(body=sa.bindparam("filled", type_=sa.JSON()))
    )
    batch = connection.execute(started_by_a_person).all()
    while batch:
        missing: list[dict[str, Any]] = [
            {
                "of_tenant": tenant_id,
                "of_workspace": workspace_id,
                "of_thread": thread_id,
                "filled": {**body, "started_by": envelope["actor"]},
            }
            for tenant_id, workspace_id, _, thread_id, body, envelope in batch
            if body.get("started_by") is None
        ]
        if missing:
            connection.execute(fill, missing)
        reached = sa.tuple_(*(sa.literal(part) for part in batch[-1][:3]))
        batch = connection.execute(started_by_a_person.where(sa.tuple_(*place) > reached)).all()


def downgrade() -> None:
    """Leave it: a version that doesn't know the field ignores it."""
