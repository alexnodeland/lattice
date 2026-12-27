# Architecture

Decisions are recorded in [`adr/`](adr/README.md), and the plan that builds grantr in [RFC-0001](rfcs/0001-v0.1-implementation-plan.md). The design is [lattice RFC-0001](../rfcs/0001-grantr-identity-and-access.md). This page describes what exists: grantr's core, its storage port with in-memory and SQL adapters, the hooks, the integrations' switches, the admin API, telemetry, and how stackr's template wires it in. [Getting started](getting-started.md) and the guides show how to use it.

## What grantr is

grantr decides who may do what in a tenant. artifactr and reflexr ask it, through hooks typed in the libraries, before every command and read; stackr's template wires the two together. grantr imports neither library, and neither imports it: actions cross as strings, and the libraries' `Access` and actors reach grantr structurally.

## Layers

| Package | Holds | May import |
|---|---|---|
| `grantr.core` | The model and its types, grantr's catalog, the built-in roles, the rule every check follows, the rule that says whether an integration is on, the audit events, and service principal keys. No I/O and no async | pydantic |
| `grantr.telemetry` | The check counter, slow checks' spans and the audit log's copy, through the OpenTelemetry API | `grantr.core`, the OpenTelemetry API |
| `grantr.grants` | `Grants`, with its checks, the hooks, the commands that change access, the integrations' switches and the lists an admin reads; `GrantrApprovals`, the store of approvals; the storage port, `Storage`; and `InMemoryStorage` | `grantr.core`, `grantr.telemetry`, the OpenTelemetry API, and lattice-core's registry of integrations, `lattice_core.integrations`, its settings, the approvals contract the store implements, `lattice_core.approvals` and `lattice_core.capabilities`, the enforcer's entry it records, `lattice_core.enforcement`, and how a failed read is logged, `lattice_core.outage` |
| `grantr.sql` | `SqlStorage`, its tables and Alembic migrations, and `create_sqlite_engine`. The `sql`, `sqlite` and `postgres` extras | `grantr.core`, pydantic, SQLAlchemy, Alembic, lattice-core's `approvals`, whose approvals it stores, and its `sql`, which holds the SQLite engine, the tenant session and the session helpers the libraries share ([lattice ADR-0018](../adr/0018-lattice-core-what-the-libraries-share.md)) |
| `grantr.testing` | `matrix`, every role against every action, as a table to commit | `grantr.core` |
| `grantr.fastapi` | `grantr_router`, the admin API, and its OpenAPI document. The `fastapi` extra | `grantr.core`, `grantr.grants`, FastAPI |
| `grantr.commands` | `CATALOG`, every action on access as a lattice-core command, its document, and `provider(grants)`, which runs each as the person a call is for ([ADR-0042](adr/0042-grantrs-commands-every-action-on-access-a-command-called-as-the-person-it-is-for.md)) | `grantr.core`, `grantr.grants`, pydantic, and lattice-core's `commands`, `capabilities` and `approvals` |

`tests/test_layering.py` holds each package to its column, and keeps I/O out of the core.

## The model

| Concept | What it is |
|---|---|
| **Subject** | Who a check is about: a `User`, a `ServicePrincipal`, a `RulePrincipal` (a reflexr rule, by its workspace and name) or the `Agent`, which holds nothing. Frozen models, discriminated by `kind` |
| **Service principal's id** | Not empty, and with no `:`, `~` or whitespace, so it can't pass for the libraries' own actors, such as relayr's code rules, `reflexr:<rule>` ([ADR-0028](adr/0028-a-principals-id-cant-pass-for-the-libraries-actors.md)) |
| **Grantee** | Who a grant names: any subject but the agent, or a `Group` |
| **Resource** | The deployment, a tenant, a workspace, or a thread, artifact or rule in a workspace. It names no tenant: the tenant is the check's |
| **Role** | A named set of actions: built in, or a tenant's own (`Role`) |
| **Grant** | A role, on a resource, to a grantee, in a tenant; a grant on the deployment is in none |
| **Membership** | A user's tenant roles, from the grants made to them on the tenant |

### The check

A subject holds an action on a resource when a grant to it, or to a group it is in, names a role with that action on the resource or on one it is in. An item is in its workspace and a workspace in the tenant; a tenant is not in the deployment, so an operator holds nothing inside a tenant until they grant themselves a role there. Everything else is refused: an action in no catalog, the agent acting for no one, and a principal with no grant that applies. A store that can't be read refuses a check too (`False`); the hooks and the reads an application makes to know who is asking say so instead, as below.

A restricted thread or artifact is the exception to the chain ([ADR-0024](adr/0024-who-sees-a-restricted-item.md)): on it, a grant on its workspace or tenant holds only if its role holds `grantr:restrict`, as the workspace's `admin` and the tenant's `owner` and `admin` do. A grant on the item itself holds as ever.

### Built-in roles

The application hands `Grants` each library's catalog, its `ACTIONS`, and grantr adds its own. The built-in roles are defined over them ([ADR-0011](adr/0011-built-in-roles-over-the-catalogs.md), [ADR-0019](adr/0019-runtime-actions-and-the-application-role.md), [ADR-0020](adr/0020-the-rule-role.md)). No person's role holds the bookkeeping: `artifactr:claim_thread`, and `save_cursor` and `read_cursors` in both libraries.

