# ADR-0070: The workflow spec in core, conditions shared with rules, and one step kind to start

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

## Context

[lattice RFC-0012](../../rfcs/0012-the-six-primitives-and-the-workflow-spec.md) gives reflexr a workflow: an ordered list of steps that runs as one durable run, whoever starts it. The owner decided where the spec lives (W1), how its conditions are written (W2) and what 0.3.0's schema holds (W4) on 2026-10-31. This ADR records those three decisions where the code is, with the first piece that builds them: the models, `holds`, `to_field` and `check_workflow`. Run causes, the executor, budgets that stop a run and every other step kind are later pieces; the issues that block those (#900, #953, #967) don't block this one.

## Decision

- **The spec lives in `reflexr.core.workflows`** (W1), pure and importing pydantic and `lattice_core.schema` alone, as `reflexr.core.rules` does. Only reflexr runs and checks a workflow, so it is reflexr's domain and not lattice-core's ([lattice ADR-0018](../../adr/0018-lattice-core-what-the-libraries-share.md)). relayr will wrap it as an artifact, as it wraps `Rule`; portalr reads its generated JSON Schema, `schemas/reflexr.workflows.v1.json`, which `reflexr:schema` writes and a test checks for drift.
- **Conditions are the rule language** (W2). A step's `when` is `where`, `all`, `any` or `not`, in the JSON a rule's filter has, over the run document in place of an event. `evaluation.holds(condition, document)` makes the comparison `matches` makes over an event, through one function, so an operator, an ordering of like types and a missing field mean the same in both. There is no `on` (only an event filter needs it) and no `predicate` (Python isn't data). A workflow's condition models are `AllCondition`, `AnyCondition` and `NotCondition`, since the rule's contain filters that a workflow must not.
- **`where` gains `to_field`,** a path compared with in place of `value`, which it excludes; `exists` takes none, and so does `matches`, whose pattern is written in the definition and checked there, never read from run data. It is additive to `reflexr.rules.v1.json`, and a rule that doesn't use it serializes as before, so its definition digest doesn't change and no stored rule's state is reset.
- **References are typed by where they stand.** A field that takes only references (`with`, `outputs`, a condition's `field` and `to_field`) holds a path as a string. A field that takes values holds a reference as exactly `{"ref": "<path>"}`, never a bare string, so one is never mistaken for a literal; `{"literal": ...}` passes an object that is itself one (W7). Data reaches an agent task only through `with`, never into its `task` text.
- **0.3.0's schema holds `agent_task` alone** (W4). `Step` is that one model for now, and each later kind joins the union, with its runner, as a minor version of `reflexr.workflows.v1`. A kind that isn't built isn't in the contract, so no untried field is fixed as one. `may` narrows an agent task's toolset to the outbound capabilities it names (W8).
- **`check_workflow(workflow, catalog)` lists every problem at once,** as `check_stored` does for rules: `duplicate_step`, `unknown_ref`, `forward_ref`, `unknown_agent`, `unknown_capability`, `not_enabled` and `over_cap`. It reads nothing: `Catalog` is a protocol that the workspace layer will answer from the capability registry, the agents port and the settings. The checks that need more of the spec (types flowing between steps, reachability, depth, estimates) come with the kinds that need them.

## Options considered

### Option A: In `reflexr.core`, rules' conditions, one kind (chosen)

| Dimension | Assessment |
|---|---|
| Complexity | Low: one module, one comparison, one catalog protocol |
| Consistency | One language for rules and workflows |
| Contract | Only what is built |

**Pros:** nothing duplicated; a stored rule and a workflow are checked alike; the schema grows by minor versions.
**Cons:** `where` carries a field that only a second use needed.

### Option B: In lattice-core

Every library could read the spec, but it is one package's domain, which ADR-0018 keeps out.

### Option C: A second expression language (CEL, JSONLogic)

Richer, but rules and workflows would read the same words differently.

### Option D: The whole vocabulary in v1, refused at check until built

A complete contract at once, with every untried field fixed in it.

## Consequences

- A workflow is data a person or an agent can write and validate before it runs; the checker gives an agent every problem in one pass.
- `reflexr.rules.v1.json` gains `to_field`, an additive, minor change; `lattice:breaks` sees none.
- `evaluation.holds` is not exported from `reflexr.core`, whose `holds` already means a run that holds its scope.
- The executor, run causes and budgets (RFC-0012's Tracking items 3 and 4), stored workflows and the other kinds follow, each a later change to this contract.

## Action items

1. [x] `reflexr.core.workflows`, `holds`, `to_field` and `check_workflow`, with the schema and its drift test.
2. [ ] The executor, run causes and budgets that stop a run.
3. [ ] Each later step kind, as a minor version.
