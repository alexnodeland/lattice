# ADR-0069: The catalog: two reads under one action

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Implements:** lattice [RFC-0013](../../rfcs/0013-event-sources-stored-workflows-and-reflexrs-catalog.md)'s catalog (#840)

## Context

Event types and actions are registered only in code. A rule's `then: {"action": "triage"}` names something no endpoint lists, and an agent that drafts rules cannot see which types and actions exist. RFC-0013 fixes the routes, the tools and a new grantr action, `reflexr:read_catalog`. It lists four new actions, `read_catalog`, `read_sources`, `retry_source_dead_letter` and `backfill_source`; only the first has anything to guard until sources land (#839, #841).

An action is registered on the `Reactor`, not on `Workspaces`, so a workspace does not know them. Agents and graphs are adapters in `reflexr.agent`, which the workspace layer may not import.

## Decision

- **Two reads on `Workspace`**, each asking `reflexr:read_catalog` once, before anything is read:
  - `list_event_types()`: each type the workspace's rules may watch, ordered by name, with its namespace, JSON Schema, the participants reserved to publish it (ADR-0057, by its name or else its namespace's) and `emitted`, whether only runs may publish it.
  - `list_actions()`: each action, ordered by name, with its kind (`function`, `agent` or `graph`), description, params schema, the event types an agent may emit, the workspace's rules that run it (code rules and active stored rules, as `rule_statuses` reads them) and a graph's diagram as Mermaid.
- **On every surface through the one command handler:** `GET /workspaces/{id}/event-types` and `/actions`; the MCP tools `list_event_types` and `list_actions`; the commands `reflexr.list_event_types` and `reflexr.list_actions`, tier `read`, gated by `reflexr:read_catalog`. The answers' models are in the generated OpenAPI and commands documents.
- **`reflexr:read_catalog` joins `ACTIONS`.** grantr's roles take every `read_` action, so members hold it with the other reads, and the template's `access.md` and the matrix page list it.
- **The `Reactor` hands the workspaces what it runs.** Constructing it calls `Workspaces.describe_actions` with a description of each action, so applications register actions as before. A process whose `Workspaces` has no reactor lists none; a later reactor replaces the earlier one's.
- **An action describes itself through an optional protocol, `Described`:** `kind`, `description`, `emits` and `mermaid()`. `AgentAction` and `GraphAction` implement it; `AgentAction` reads its emit allowlist from its `EventContext` capabilities, and both take a `description`. Any other action is a `function`, described by the first paragraph of its docstring, or of the function given to `with_params`. `Action` gains no member.
- **Not here:** the `sources` and `history_from` of an event type, the `workflow` kind and `version` (RFC-0012), the actions of `read_sources` and the source routes, the `participant` and `correlation_id` filters on events, and relayr's refusal of a draft that names an unknown type or action.

## Options considered

### Option A: Reactor hands over descriptions (chosen)

**Pros:** applications register actions as they do; the workspace layer imports no adapter.
**Cons:** the catalog is empty until a reactor exists, and the last reactor wins.

### Option B: `Workspaces(actions=...)`

**Pros:** the catalog does not depend on a reactor.
**Cons:** every application names its actions twice, and the two can disagree.

### Option C: A required `kind` and `description` on `Action`

**Cons:** every function action would change, and adding a member to a protocol breaks implementers.

## Consequences

- Easier: a person, an agent or portalr can look up what a rule's action is, and what a type's fields are.
- Harder: an action that wants a better description than its docstring has to say so itself.
- To revisit: `list_event_types` gains `sources` and `history_from` with #841; `list_actions` gains the `workflow` kind with RFC-0012; the reads filter by what the caller may read once reflexr has per-rule grants for it.
