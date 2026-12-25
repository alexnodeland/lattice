# ADR-0044: A person's own settings, stored per tenant, read and set only by the person

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Implements:** the owner's decision in lattice [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s amendment of 2026-12-24 ([#1423](https://github.com/alexnodeland/lattice/issues/1423)), as [lattice ADR-0051](../../adr/0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md) declares it; beside [ADR-0035](0035-settings-narrowed-per-tenant-and-workspace-in-grantrs-table-versioned-audited.md), which stores the tenant's and a workspace's

## Context

lattice-core adds a person's own layer under the workspace's, and a port, `PersonSettings`, that answers several settings for a person in one call (lattice ADR-0051). grantr stores the other layers, so it stores this one and answers the port.

A person's settings are theirs. An admin changes a tenant's or a workspace's settings with `grantr:manage_settings`, and that must not reach a person's choice of how their own chat compacts. [ADR-0017](0017-the-admin-api.md)'s rule is that an admin reads each list with the action of the command that changes it; no admin command changes a person's, so none reads them.

## Decision

- **A table of its own,** `grantr_person_settings`, from migration 0011: by tenant, person and key, with the value as JSON, its version and who wrote it and when. It carries the tenant policy every table has, so row-level security keeps a tenant's commands to its rows. The tenant's and a workspace's table, `grantr_settings`, and every admin read, are unchanged in shape.
- **Layers resolve default, operator, tenant, workspace, person,** each narrowing the one above ([lattice ADR-0051](../../adr/0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md)).
  - **A write is checked against the tenant's ceiling,** as every layer's is, and refused as a raise is, in the layer's words.
  - **A person's row is a request for the workspace they open:** a workspace that narrowed further **clamps it at read**, as an operator's lowering clamps a tenant's. A row is never rewritten by a lower ceiling; it applies again when the ceiling rises.
- **Own-only, by construction.** `grantr.list_my_settings` and `grantr.set_my_setting` take no person: the person is the caller, `by`. Their arguments forbid anything else, and so do their routes, `GET /tenants/{tenant}/me/settings` and `PUT /tenants/{tenant}/me/settings/{key}` (versioned by `If-Match`, as [ADR-0035](0035-settings-narrowed-per-tenant-and-workspace-in-grantrs-table-versioned-audited.md)'s are). There is nothing to name another person with, so there is no check to forget.
  - **Only a person has settings of their own.** A service principal or an agent is refused (`only a person has settings of their own`); an agent acts for a person through the person's own command.
  - **The tenant's `member` role holds `read_person_settings` and `set_person_setting`,** and so do the roles that include it. They are checked on the tenant, before the body is read, so a stranger or a service key learns nothing from a refusal.
  - **An admin sees nothing of them.** `settings`, which an admin reads with `manage_settings`, lists the tenant's and a workspace's layers only. No command, route or MCP tool reads or sets another person's, an admin's included. The same holds in the catalog and over MCP, as every command does.
- **The audit log records that a person changed a setting, never to what.** `person_setting_set` carries the key and the version. An admin who reads the log (`read_audit`) sees that someone changed `compact:at` and which person; the value stays the person's. A change that changes nothing records nothing.
- **A non-member has no layer.** The port, asked for someone who isn't a member of the tenant, answers the workspace's value. **A member's rows go when they are removed,** in the same transaction, as their grants and key do, and a deleted tenant's go with it. A service principal's twin removal doesn't touch a person's.
- **`Grants` answers `PersonSettings.values`** for any number of keys in the fewest reads: one session, two queries, whatever the number of keys, one for the person's rows and one for the tenant's and workspace's. **On a store failure each key answers what its setting declares** (lattice ADR-0051): a floor setting its floor, a base setting the operator's value. A key it doesn't know raises, as `Settings.value` does.
- **The commands are in `admin`'s toolset** with the other settings' commands, since the catalog's toolsets name where a client finds a command, not who may call it.

## Options considered

### Option A: A table of its own, own-only commands (chosen)

**Pros:** the admin's reads and tables are untouched, so no admin read can leak a person's row by a missing filter; the person is never an argument, so nothing is left to check.
**Cons:** a second table, and a second pair of commands for what is the same registry.

### Option B: A person column in `grantr_settings`

**Pros:** one table.
**Cons:** every admin read of `grantr_settings` must then filter the person's rows out, and a missing filter is a leak.

### Option C: Admins may read a person's, never set them

**Pros:** support could say why a chat compacted when it did.
**Cons:** the owner decided against it: a person's choice is theirs. The audit entry says that it changed.

## Consequences

- **An admin can't see what a person set,** nor help with it. The effective value a person got is theirs to say.
- **The audit log shows who changed which of their own settings, and when.** It is a record that a person changed a setting, which an admin who reads the log can see. This is the one place a person's activity appears, and it is a decision of the owner's whether it should.
- Migration 0011 adds the table, with its policy on PostgreSQL, and its downgrade drops it.
- `grantr.list_my_settings` and `set_my_setting` are in the catalog, so an agent that acts for a person can call them as that person. The generated schemas and client types carry them, and the matrix lists the two actions.

## Action items

1. [x] The table, migration 0011, and the storage on memory and SQL.
2. [x] The commands, the routes and the audit event.
3. [x] `Grants` answers `PersonSettings`.
4. [x] Tests on SQLite and PostgreSQL, with row-level security.