| Role | On | Holds |
|---|---|---|
| `operator` | the deployment | `grantr:create_tenant`, `grantr:grant_operator`, and portalr's `portalr:read_deployment` |
| `application` | the deployment, holding in every tenant | the bookkeeping, `artifactr:record`, `reflexr:publish`, `reflexr:checkpoint_run`, its evaluators' feedback, what its code rules write in artifactr through relayr (`propose_change`, `post_message`, `create_artifact`, `edit_artifact`, `create_thread`), the stored rules relayr installs for people who may (`install_rule`, `update_rule`, `archive_rule`, [ADR-0027](adr/0027-the-application-installs-the-rules-people-accept.md)), and every `open` and read but portalr's admin reads ([ADR-0025](adr/0025-the-application-lists-tenants-and-workspaces-and-writes-for-code-rules.md)) |
| `owner` | a tenant | every action in every catalog but the operator's, the deployment's reads and the bookkeeping; portalr's `read_telemetry` and `read_spend` included |
| `admin` | a tenant | the owner's, but `grantr:delete_tenant` |
| `member` | a tenant | `artifactr:read_workspaces`: listing the tenant's workspaces, which artifactr filters by what the caller may open; it makes a user or service principal a member |
| `admin` | a workspace | every library action but the bookkeeping, and `grantr:grant`, `revoke`, `restrict`, `manage_integrations` ([ADR-0034](adr/0034-integrations-switched-per-tenant-and-workspace-in-grantrs-table-audited.md)), `manage_settings` ([ADR-0035](adr/0035-settings-narrowed-per-tenant-and-workspace-in-grantrs-table-versioned-audited.md)) and `answer_approval` ([ADR-0038](adr/0038-approvals-stored-per-tenant-answered-by-grantrs-subjects-groups-and-grants.md)) |
| `editor` | a workspace, thread, artifact or rule | a viewer's, and the commands that post, create, edit, propose, archive, resolve proposals, record a turn, choose the model it answers with (`artifactr:use_model`, [artifactr ADR-0097](../artifactr/adr/0097-a-message-chooses-the-model-of-the-turn-it-starts.md)), and stop and operate runs |
| `viewer` | a workspace, thread, artifact or rule | every `read_` action but the cursors, every `open`, and giving feedback |
| `rule` | a workspace | `reflexr:open`, `reflexr:publish`, `reflexr:checkpoint_run`, `reflexr:read_events` and `reflexr:read_runs`: a stored rule's runs; and `artifactr:open` and `artifactr:post_message`, for their notices through relayr. A stored rule's principal holds it in its own workspace with no grant ([ADR-0029](adr/0029-a-stored-rule-acts-as-itself-in-its-own-workspace.md)) |

`application` is the one deployment role that holds in every tenant, and only the application's own service principal holds it: `Grants(application=...)` names it, and `Grants.bootstrap()` grants it at start, and revokes it from any other holder. That principal is no tenant's member, and no key of it is answered, so no tenant can borrow it. A catalog that names a library's actions must name all its bookkeeping, or `Catalog.of` refuses it. `grantr.testing.matrix(catalogs, roles)` prints every role against every action, for an application to commit and review.

A custom role is a tenant's own set of actions, granted wherever `editor` can be. It holds only actions a workspace's admin holds, and can't take a built-in role's name.

## Commands

`Grants` holds the commands that change access, each made `by` a subject ([ADR-0010](adr/0010-commands-bounded-by-what-their-maker-holds.md)):

