# ADR-0078: The agent's toolset for forms, and no apps yet

**Status:** Accepted, amended 2026-12-24 (see Amendment)
**Date:** 2026-10-17
**Deciders:** Alex Nodeland

## Context

[lattice RFC-0005](../../rfcs/0005-forms-dashboards-and-mini-apps.md) gives the agent `ask_form`, `create_form`, `show_dashboard` and `update_dashboard` in phase 1, as an application toolset ([ADR-0017](0017-application-toolsets-and-capability-events.md)), and `make_app` and `update_app` only in phase 2, when the application turns apps on.

## Decision

- **`artifactr.ui.agent.ui_tools(*, forms=True, dashboards=True)`.** It has no `apps` parameter: phase 2 adds it with its tools, rather than a parameter that refuses itself now.
- **Each tool validates what the model wrote before anything is recorded,** and gives a refusal back as `ModelRetry` whose message names every field and keyword, since `ArtifactWorkspace` turns a core refusal into a retry with its message alone.
- **`ask_form` raises `CallDeferred`,** so the request's `args` are the tool's own: `title`, `schema`, `ui`. It is a question; its answer is the tool's result when the run resumes.
- **A bar or line chart holds at most three series (`MAX_SERIES`), and more are refused,** not folded into "Other" as RFC-0005's table says: the agent learns of the limit from the refusal and chooses what to show, rather than portalr dropping series the agent sent. A donut keeps every part, and portalr folds past the third.
- **`show_dashboard` and `update_dashboard` write `as_of` as the moment they run,** since a snapshot is true when the agent wrote it.
- **The tools' descriptions describe the subset in words, from its limits,** and give the panels' JSON Schema, so they never change between requests.
- **`AGENT_TYPES`, `(Form, Dashboard)`, is what the agent's `ArtifactWorkspace` takes:** its generic tools then make and edit forms and dashboards, and never a submission, which is a person's, or an app, which phase 2 offers through tools of its own. `UI_TYPES` is for `Workspaces(types=...)`.

## Consequences

- Easier: a model learns the subset from the description and from each refusal.
- Revisit: phase 2's `make_app`, offered while `ui:mini-apps` is on ([ADR-0080](0080-integrations-on-or-off-per-workspace.md)).

## Amendment (2026-12-24): each kind is described once

`ArtifactWorkspace` takes the application's own types alone, not `AGENT_TYPES` beside them.

`create_artifact` describes every one of its `types` by its JSON Schema, in every request. The form's and the dashboard's took 16 KB of a request, and `ui_tools()` described both again, as the tools that make them. A hosted model reads that in a moment. Qwen3.5-4B, a small model run on a laptop's CPU (an Apple M3 Max, with no GPU), took two and a half to three minutes to read the generated application's 8,187 tokens before its first word, and a home computer is slower.

- **`ui_tools()` makes forms and dashboards, and is the one place that describes them.** The model still edits a form's title or archives either with the generic tools, which take any artifact.
- **`create_form` says its schema is as for `ask_form`,** as `update_dashboard` says its panels are as for `show_dashboard`. The two are offered together or not at all.
- **`AGENT_TYPES` stays,** for an agent without `ui_tools()`.
- **A test holds the descriptions' total size** (`test_every_tools_description_together_stays_small`), so a kind described twice fails it.
