"""Row-level security: each transaction tells PostgreSQL its tenant and whose private rows it reads.

The tenant is lattice RFC-0001's, and the private rows are ADR-0123's.
With the option on, :class:`~artifactr.sql.SqlStorage` opens its sessions as
:class:`TenantSession`, which sets :data:`SETTING` to its tenant, for the transaction only, as
the transaction begins. The policies the migrations create on PostgreSQL then show each
transaction only its tenant's rows. A pooled connection never carries a
tenant into its next transaction, and a session that names no tenant can't begin one.

The tables whose rows can be private to a person (:data:`~artifactr.sql.tables.PRIVATE_TABLES`)
have a second policy, a restrictive one, which every row must pass as well as the tenant's: it is
private to nobody, or to the person :data:`READER` names, or the transaction is a keeper's
(:data:`KEEPER`). The storage sets both, for the transaction only, once it knows what the handle
reads; a transaction that sets neither reads no private row, so a read that forgets fails closed.

lattice-core holds the tenant session, the policy and the grants, which every library's SQL
storage shares (lattice ADR-0018); this module re-exports them.
"""

from typing import Final

from lattice_core.sql.tenancy import CURRENT_TENANT as CURRENT
from lattice_core.sql.tenancy import TENANT_KEY as TENANT
from lattice_core.sql.tenancy import TENANT_SETTING as SETTING
from lattice_core.sql.tenancy import TenantSession, grant, tenant_policy

__all__ = [
    "CURRENT",
    "KEEPER",
    "READER",
    "SETTING",
    "TENANT",
    "TenantSession",
    "grant",
    "keeper_delete_policy",
    "private_policy",
    "tenant_policy",
]

READER: Final = "lattice.reader"
"""The PostgreSQL setting that holds the person whose private rows a transaction reads."""

KEEPER: Final = "lattice.keeper"
"""The PostgreSQL setting that is ``on`` in a transaction that reads everybody's private rows.

It is a setting of its own and never a value of the reader's, which a user's id could equal.
"""

_READS: Final = (
    f"private_to IS NULL OR private_to = nullif(current_setting('{READER}', true), '')"
    f" OR current_setting('{KEEPER}', true) = 'on'"
)


def private_policy(table: str) -> tuple[str]:
    """The DDL that keeps a table's private rows to their person, and to keepers, on PostgreSQL.

    A restrictive policy, so it is ANDed with the tenant's. It holds for reads and for writes: a
    transaction can't add a row that is private to anyone but its reader.
    """
    return (
        f"CREATE POLICY {table}_private ON {table} AS RESTRICTIVE FOR ALL"
        f" USING ({_READS}) WITH CHECK ({_READS})",
    )


def keeper_delete_policy(table: str) -> tuple[str]:
    """The DDL that lets only a keeper delete from a table, on PostgreSQL.

    A process of an earlier release deletes as no keeper, so after a rollback it deletes nothing,
    where it would have taken what only a private chat names for unused.
    """
    return (
        f"CREATE POLICY {table}_keeper ON {table} AS RESTRICTIVE FOR DELETE"
        f" USING (current_setting('{KEEPER}', true) = 'on')",
    )