| Command | Requires |
|---|---|
| `first_operator` | No operator yet |
| `bootstrap` | The application's configured principal: grants it `application`, and revokes it from any other |
| `served_tenants` | No one: every tenant, for the deployment's own in-process tools; no surface reaches it |
| `served_audit` | No one: a tenant's audit entries after a `seq`, for the deployment's own in-process tools, such as a pass that acts on removals; no surface reaches it ([ADR-0037](adr/0037-the-deployments-own-tools-read-a-tenants-audit-log.md)) |
| `provision_tenant` | The deployment's own tools, in process: a new tenant with its owner, and the admins it lacks ([ADR-0021](adr/0021-the-deployments-own-tools.md)) |
| `tool_grant_operator`, `tool_revoke_operator`, `tool_add_member`, `tool_remove_member`, `tool_grant`, `tool_revoke`, `tool_record_password_changed` | The same tools' other changes, made by no one and checked for what they would be on a surface, and not for who asks ([ADR-0021](adr/0021-the-deployments-own-tools.md), amendment) |
| `grant_operator`, `revoke_operator` | `grantr:grant_operator` on the deployment |
| `create_tenant` | `grantr:create_tenant` on the deployment; its owner is made a member and an owner |
| `delete_tenant` | `grantr:delete_tenant` |
| `add_member`, `remove_member` | `grantr:add_member`, `grantr:remove_member` |
| `define_group`, `delete_group` | `grantr:manage_groups` |
| `define_role`, `delete_role` | `grantr:define_role` |
| `grant`, `revoke` | `grantr:grant`, `grantr:revoke` on the resource; an operator granting themselves, or anyone revoking their own grant, needs neither |
| `issue_key`, `revoke_key` | `grantr:issue_key`, `grantr:revoke_key` |
| `restrict` | `grantr:restrict` on the thread or artifact; it sets or clears its restricted flag |
| `set_integration` | `grantr:manage_integrations` on the tenant, or on the workspace; it turns an integration on or off there, or unsets it, and records only a real change |
| `set_setting` | `grantr:manage_settings` on the tenant, or on the workspace, at a level the setting's `lowest` reaches; it narrows a setting there, never past the layer above (a superset's names a layer asks for, so it may only add to them: [lattice ADR-0038](../adr/0038-approval-asked-by-tiers-a-union-resolved-setting-names-and-admin-high-confirmed-by-its-caller.md); a preference may be any of its values: [lattice ADR-0052](../adr/0052-a-preference-a-setting-the-nearest-layer-decides-since-none-of-its-values-permits-more.md)), or unsets it, at the version the caller read, and records only a real change |
| `set_person_setting`, `person_settings` | `grantr:set_person_setting` and `grantr:read_person_settings` on the tenant, which every member holds, for **one's own** settings alone: they take no person, so no one, an admin included, sets or reads another's. A value narrows the tenant's layers, never past them, or is unset, at the version the caller read, and records only a real change ([ADR-0044](adr/0044-a-persons-own-settings-stored-per-tenant-read-and-set-only-by-the-person.md)) |
| `bindings().bind`, `bindings().unbind` | `grantr:manage_bindings` on the tenant, which its owners and admins hold; binds a source's connection to a workspace, or removes a tenant's binding, never the operator's ([ADR-0041](adr/0041-bindings-stored-per-tenant-beside-the-operators-read-across-tenants-for-the-intake.md)) |
| `connections().connect`, `.revoke` | `grantr:read_connections` on the tenant, which every member holds, to connect a client for oneself; `grantr:revoke_connection` to revoke one's own, and `grantr:add_member` too for another's ([ADR-0043](adr/0043-connections-grantr-objects-one-tenant-each-read-on-every-call-revoked-at-once.md)) |
| `audit` | `grantr:read_audit`, or `grantr:grant_operator` for the deployment's log |

- **No one gives more than they hold.** A command that gives or takes access is refused unless its maker holds every action it gives or takes, where it applies: a grant's role on its resource; each grant a removed member loses; the grants a group's members gain or lose; and the grants a key acts with, when it is issued or revoked. A custom role needs no bound: whoever may define one holds every action it can hold.
- **Membership is the `member` grant.** `add_member` and `remove_member` are its only paths; roles are granted only to members, and groups hold only members. Removing a member takes its grants, its places in groups and its keys.
- **An operator enters a tenant by granting themselves a role,** which makes them a member first; both are in the tenant's audit log ([ADR-0014](adr/0014-an-operator-enters-a-tenant-by-granting-themselves.md)).
- **A tenant keeps an owner:** revoking, removing or deleting its last `owner` grant is refused.
- **Each command is one transaction:** its checks, its change, and one audit entry. A command that raises changes nothing.
- **A refusal comes first,** before anything is looked up, so it says nothing about what exists.

## Lists

An admin reads each list with the action of the command that changes it ([ADR-0017](adr/0017-the-admin-api.md)): `members` with `grantr:add_member`, `groups` with `grantr:manage_groups`, `roles` with `grantr:define_role`, `grants_in` with `grantr:grant` on the tenant or a workspace, `keys` with `grantr:issue_key`, `restrictions` with `grantr:restrict` on the workspace, `integrations` with `grantr:manage_integrations` on the tenant or a workspace, `settings` with `grantr:manage_settings` on the tenant or a workspace, and `tenants` with `grantr:create_tenant`.

## Integrations

`Grants` answers lattice-core's `Integrations` port, which artifactr's gate and relayr's trackers ask, with `is_enabled(tenant_id, workspace_id, key)`: whether an integration is on in a workspace, in two indexed reads ([ADR-0034](adr/0034-integrations-switched-per-tenant-and-workspace-in-grantrs-table-audited.md), [lattice ADR-0027](../adr/0027-integrations-switched-per-workspace-through-one-port.md)). It checks no one, as `hidden` doesn't.

- **The registry and the installation are configuration.** `Grants(integrations=...)` takes the integrations a tenant's admins switch, lattice-core's `KNOWN` if omitted, and `installed=...` the keys the deployment installs, every one if omitted.
- **Three levels decide:** an integration is on in a workspace only if the deployment installs it and the tenant hasn't turned it off; then the workspace's setting decides, or, unset, the tenant's, or, unset too, its default. `grantr.core.effective` is the rule.
- **A tenant-wide command's call names no workspace,** so `is_enabled(tenant_id, None, key)` is the tenant's state, and the settings port's `value(tenant_id, None, key)` the tenant's value, which no workspace narrows ([lattice ADR-0044](../adr/0044-tenant-wide-commands-called-with-no-workspace-and-checked-on-the-tenant.md)). An empty workspace id is still refused: everything is off, and a setting is at its floor.
- **A key it doesn't know, or doesn't install, is off,** and so is every key while the store can't be read, with a warning.
- **`integrations` and `set_integration`** read and change a level's settings with `grantr:manage_integrations` there, which a tenant's owners and admins hold everywhere in it, and a workspace's admin in that workspace. `set_integration` records an `integration_set` entry for a real change only: setting what is set already records nothing.
- **`integrations_enabled`** answers every key for whoever can open the workspace, for the client that hides what is off.
- **An external provider only narrows,** by wrapping `is_enabled` in an `Integrations` of the application's that is on only where both are. lattice builds none.

