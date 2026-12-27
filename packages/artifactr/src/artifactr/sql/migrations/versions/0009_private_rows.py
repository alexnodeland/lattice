"""Rows that are private to a person, and the policies that keep them (ADR-0124).

Each table that can hold one gets a ``private_to`` column: the person whose row it is, or null for
a row that everyone in the workspace reads, which every row is. The log's rows, the revisions, the
proposals and the artifacts get an ``origin_private_to`` too: the person whose private chat made
a change to something shared. Nothing writes either yet but the storage's own tests.

On PostgreSQL a second policy on each table, a restrictive one, shows a transaction a private row
only if it names that person as its reader, or is a keeper's; and the revisions can be deleted
by a keeper alone, so that a process of the release before, which is none, forgets nothing.

Two indexes on the log serve a read of what is shared, and of a person's own, each for as many
rows as it wants and then merged: a partial one over the rows no one has made private, and one over
each person's.

The downgrade refuses while any row is private or has an origin, which would show to everyone
without it. It looks with row-level security off for its own transaction, as 0008 does: a role
the policies hold is refused, and the downgrade fails rather than seeing no private row.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIVATE = (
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
"""The tables whose rows can be private."""

ORIGIN = (
    "artifactr_artifacts",
    "artifactr_revisions",
    "artifactr_proposals",
    "artifactr_events",
)
"""Those whose rows can also say that a private chat made them."""

KEEPS = ("artifactr_revisions",)
"""The tables only a keeper deletes from."""

READS = (
    "private_to IS NULL OR private_to = nullif(current_setting('lattice.reader', true), '')"
    " OR current_setting('lattice.keeper', true) = 'on'"
)


def upgrade() -> None:
    """Add the columns, and the policies."""
    for table in PRIVATE:
        op.add_column(table, sa.Column("private_to", sa.String(), nullable=True))
    for table in ORIGIN:
        op.add_column(table, sa.Column("origin_private_to", sa.String(), nullable=True))
    where = sa.text("private_to IS NULL")
    op.create_index(
        "ix_artifactr_events_shared",
        "artifactr_events",
        ["tenant_id", "workspace_id", "seq"],
        postgresql_where=where,
        sqlite_where=where,
    )
    op.create_index(
        "ix_artifactr_events_private",
        "artifactr_events",
        ["tenant_id", "workspace_id", "private_to", "seq"],
    )
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in PRIVATE:
        op.execute(
            f"CREATE POLICY {table}_private ON {table} AS RESTRICTIVE FOR ALL"
            f" USING ({READS}) WITH CHECK ({READS})"
        )
    for table in KEEPS:
        op.execute(
            f"CREATE POLICY {table}_keeper ON {table} AS RESTRICTIVE FOR DELETE"
            " USING (current_setting('lattice.keeper', true) = 'on')"
        )


def downgrade() -> None:
    """Refuse while a row is private or has an origin; else drop the policies and the columns."""
    connection = op.get_bind()
    postgresql = connection.dialect.name == "postgresql"
    if postgresql:
        connection.execute(sa.text("SET LOCAL row_security = off"))
    for table in PRIVATE:
        columns = ["private_to", *(["origin_private_to"] if table in ORIGIN else [])]
        where = " OR ".join(f"{column} IS NOT NULL" for column in columns)
        found = connection.scalar(sa.text(f"SELECT count(*) FROM {table} WHERE {where}"))
        if found:
            raise RuntimeError(
                f"{table} holds {found} private rows, which would be read by everyone once the"
                " columns are gone: erase them, or stay on this release"
            )
    if postgresql:
        for table in KEEPS:
            op.execute(f"DROP POLICY {table}_keeper ON {table}")
        for table in PRIVATE:
            op.execute(f"DROP POLICY {table}_private ON {table}")
    op.drop_index("ix_artifactr_events_private", "artifactr_events")
    op.drop_index("ix_artifactr_events_shared", "artifactr_events")
    for table in ORIGIN:
        op.drop_column(table, "origin_private_to")
    for table in PRIVATE:
        op.drop_column(table, "private_to")