## A person's own settings

A person's own settings are the layer below a workspace's ([lattice ADR-0051](../adr/0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md), [ADR-0044](adr/0044-a-persons-own-settings-stored-per-tenant-read-and-set-only-by-the-person.md)). `Grants` answers lattice-core's `PersonSettings` port, `values(tenant_id, workspace_id, person_id, keys)`, in one session and two queries whatever the number of keys, and `value` is unchanged: it answers the tenant's and the workspace's, which is every person's ceiling.

- **Own-only, by construction.** `person_settings` and `set_person_setting` have no person argument: the person is `by`. A service principal or an agent is refused, since only a person has settings of their own. The catalog's commands, `list_my_settings` and `set_my_setting`, and the routes under `/me/settings`, are the same two.
- **An admin sees nothing of them.** `settings` lists the tenant's and a workspace's layers only. The audit log has `person_setting_set`, with the key and the version, never the value.
- **A write is checked against the tenant's ceiling, and a workspace that narrowed further clamps the row at read,** so a row is never rewritten by a lower ceiling, and applies again when the ceiling rises.
- **A non-member has no layer,** so the port answers the workspace's value. **Removing a member deletes their rows,** and a deleted tenant's go with it.
- **A failed read answers what each setting declares** (lattice ADR-0051): its floor, or the operator's value for a setting that says `"base"`.

## Approvals

`Grants.approvals()` returns `GrantrApprovals`, lattice-core's `Approvals`: the store of the approvals a call asks of a person before it goes ahead ([ADR-0038](adr/0038-approvals-stored-per-tenant-answered-by-grantrs-subjects-groups-and-grants.md), [lattice RFC-0011](../rfcs/0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md)).

- **An approval is its tenant's.** Its id is `apr~<tenant>~<token>`, so each read and change runs as that tenant, under its row-level security. Another form of id, or one whose tenant has no such approval, is unknown.
- **The first answer wins.** `answer` reads the approval pending and settles it in its tenant's transaction, with its audit entry; every other change to the tenant waits. The other answers get `AlreadyAnswered`, carrying the first. `take` does the same for the one call an approved approval lets through.
- **grantr decides who may answer,** from its own members, groups and grants, never from the groups an answerer claims:
  - only a member of the tenant answers;
  - a member answers if the approval names it, or a group it is in, or if it holds the approval's action on the approval's workspace, or on the tenant for a tenant-wide call's approval, which names none;
  - a different approver is never the person who asked, unless the approval says `alone` (a tainted outbound call's) and no other member of the tenant, person or service principal, could answer it by this same rule: then the asker, as a member, may, and the answer's audit entry says `alone` ([ADR-0038](adr/0038-approvals-stored-per-tenant-answered-by-grantrs-subjects-groups-and-grants.md)'s amendment);
  - a service principal whose own key asked an approval never answers it, by kind and id, with or without a different approver and never `alone` ([ADR-0039](adr/0039-the-enforcers-gate-and-audit-answered-by-grantr-each-call-as-the-person-it-is-for.md)'s amendment);
  - a confirmation is its one named person's, on `portalr:confirm`;
  - a service principal answers only by holding the action through a grant made to it, not to its groups: the subjects and groups an approval names are people, since a principal's id may be a person's too. It never answers a confirmation.
- **`grantr:answer_approval`** is the action a policy names. Tenant owners and admins hold it, and a workspace's admins in their workspace. A person delegates answering by granting it, or a custom role that holds it.
- **The checks an answer passes,** after who: an answer to other arguments than those shown is refused, and so is any scoped answer, since nothing offers a scope yet. An approval past its deadline takes no answer.
- **`expire_due()` is the sweep:** in each tenant, in a transaction of its own, it expires every pending approval past its deadline.
- **`withdraw`** closes a pending one when its run stops. **`pending(scope, subject)`** lists what a subject may answer in a workspace, oldest first, and **`answerable(tenant, subject)`** in every workspace of the tenant. **`watch`** reads an approval every `poll` until it is settled.
- **`shown(id, subject)`** is an approval as it stands, whatever its state, to whoever may answer it and to the person it was asked for, while each is a member of its tenant; to anyone else it is unknown ([ADR-0040](adr/0040-approvals-over-the-admin-api-read-by-who-may-answer-them-answered-on-portalrs-pages.md)).
- **What is restricted from someone stays so on an approval.** One that names a thread or artifact restricted from them, by its id anywhere in what it shows, isn't shown or listed to them, and they can't approve it. They may still deny it from its thread, where artifactr says only that a call waits. The same check, `lattice_core.text.names`, leaves such a call out of a thread ([ADR-0040](adr/0040-approvals-over-the-admin-api-read-by-who-may-answer-them-answered-on-portalrs-pages.md)'s amendment).

## Bindings

`Grants.bindings()` returns `GrantrBindings`, lattice-core's `Bindings`: which of a source's events reach which workspace ([ADR-0041](adr/0041-bindings-stored-per-tenant-beside-the-operators-read-across-tenants-for-the-intake.md), [lattice ADR-0040](../adr/0040-bindings-declared-in-lattice-core-stored-by-grantr-beside-the-operators-layer.md)).

- **Two layers.** The operator's, given as `Grants(operator_bindings=...)` from the deployment's configuration and never stored, and each tenant's, in its own rows.
- **A tenant's owners and admins change its own** with `bind` and `unbind`, under `grantr:manage_bindings`, each in its audit log in its transaction. `listed` reads the operator's, then the tenant's.
- **`for_connection(source, connection)`** answers the deployment's intake: the operator's bindings of the connection, then each tenant's, read tenant by tenant under its own policy. **`for_workspace`** reads one workspace's.

## Connections

`Grants.connections()` returns `GrantrConnections`: the outside clients people connected to their tenants through portr's consent page (lattice RFC-0014, [ADR-0043](adr/0043-connections-grantr-objects-one-tenant-each-read-on-every-call-revoked-at-once.md)).

- **A connection is one tenant's,** for one person and one client (its OAuth `client_id`, name and URI), with the toolsets they chose and `core` always. `connect` makes it, as the person, who must be a member; connecting a client again while its connection is live adds the toolsets to it, as `add_toolsets` does when a client steps up.
- **Every member reads and revokes their own,** with `grantr:read_connections` and `grantr:revoke_connection`; whoever holds `grantr:add_member` on the tenant, its owners and admins, every one. A revoked connection is kept, with `revoked_at`.
- **portr reads it on every call:** `live(tenant, client_id, user)` is the person's live connection of the client, so a revocation stops the next call, not the token's expiry. `used` notes `last_used_at`, at most every five minutes, unaudited.
- **A member's connections go with them,** as their keys do, and a tenant's with it.

## The enforcer's ports

lattice-core's enforcer asks grantr two things on every call ([ADR-0039](adr/0039-the-enforcers-gate-and-audit-answered-by-grantr-each-call-as-the-person-it-is-for.md), [lattice ADR-0037](../adr/0037-the-enforcement-path-in-lattice-core-refusals-by-step-approvals-resumed-by-id.md)).

- **`Grants.authorize()`** is its `Authorize`: `check` of the capability's action on the call's workspace, or on the tenant for a tenant-wide command's call, which names none ([lattice ADR-0044](../adr/0044-tenant-wide-commands-called-with-no-workspace-and-checked-on-the-tenant.md)): a role held on one workspace doesn't allow it. A person is checked as their `User`, through an outside client too; an agent's run or a code session acting for a person, as that person; one acting with a service principal's own key (`RunCaller.client`), as that principal, whose grants decide at each call and whose audit entry names it; one acting for no one, as the agent, which holds nothing. A call naming an id no tenant can have holds nothing. An application may pass its own `subject_of`.
- **`Grants.capability_audit()`** is its `Audit`: each call is one `capability_called` entry in its tenant's log, made by the person it was for or the agent. It holds the steps, the outcome, the approval, and the rule whose run called, if one did, never the arguments or the output. A call naming a tenant that doesn't exist is recorded in the deployment's log with the tenant it named, and recording never refuses.

## Keys

A service principal's id is a `PrincipalId` ([ADR-0028](adr/0028-a-principals-id-cant-pass-for-the-libraries-actors.md)). Its key is `grantr_sk_<id>_<secret>`: an 8-byte public id and 32 random bytes, in hex. `issue_key` returns it once; grantr stores the id, the tenant, the principal and a SHA-256 digest of the secret. `authenticate` finds a key by its id and compares digests in constant time, and answers with the key's tenant and principal, so a key reaches only its own tenant.

## The audit log

Every command appends one typed event, such as `Granted` or `MemberRemoved`, to one append-only log for the deployment. Each entry has its sequence number, the time, the tenant it changed (`None` for the operators, and for a tenant's creation in the deployment's log) and who made it (`None` for the first operator). A tenant's entries are read in order, paged forward by sequence number or back from the end as artifactr's log is, and a read may keep only some event types, or one subject's changes ([ADR-0030](adr/0030-the-audit-log-read-by-type-and-actor.md), [ADR-0032](adr/0032-the-audit-log-read-newest-first.md)). Creating a tenant appends two: `tenant_created` to the tenant's log, and `deployment_tenant_created`, naming the tenant, its owner and the creator, to the deployment's, in the same transaction, so an operator who isn't a member of the tenant it created is seen to have created it ([ADR-0033](adr/0033-a-tenants-creation-in-the-deployments-log.md)). Turning an integration on or off, or unsetting it, on the tenant or in a workspace, is `integration_set` ([ADR-0034](adr/0034-integrations-switched-per-tenant-and-workspace-in-grantrs-table-audited.md)). A binding made or removed is `binding_added` or `binding_removed`, made by who changed it ([ADR-0041](adr/0041-bindings-stored-per-tenant-beside-the-operators-read-across-tenants-for-the-intake.md)). An approval asked, answered, or closed unanswered is `approval_asked`, made by the person its call acts for or by no one; `approval_answered`, made by whoever answered; and `approval_closed`, expired or withdrawn, made by no one ([ADR-0038](adr/0038-approvals-stored-per-tenant-answered-by-grantrs-subjects-groups-and-grants.md)). Taking an approval records nothing here: the enforcer audits the call, as `capability_called` ([ADR-0039](adr/0039-the-enforcers-gate-and-audit-answered-by-grantr-each-call-as-the-person-it-is-for.md)). A key's secret and digest are never in it, and refusals aren't recorded.

## The hooks

`Grants.hooks(subject_of)` returns the libraries' `authorize` and `hidden` hooks ([ADR-0012](adr/0012-every-item-an-access-names-and-hooks-typed-by-actor.md)). `subject_of` is the application's map from a library's actor to a subject. `authorize` checks the access's action on what it is about:

| The access names | Checked on |
|---|---|
| No workspace | The tenant |
| A thread, an artifact or a rule | Each of them, all of which must allow it |
| None of them | The workspace |

A store that can't be read is not a refusal. `authorize` raises `StoreUnreadable`, which is lattice-core's `Unavailable`, an `OSError`, where a refusal would have said the person was removed, and an open stream would have taken it for one ([ADR-0045](adr/0045-the-hook-says-so-when-the-store-cannot-be-read-and-does-not-refuse.md)). So do the reads an application makes to know who is asking: `member`, `memberships`, `tenant_roles`, `workspaces` and `authenticate`. The template's application answers it 503 with `Retry-After`, and says nothing of what the store said. `Grants.check`, which the enforcer's decisions use, still answers `False`.

`hidden` returns the restricted threads and artifacts in a workspace on which the actor's subject holds nothing: the check's rule above. The application's own principal sees everything, and the agent acting for no one no restricted item.

## Storage

`Storage` is the port ([ADR-0013](adr/0013-transactions-by-tenant-and-one-audit-log.md)), with two adapters: `InMemoryStorage`, and `SqlStorage`, below.

- **A transaction is in one tenant,** or on the deployment, and serialized with every other there. The in-memory adapter runs one at a time, on a copy it keeps only if the block exits normally.
- **Every read is in one tenant, but three:** `tenant_grants` and `key` span tenants, since they are asked before the tenant is known, and `tenants` lists them for operators.
- **`approval` and `approvals` read a tenant's approvals:** one by its id, or the pending ones, in a workspace or past a time, oldest first. `put_approval` stores one as it stands.
- **`grants` answers for a grantee and its groups,** optionally on some resources: the grants query a check makes. `has` looks up one grant, for membership and duplicates.
- **grantr knows a workspace, thread, artifact or rule once a grant names it,** or something in it, or once a thread or artifact is restricted, and `resources` lists those, leaving out restricted items the subject can't see. A check writes nothing ([ADR-0015](adr/0015-a-check-writes-nothing.md)).

The contract test, `tests/grants/test_contract.py`, runs every behaviour on this page against memory, SQLite and PostgreSQL. The PostgreSQL tests run when `GRANTR_TEST_POSTGRES_URL` is set, as CI sets it, and `moon run grantr:pg-up` starts a database.

### SQL

`SqlStorage` keeps grantr in the application's database, in twelve `grantr_`-prefixed tables, with Alembic migrations that record their version in `grantr_alembic_version` ([ADR-0016](adr/0016-the-sql-adapter.md)).

- **A subject and a resource are stored in typed columns,** their kind, workspace and id, with an empty string for a part they don't have. A grant's primary key, its tenant, resource, subject and role, is the index a check reads, and every other query has an index that leads with its filter.
- **A check is one query, one more when a grant names a custom role, and one more, by primary key, on a thread or artifact** when a grant around it applies; the subject's groups are a subquery of the first.
- **The deployment is the tenant `~deployment`,** which no tenant id can be: a tenant id is not empty and has no `~`.
- **A transaction locks its tenant's row** in `grantr_tenants`, inserting it first if needed; the row's `live` flag says whether the tenant exists.
- **The audit log's sequence numbers are the database's.** A tenant's transactions run one at a time, so its entries are numbered in the order they commit, and so are the deployment's: its writers, a creation among them, take one advisory lock, after the tenant's row lock, and hold it until they commit ([ADR-0033](adr/0033-a-tenants-creation-in-the-deployments-log.md)). Each entry's event type, and its maker in a subject's three columns, are columns too, each indexed after the tenant: a single type, or a single maker, is one index's range, and the two together are an index's range and a filter. On PostgreSQL that holds for a page back from the end too; SQLite may read the tenant's index and filter. Migration 0004 added and filled them. Migration 0005 lets a tenant's transaction insert the deployment log's one entry of its own creation, and nothing else of the deployment's ([ADR-0033](adr/0033-a-tenants-creation-in-the-deployments-log.md)).
- **Integrations' settings are `grantr_integrations`,** by tenant, workspace (`""` for the tenant's own) and key, with the setting as JSON; migration 0006 creates it, with the tenant policy every table has ([ADR-0034](adr/0034-integrations-switched-per-tenant-and-workspace-in-grantrs-table-audited.md)). Settings are `grantr_settings`, alike, from migration 0007 ([ADR-0035](adr/0035-settings-narrowed-per-tenant-and-workspace-in-grantrs-table-versioned-audited.md)).
- **Bindings are `grantr_bindings`,** by tenant and id, with the workspace, source and connection as columns, indexed after the tenant for a connection's and a workspace's, and the binding as JSON. Migration 0009 creates it, with the tenant policy ([ADR-0041](adr/0041-bindings-stored-per-tenant-beside-the-operators-read-across-tenants-for-the-intake.md)).
- **Connections are `grantr_connections`,** by tenant and id, with the person and the client as columns, indexed after the tenant for a person's connection of a client, and the connection as JSON. Migration 0010 creates it, with the tenant policy every table has.
- **Approvals are `grantr_approvals`,** by tenant and id, with the state and the workspace as columns, indexed after the tenant for the reads of pending approvals, and the approval as JSON. Migration 0008 creates it, with the tenant policy ([ADR-0038](adr/0038-approvals-stored-per-tenant-answered-by-grantrs-subjects-groups-and-grants.md)).
- **A person's own settings are `grantr_person_settings`,** by tenant, person and key, with the value as JSON, its version and who wrote it; migration 0011 creates it, with the tenant policy ([ADR-0044](adr/0044-a-persons-own-settings-stored-per-tenant-read-and-set-only-by-the-person.md)).
- **Every database call is awaited to its end,** even when its caller is cancelled, as in the libraries' SQL storage.
- **Row-level security is an option** ([ADR-0026](adr/0026-row-level-security-under-the-scoping.md)). With `row_level_security=True`, each transaction names its tenant, or `~deployment`, in `lattice.tenant_id`, and the policies migration 0003 creates on PostgreSQL keep every command to its tenant's rows, and let it read the deployment's grants and group members besides. `migrate(application_role=...)` grants a role that owns nothing the tables. `tenant_grants`, `key` and `tenants`, which span tenants, go to `across_tenants`, an engine as the tables' owner, and nothing else does.

## Commands

`grantr.commands.CATALOG` declares every action on access as a lattice-core command (lattice [ADR-0041](../adr/0041-the-command-declaration-a-capability-with-its-toolset-exposure-route-and-surfaces-in-a-static-catalog.md), [ADR-0042](adr/0042-grantrs-commands-every-action-on-access-a-command-called-as-the-person-it-is-for.md)), named `grantr.<name>`, which portalr, outside clients and other libraries' agents reach through the enforcer.

- **Each is gated by the action grantr's own method asks,** a list by the action that manages it, and every grantr action but `grantr:create_tenant` (portalr's) is some command's gate. Each is in the `admin` toolset, but the approvals' reads, in `core`, and links to its page in portalr's admin where it has one.
- **`admin_high`:** `grantr.delete_tenant`, `grantr.revoke_key`, `grantr.grant_on_tenant` (granting on a workspace or item is `grantr.grant`), `grantr.define_role`, `grantr.grant_operator` and `grantr.revoke_member_connection`, each confirmed by its caller.
- **Not exposed:** `grantr.answer_approval` and `grantr.issue_key`, portalr's alone.
- **`grantr:read_approvals`** gates `grantr.list_approvals` and `grantr.read_approval`, and every member holds it.
- **`grantr.list_restrictions`** reads a workspace's restricted threads and artifacts, with `grantr:restrict`, as its route does: lattice's parity test found the route had no command (lattice [ADR-0042](../adr/0042-parity-every-operation-names-its-command-and-one-test-holds-the-catalogs-to-grantr.md)).
- **`grantr:manage_bindings`** gates `grantr.list_bindings`, `grantr.bind` and `grantr.unbind`, which no admin page links to yet.
- **Connections:** `grantr:read_connections` gates `grantr.list_connections`, and `grantr:revoke_connection` both `grantr.revoke_connection`, one's own, and `grantr.revoke_member_connection`, another member's, which is `admin_high` ([ADR-0043](adr/0043-connections-grantr-objects-one-tenant-each-read-on-every-call-revoked-at-once.md)).
- **`provider(grants)`** is lattice-core's `Provider`: each call runs as the person it is for (`subject_of_call`), in its tenant, so grantr checks it again, and answers JSON text. The catalog is `schemas/grantr.commands.json`, which `grantr:schema` regenerates.

## The admin API

Each route says the command it calls in the document's `x-lattice-command`, or why it calls none, which lattice's parity test holds to the catalogs (lattice [ADR-0042](../adr/0042-parity-every-operation-names-its-command-and-one-test-holds-the-catalogs-to-grantr.md)).

`grantr_router(grants, resolve_actor=...)` is the admin API, mounted at `/grantr/v1` ([ADR-0017](adr/0017-the-admin-api.md)). `resolve_actor` returns a `Caller`: the subject, and, for a key, its one tenant, which the router holds every request to.

| Path | What it does |
|---|---|
| `GET /me` | With `X-Tenant`, the caller's roles there and the workspaces they can open; without, their memberships |
| `POST /checks` | A batch of up to 100 `{action, resource}` questions, answered in order |
| `GET /catalog` | The built-in roles a tenant's admins grant, each with where it may be granted, and the actions a custom role may hold, and where ([ADR-0031](adr/0031-the-catalog-read.md)) |
| `GET`, `POST /tenants`; `DELETE /tenants/{tenant}` | List, create and delete tenants |
| `PUT`, `DELETE /operators/{user}` | Grant and revoke the operator role |
| `GET /audit`, `GET /tenants/{tenant}/audit` | The deployment's and a tenant's audit log, in the window `after_seq < seq < before_seq`, the first `limit` or the last `last`, oldest first, and kept to some types (`type=`, which may repeat) or one subject (`actor_kind=`, `actor=`, and `workspace=` for a rule) |
| `/tenants/{tenant}/members`, `/groups`, `/roles`, `/grants`, `/revocations`, `/keys`, `/restrictions` | The lists and commands above |
| `GET /tenants/{tenant}/integrations`, `PUT /tenants/{tenant}/integrations/{key}` | Every integration as it is set on the tenant, and setting one with `{"on": true, false or null}`, `null` to unset; with `grantr:manage_integrations` on the tenant |
| `GET /tenants/{tenant}/workspaces/{workspace}/integrations`, `PUT .../integrations/{key}` | The same in a workspace, with `grantr:manage_integrations` on it |
| `GET /tenants/{tenant}/workspaces/{workspace}/enabled-integrations` | Whether each integration is on in the workspace, for whoever can open it |
| `GET /tenants/{tenant}/approvals`, `GET .../approvals/{id}`, `POST .../approvals/{id}/answer` | The pending approvals the caller may answer, in every workspace or one (`workspace=`); one approval, for whoever may answer it or the person it was asked for; and an answer, `{approved, arguments_digest, reason, surface}`, on `portalr` or `portalr:confirm` ([ADR-0040](adr/0040-approvals-over-the-admin-api-read-by-who-may-answer-them-answered-on-portalrs-pages.md)) |
| `GET`, `POST /tenants/{tenant}/bindings`; `DELETE /tenants/{tenant}/bindings/{id}` | The bindings reaching the tenant's workspaces, the operator's first (`workspace=` for one); binding a source's connection, `{workspace, source, connection, select, types, trust, options}`; and removing one; with `grantr:manage_bindings` on the tenant ([ADR-0041](adr/0041-bindings-stored-per-tenant-beside-the-operators-read-across-tenants-for-the-intake.md)) |
| `GET /tenants/{tenant}/connections`, `DELETE /tenants/{tenant}/connections/{id}` | The connections the caller may read, revoked ones too: their own, or every one with `grantr:add_member` (`user=` for one person's); revoking one, their own or, with `grantr:add_member`, another's |
| `GET /tenants/{tenant}/me/settings`, `PUT /tenants/{tenant}/me/settings/{key}` | The caller's own settings, each with what applies to them, the tenant's ceiling and their version; and setting one with `{"value": ...}`, `null` to unset, at `If-Match`. A person alone: a service key is refused, and the path names no one else ([ADR-0044](adr/0044-a-persons-own-settings-stored-per-tenant-read-and-set-only-by-the-person.md)) |

Refusals keep the libraries' shapes, `{"type", "message"}`: 401 `unauthorized` without a caller, 403 `forbidden`, 404 `not_found` for an approval the caller may not see, 409 `version_conflict` and `invalid_state`, 422 `invalid`, and 400 `tenant_required` when a caller in several tenants names none. Its OpenAPI document is committed in `packages/grantr/schemas/grantr.openapi.json`; `moon run grantr:schema` regenerates it, and a test fails when it drifts.

## In stackr's template

stackr's template, with `access=grantr`, is how an application wires grantr in ([stackr ADR-0019](../stackr/adr/0019-access-with-grantr-in-the-template.md)):

- **Who each request is.** A token's user, in the tenant the request names (`X-Tenant`, a WebSocket's `tenant` parameter, or the user's only one), checked against grantr's memberships; or a key, in the `Authorization` header only, as its principal in its one tenant.
- **Who each actor is,** for the hooks. A person, and a client or agent's turn acting for one, is checked as that person; a client acting for no one as its key's principal; the application's own work, its code rules' runs and relayr's bridge as the application; a stored rule's run as its `RulePrincipal`; and anything else as the agent, which holds nothing.
- **Its own tools.** `make operator`, `make tenant` and `make migrate-tenants` set up tenants in process ([ADR-0021](adr/0021-the-deployments-own-tools.md)), and `make db-roles` makes the role row-level security holds ([row-level security](guides/row-level-security.md)).
- **The permission matrix** in `access.md`, every role against every action, which a test keeps current.

## Telemetry

grantr records through the OpenTelemetry API only ([ADR-0018](adr/0018-telemetry-through-the-api.md)): the `grantr.checks` counter, by action (`unknown` for one in no catalog), outcome and reason; a `grantr.check` span for each check slower than `slow_check`; and each audit entry, logged as JSON on the `grantr.audit` logger once its change commits.
