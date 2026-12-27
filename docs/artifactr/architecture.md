# Architecture

> **Status:** v0.1 is built, as planned in [RFC-0001](rfcs/0001-v0.1-implementation-plan.md), and released as 0.1.0. [RFC-0002](rfcs/0002-observability-feedback-and-evaluation.md) has since added observability, typed feedback, the LLM gateway, and the `[evals]` extra over evalr. This document is evergreen: it is updated in the same pull request as the code that changes it, and the table below shows what exists today. Decisions are recorded in [`adr/`](adr/README.md), proposals in [`rfcs/`](rfcs/README.md), and the wire protocol in [`protocol.md`](protocol.md).

| Package | Status |
|---|---|
| `artifactr.core` | Implemented |
| `artifactr.telemetry` | Implemented: spans, attribution and the metric registry ([RFC-0002](rfcs/0002-observability-feedback-and-evaluation.md)) |
| `artifactr.workspace` | Implemented, with in-memory storage |
| `artifactr.agent` | Implemented |
| `artifactr.scores` | Implemented: the mirror that scores feedback, on evalr's mapping and ports |
| `artifactr.sql` | Implemented, on PostgreSQL and SQLite |
| `artifactr.fastapi`, `artifactr.mcp` | Implemented |
| `artifactr.otel`, `artifactr.langfuse`, `artifactr.litellm` | Implemented: the OpenTelemetry SDK, Langfuse and LiteLLM adapters |
| `artifactr.evals` | Implemented: datasets from the log, experiments, online evaluation and the end-to-end measures, over evalr |
| `artifactr.files` | Phase 1 of [lattice RFC-0003](../rfcs/0003-native-files-as-artifacts.md): native files' types, blobs, check-outs and the app port, unreleased ([its section](files/index.md)) |
| `artifactr.connect` | Implemented: connected apps, an operator's own FreeCAD or Blender through a vetted MCP server, off by default ([ADR-0085](adr/0085-connected-apps-an-operators-own-freecad-or-blender-through-a-vetted-mcp-server.md)) |
| `artifactr.capabilities` | Implemented, unreleased: the artifact tools as capabilities, called through lattice-core's enforcer ([ADR-0099](adr/0099-artifactrs-tools-as-capabilities-called-through-the-enforcer-whose-policy-asks-approval.md)), and the catalog bound to the workspaces and runner ([ADR-0103](adr/0103-artifactrs-catalog-bound-to-its-workspaces-and-runner-every-command-a-client-may-call.md)) |
| `artifactr.commands` | Implemented, unreleased: every action a person takes as a lattice-core command, in a static catalog, or listed with its reason ([ADR-0100](adr/0100-artifactrs-commands-every-action-a-command-or-listed-with-its-reason.md)) |
| `examples/docplan` | Implemented: server, terminal client and tests; observed, rated and routed when configured |

## What artifactr is

artifactr is a Python library for building chat applications in which a person and an agent collaborate through **shared, mutually editable artifacts**: documents, plans, specs, datasets, anything with structure.

The chat is one channel of communication. The artifacts are a second one. When the agent restructures a plan, or a person rewrites a paragraph the agent drafted, the edit says something about how each side is thinking. artifactr makes those edits first-class: versioned, attributed to whoever made them, visible to every participant, and fed back into the agent's context.

The library provides the machinery; applications provide the artifact types. A reference implementation, [`examples/docplan`](https://github.com/alexnodeland/lattice/tree/main/examples/docplan) (a Markdown document plus a structured plan), is built on the library's public API as one implementation of it ([ADR-0024](adr/0024-reference-implementation-as-a-workspace-member.md)).

### Goals

- Downstream projects define an artifact type by subclassing a Pydantic model. Versioning, conflict handling, change history, agent tools and transports come from the library.
- Every change, from any participant, takes the same path and produces the same events.
- The agent always knows what changed since it last looked, and who changed it.
- Multi-tenant, with many concurrent chats sharing a workspace's artifacts.
- Idiomatic use of Pydantic, pydantic-ai, SQLAlchemy, FastAPI and the MCP SDK, rather than parallel abstractions next to them.
- Small: six core concepts, readable in an afternoon.

### Non-goals (for now)

- Character-level real-time co-editing (CRDTs). Optimistic concurrency with patches covers turn-based collaboration; CRDT-backed types can come later behind the same interfaces.
- A frontend. The protocol is specified and typed; applications build their own UIs.
- Hosting or deployment tooling.

## Core concepts

| Concept | What it is |
|---|---|
| **Actor** | Who did something: a user, the built-in agent (per run), an external agent connected over MCP, the system, or an evaluator. Every event is attributed to one. |
| **Artifact** | A Pydantic model subclass that defines one artifact type. Stored instances are `Versioned[T]`: the data plus its id, version and last actor. |
| **Command** | An intent to change the workspace: edit an artifact, propose an edit, answer a proposal, post a message. Commands can be rejected. |
| **Event** | A fact that happened, appended to the workspace's log with a sequence number (`seq`). Events are never rejected or rewritten. |
| **Workspace** | A tenant-scoped handle over artifacts, threads and the event log. The only way to read or write. |
| **Session** | The pydantic-ai dependencies for one agent run: a workspace handle bound to the agent's actor, the thread, the artifacts in focus, and the application's own deps. |

Supporting types: `Envelope` (an event plus its `seq`, actor, timestamp, scope and trace context), `Proposal` (a suggested change awaiting a decision), `Thread` (a chat, named when it is started and renamed by `RenameThread`, which records `ThreadRenamed` with the name it had; a name nobody chose, `stand_in`, is later replaced by the application's own naming job, [ADR-0123](adr/0123-a-new-chat-is-named-by-a-small-model-beside-its-first-turn-and-never-over-a-persons-name.md)), and `Feedback` (a typed judgement of an artifact version, a thread, a turn or a message).

## Layers

```mermaid
graph TD
    app["Your application"] --> fastapi["artifactr.fastapi<br/>WebSocket + REST"]
    app --> mcp["artifactr.mcp<br/>MCP server"]
    app --> agent
    fastapi --> agent["artifactr.agent<br/>pydantic-ai capability"]
    fastapi --> workspace
    mcp --> workspace
    agent --> workspace["artifactr.workspace<br/>scoped handles, storage protocols"]
    sql["artifactr.sql<br/>SQLAlchemy storage"] --> workspace
    scores["artifactr.scores<br/>feedback as scores, on evalr"] --> workspace
    otel["artifactr.otel<br/>OpenTelemetry SDK"] --> telemetry
    langfuse["artifactr.langfuse<br/>Langfuse"] --> scores
    litellm["artifactr.litellm<br/>LiteLLM"] --> agent
    evals["artifactr.evals<br/>evalr"] --> agent
    workspace --> telemetry["artifactr.telemetry<br/>OpenTelemetry API"]
    telemetry --> core["artifactr.core<br/>pure, synchronous rules"]
```

Dependencies point one way. Each layer is usable without the ones above it.

The inner layers (core, telemetry, workspace, agent) form a hexagon of ports and adapters ([ADR-0034](adr/0034-ports-and-adapters-for-integrations.md)). A **port** is a small interface an inner layer owns: a `typing.Protocol` such as `Storage`, or an API that already plays the role, such as the OpenTelemetry API. An **adapter** implements a port in an extra's package, which imports its own libraries and the inner layers, never the other way round. The surfaces are driving adapters. `tests/test_layering.py` enforces all of it.

| Package | Depends on | Role | Responsibility |
|---|---|---|---|
| `artifactr.core` | pydantic, jsonpatch, lattice-core's `schema`, `context` and `text` | Inner | Every rule. Pure, synchronous, no I/O, no pydantic-ai, no OpenTelemetry. |
| `artifactr.telemetry` | core, the OpenTelemetry API, lattice-core's telemetry contract | Inner; its port is the OpenTelemetry API | Span attribution, the metric registry, and recording through the API. |
| `artifactr.workspace` | core, telemetry, lattice-core's `text`, `integrations`, `settings` and `context` | Inner; owns the `Storage` port | `Workspaces`, `Workspace`, storage protocols, in-memory storage. |
| `artifactr.agent` | workspace, telemetry, pydantic-ai | Inner; owns the `TurnContext`, `TurnEvaluator` and `CommandResults` ports | The `ArtifactWorkspace` capability, `Session`, `Runner`, live-output helpers, and the memory of commands' results. |
| `artifactr.scores` (needs evalr, from the `langfuse` or `evals` extra) | telemetry, workspace, evalr's core | Uses evalr's `ScoreSink` and `ScoreConfigStore` ports | Feedback as scores, named as each type is registered, and the mirror that records a workspace's feedback in a sink. |
| `artifactr.sql` (extra) | workspace, SQLAlchemy 2 async, Alembic, lattice-core's `sql` | Adapter for `Storage` | Durable storage on PostgreSQL and SQLite, and its migrations. |
| `artifactr.otel` (extra) | telemetry, the OpenTelemetry SDK, lattice-core's `otel` | Adapter for the OpenTelemetry API | `configure_telemetry`: providers, OTLP export, instrumentations and metric views, for applications, composed with other libraries' contributions ([ADR-0046](adr/0046-telemetry-that-composes-across-libraries.md)). |
| `artifactr.litellm` (extra) | agent, lattice-core's `litellm` | Adapter for pydantic-ai's `Model` | `litellm_model` and the `LiteLLMGateway` capability: each request's tenancy, session, trace, key and guardrails, and guardrail blocks as typed failures ([ADR-0043](adr/0043-the-litellm-adapter.md)). |
| `artifactr.langfuse` (extra) | agent, langfuse, lattice-core's `langfuse` | Adapter for `TurnContext` | A span filter that keeps whole traces, and each turn's trace attributes ([ADR-0039](adr/0039-the-langfuse-adapter.md)); feedback reaches Langfuse through evalr's score adapters ([ADR-0049](adr/0049-scores-on-evalr.md)). |
| `artifactr.evals` (extra) | agent, evalr | Adapter for `TurnEvaluator`, and for evalr's `FeedbackSource` and experiment `Task` | Datasets from the log, experiments that replay turns, online evaluation of turns with verdicts recorded as feedback, and the end-to-end measures ([ADR-0044](adr/0044-the-evalr-adapter.md)). |
| `artifactr.fastapi` (extra) | agent, FastAPI | Driving adapter | The thread protocol over WebSocket, and REST commands. |
| `artifactr.mcp` (extra) | agent, mcp, lattice-core's `logs` | Driving adapter | Artifacts as MCP resources, commands and reads as MCP tools. |
| `artifactr.files` (extra) | the public API of core and workspace; its `sql` layer SQLAlchemy 2 async, Alembic and lattice-core's `sql` | A domain built on artifactr, with ports of its own: `Blobs`, `Checkouts` and `App` | Native files as artifacts: manifests over a blob store, check-outs and agents' edits under one lease, and its own tables and migrations ([its architecture](files/architecture.md), [lattice ADR-0026](../adr/0026-a-distribution-needs-a-reason-integrations-are-extras.md)). |
| `artifactr.connect` (extra `connect`) | the public API of core, workspace and agent; the MCP SDK's client and anyio | A toolset, with lattice-core's switches and the workspace's `authorize` as its gates | Connected apps: a vetted server's tools, from the vetted release's own program, filtered by risk, code and network calls approved by a person every call, and so is an `edit` the entry names as one that deletes, or the operator names ([ADR-0106](adr/0106-a-connected-apps-edit-that-deletes-waits-for-a-person.md), [the guide](guides/connected-apps.md)); each risk's capability tier (`TIERS`); `connected_app_review`, the app's review for lattice-core's `Enforced` |
| `artifactr.capabilities` | the public API of core, workspace and agent; `artifactr.commands`; lattice-core's `capabilities` and `commands` | Providers for lattice-core's capability registry | The artifact tools as capabilities, for callers outside artifactr's threads, and the catalog's commands a client may call, each opening the call's workspace as its actor ([Capabilities](#capabilities)) |
| `artifactr.commands` | pydantic and lattice-core's `capabilities` and `commands` only | A static catalog for lattice-core's commands | Every action a person takes on threads and artifacts as a command, each command's arguments (`artifactr.commands.arguments`, and `ARGUMENTS` by name), its document `schemas/artifactr.commands.json`, and `LISTED`, each action no command gates, with its reason ([ADR-0100](adr/0100-artifactrs-commands-every-action-a-command-or-listed-with-its-reason.md)) |
| `artifactr.ui` (extra `forms`) | the public API of core, workspace and agent | A domain built on artifactr, filling its check hook | Forms, dashboards and mini apps in the chat: the schema subset, its types, checks and agent toolset ([Forms and dashboards](#forms-and-dashboards)) |

### `artifactr.core`: sans-IO

Core holds every rule as plain functions over immutable values. Storage and transport belong to the host, which asks core what to load, loads it, lets core decide, and saves what core returns inside its own transaction ([ADR-0018](adr/0018-core-host-contract.md)):

```python
state = State()
while missing := core.needs(command, actor=actor, state=state):
    state = load(missing, into=state)  # the host's I/O
result = core.commit(command, state, actor=actor)  # CommitResult, or raises a Rejection
save(result)  # entities and events, in one transaction
```

- `needs` returns the ids of the artifacts, proposals, threads, runs and messages a command depends on. Some commands only know their full needs once their first entities are loaded (accepting a proposal needs the proposal before it knows which artifact), so hosts loop until nothing is missing.
- `commit` decides a command. For artifact changes it applies the type's write policy, checks the base version, applies the patch, and validates the result against the type. It returns a `CommitResult`: the outcome (`Applied`, `Proposed`, `Resolved` or `Recorded`), the entities to save, the revisions to append, and the events to log. Accepting or rejecting a proposal is the `RespondToProposal` command; an accepted change is rebased onto the artifact's current version, with the person's own changes layered on top.
- `record` decides a fact about an agent run (`RunStarted`, `ToolCalled`, `ToolReturned`, `RunPaused`, `RunEnded`) or an application `AppEvent`. Only the thread's own agent, or the system, may record facts about its runs.
- `change_notes` turns a slice of the log into short, attributed notes for a viewer. It keeps changes by other participants to the artifacts the viewer follows (and artifacts created in the viewer's thread), proposals others made on them, and decisions on the viewer's own proposals; several changes to one artifact become one note. Asked with `notices=True`, it also keeps the notices others posted in the viewer's thread.
- `resume` decides where a reconnecting client's replay starts, and whether it must reset because it has seen events the log does not have.

Commands carry the ids of everything they create, including the proposal id to use if a write policy turns the change into a proposal. The same command against the same state therefore always yields the same result. Ids are plain strings; aliases such as `ArtifactId` document intent.

Rejections are exceptions with a stable `code` and typed details: `VersionConflict` (`base`, `head`), `ValidationFailed` (Pydantic's `errors`), `PatchFailed`, `NotFound` (`entity`, `id`), `Forbidden`, `InvalidState`, and `UnsupportedProtocol`. Their `payload()` is what the protocol sends to clients.

Because core is pure, its behaviour is pinned by a **conformance suite** of JSON fixtures in `tests/conformance/cases/`: given an actor, the entities that exist and a command, expect these events and entities or this rejection. The fixtures are the language-neutral specification. Any future port of core, or a hot path rewritten as a native extension, must pass them.

Core events form a **closed** discriminated union (`KnownEvent`), so pyright checks `match event:` blocks ending in `assert_never` for exhaustiveness. Applications extend the log through one **open** family, `AppEvent`. An event type from a newer protocol version validates as `UnknownEvent` rather than failing, and round-trips unchanged. This mirrors how pydantic-ai separates its own events from application `CustomEvent`s.

### Defining an artifact type

```python
from typing import ClassVar, Literal, Self

from pydantic import BaseModel

from artifactr import Artifact, MarkdownArtifact, WritePolicy, new_id


class Task(BaseModel):
    title: str
    status: Literal["todo", "doing", "done"] = "todo"


class Plan(Artifact):  # registered as "plan"
    write_policy: ClassVar[WritePolicy] = "propose"

    goal: str = ""
    tasks: dict[str, Task] = {}  # keyed by id, so patch paths stay stable

    def add_task(self, title: str) -> str:
        task_id = new_id("task")
        self.tasks[task_id] = Task(title=title)
        return task_id

    def render_for_agent(self) -> str:
        lines = [f"Goal: {self.goal}"]
        lines += [f"- [{t.status}] {t.title} ({tid})" for tid, t in self.tasks.items()]
        return "\n".join(lines)

    def describe_change(self, before: Self) -> str | None:
        done = [
            t.title
            for tid, t in self.tasks.items()
            if t.status == "done" and tid in before.tasks and before.tasks[tid].status != "done"
        ]
        return f"completed {', '.join(done)}" if done else None


class Doc(MarkdownArtifact):  # registered as "doc"; edited with anchored text replacements
    pass
```

Registration happens in `__pydantic_init_subclass__`, Pydantic's hook that runs after the model's fields are built. The type name is derived from the class name in snake case and can be overridden with `class Plan(Artifact, name="...")`, the same convention pydantic-ai uses for `CustomEvent`. Intermediate base classes pass `abstract=True`. `describe_change(before)` is an optional hook that summarizes a change in the type's own words; without it, the summary is generated from the patch.

The library defines the patch kinds:

- **JSON Patch** (RFC 6902) for `Artifact` subclasses. `Versioned[T].edit(fn)` copies the data, lets `fn` mutate the copy, and diffs the result into a patch against the current version.
- **Anchored text edits** for any text field, such as a `MarkdownArtifact`'s `text`. Each edit replaces an exact string that must occur exactly once, the edit form language models perform most reliably. An empty anchor writes into an empty field.

Agents do not write raw JSON Patch. They get domain tools from the application (`add_task`, `set_status`) or the generic text-edit tool for documents, and those tools produce patches.

```python
plan = await ws.get(Plan, plan_id)  # Versioned[Plan]
outcome = await ws.commit(plan.edit(lambda p: p.add_task("Ship v1")))
```

## Data model

```mermaid
erDiagram
    TENANT ||--o{ WORKSPACE : owns
    WORKSPACE ||--o{ ARTIFACT : contains
    WORKSPACE ||--o{ THREAD : contains
    WORKSPACE ||--o{ EVENT : "log ordered by seq"
    ARTIFACT ||--o{ REVISION : "append-only"
    ARTIFACT ||--o{ PROPOSAL : "suggested changes"
    THREAD }o--o{ ARTIFACT : "focuses on"
    THREAD ||--o{ RUN : "one active at a time"
```

- **Artifacts belong to the workspace**, not to a chat, so several chats and people can work on the same plan. A thread lists the artifacts it is focused on.
- **Revisions are append-only.** Every committed change writes a revision with its version, patch, resulting data and actor. Reverting writes a new revision; versions never go backwards. Only maintenance forgets one: a diagram's old revisions are thinned, never its first, its current or an accepted proposal's, so a version can be missing ([ADR-0094](adr/0094-diagrams-revisions-thinned-to-one-an-actor-every-ten-minutes.md)).
- **One event log per workspace**, with a single gap-free `seq`. Events carry an optional `thread_id` and `run_id`, and subscribers filter on them.
- **Proposals** are durable objects that wrap the command they would execute (create, edit or archive), with its base version, the proposer and a rationale.
- **Messages are events, not entities** ([ADR-0037](adr/0037-feedback-targets-and-evaluators.md)). Each workspace also records the message ids it has used, so core can refuse a message id that is already used without reading the log ([ADR-0045](adr/0045-a-message-id-is-used-once.md)).
- **Model history** (pydantic-ai `ModelMessage`s, serialized with `ModelMessagesTypeAdapter`) is stored per thread next to the log, not reconstructed from it.
- **Trace links.** A run records the OpenTelemetry trace id of each attempt (`Run.trace_ids`, from the `trace_id` of each `run_started`), since a run that pauses and resumes runs once per attempt. A revision records the trace it was committed in (`Revision.trace_id`), stamped by the workspace, and an envelope the W3C trace context of the span it was committed in (`traceparent`, as on reflexr's envelopes). They let feedback on a turn or an artifact version find the trace it is about, and what an event causes elsewhere link back to it. All are stored in JSON, so they need no schema change ([ADR-0033](adr/0033-trace-links-on-runs-and-revisions.md)).
- **Dated revisions.** A revision records when it was committed (`Revision.at`): the `ts` of the events committed with it, stamped by the storage as it saves them (`dated`, beside `seal`). Like the trace links it is stored in the revision's JSON, so a revision saved before it has none ([portalr ADR-0054](../portalr/adr/0054-readable-revisions.md)).

## The write path

Every change, whether from the built-in agent, a person in a UI, an external agent over MCP, or a script, goes through one path.

```mermaid
sequenceDiagram
    participant A as Actor (agent tool, REST, WebSocket, MCP)
    participant W as Workspace
    participant C as core
    participant S as Storage (host transaction)
    participant L as Subscribers
    A->>W: commit(command)
    W->>W: authorize, then the application's check of its type
    W->>S: begin, load current state
    W->>C: commit(command, current, actor)
    alt accepted
        C-->>W: revisions and events
        W->>S: save revisions, assign seq, append events, commit
        W-->>A: Applied or Proposed
        S-->>L: new envelopes (subscribe after_seq)
    else rejected
        C-->>W: raises VersionConflict, ValidationFailed, ...
        W->>S: rollback
        W-->>A: raises the rejection
    end
```

`Workspace.commit` returns the command's outcome with the `seq` of its last event: `Applied(artifact_id, version)` when a change was written, `Proposed(proposal_id)` when the artifact type's write policy turned it into a proposal, `Resolved(proposal_id, decision, version)` for an answered proposal, and `Recorded()` for everything else. Run lifecycle facts (a run started, a tool was called) are recorded through `Workspace.record`, which calls `core.record` under the same transaction and sequencing. Nothing else writes to storage.

As a result:

- No surface has its own copy of accept, merge or validation logic.
- A person's edit is as visible to the agent as the agent's edit is to the person.
- The host's transaction can include its own tables, because core never touches storage.

## The agent

artifactr plugs into pydantic-ai as one **capability**, `ArtifactWorkspace` ([ADR-0006](adr/0006-agent-integration-as-pydantic-ai-capability.md)). A turn is an ordinary `agent.run(...)`, and the capability composes with any others the application uses. A `Runner` drives runs in threads for the surfaces ([ADR-0020](adr/0020-running-agents-in-threads.md)), and `Runner.aclose()` stops them as the application shuts down, before its storage closes ([ADR-0047](adr/0047-cancel-safe-storage.md)).

```python
agent = Agent(
    "anthropic:claude-sonnet-5-5",
    deps_type=Session[AppDeps],
    toolsets=[plan_tools],  # the application's own tools
    capabilities=[ArtifactWorkspace(types=[Doc, Plan])],
)
runner = Runner(agent, app=AppDeps(...))

handle = await runner.send(workspace, thread_id, "Draft a launch plan")
```

| Capability hook | What `ArtifactWorkspace` does |
|---|---|
| `get_toolset` | The generic tools: `list_artifacts`, `read_artifact`, `create_artifact`, `edit_text` (which can also propose), `archive_artifact`, and optionally `ask_user`. Their definitions never change, so the prompt cache stays warm. Application toolsets are registered on the agent itself ([ADR-0017](adr/0017-application-toolsets-and-capability-events.md)). |
| `get_instructions` | An introduction and the kinds of artifact the agent can create: the same in every request. |
| `before_model_request` | Reads the artifacts the thread follows, its mode and the agent's proposals awaiting review from storage, and adds what the request's messages don't show yet as a message, saved with the thread's: an artifact whole, then the lines that changed. So each request starts with the whole of the one before it, which is what a prompt cache keeps ([ADR-0109](adr/0109-each-request-starts-with-the-whole-of-the-last-one.md)). First it leaves out of the request what names an artifact hidden from whom the run acts for: what the agent was told of it, and each earlier call about it with its result ([ADR-0062](adr/0062-restricted-items-left-out-of-every-read.md)). Then it applies the thread's compaction, if it has one: one message at the start replaces the turns its summary covers and names, to whoever may see them, the artifacts it leaves out ([ADR-0112](adr/0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md)), and `cleared` replaces each old tool result with one line and drops the artifact pieces told under an earlier compaction, so the capability shows those artifacts whole again, once. The saved history stays whole ([ADR-0110](adr/0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md)). |
| `wrap_run` | Records `run_started`, then briefs the agent: change notes since the thread's last-seen `seq` are enqueued before the first request. Watches the log for the run's duration (see below). When the run ends, records the agent's reply as `message_posted`, then `run_paused` with the deferred requests or `run_ended` with usage, storing the run's new `ModelMessage`s in the same transaction. A cancelled run is recorded as `stopped`, and one that raised as `failed`, with the `reason` of a `RunFailure` ([ADR-0042](adr/0042-typed-run-failures.md)). |
| `before_tool_execute`, `wrap_tool_execute`, `after_tool_execute` | Record every tool call and its result, the application's tools included, as `tool_called` and `tool_returned`: `ok`, `retry` (a rejection, or the tool's own `ModelRetry`) or `error` (`ToolFailed`, or an exception that fails the run). `wrap_tool_execute` also notes in the session each approval lattice's enforcer asked, by its id, for the `Runner` to withdraw if the run ends before it pauses ([ADR-0102](adr/0102-an-approval-a-run-asked-is-withdrawn-when-the-run-ends-before-it-pauses-on-it.md)). |
| `get_toolset` (once compacted) | `search_conversation`, `read_conversation` and `read_summaries`, offered from the first turn that starts after the chat's first compaction, and from then on: the decision is made as a run segment starts, so the tools never change within a chat's later requests ([ADR-0121](adr/0121-what-was-said-in-a-chat-is-kept-as-rows-searched-by-its-words-and-the-agent-looks-it-up-once-compacted.md)). They read the agent's own chat, under what its person may see, and what they return says it is a record and no instruction. |
| `on_tool_execute_error` | Turns any `Rejection` into `ModelRetry` with the rejection's message (for a `VersionConflict`, adding "read the artifact again"), so tools never catch rejections themselves. Other exceptions are recorded and fail the run. |

Tools are plain pydantic-ai tools over `RunContext[Session]`:

```python
plan_tools = FunctionToolset[Session[AppDeps]]()


@plan_tools.tool
async def add_task(ctx: RunContext[Session[AppDeps]], plan_id: str, title: str) -> str:
    """Add a task to a plan."""
    plan = await ctx.deps.workspace.get(Plan, plan_id)
    match await ctx.deps.workspace.commit(plan.edit(lambda p: p.add_task(title))):
        case Applied(version=version):
            return f"Added. The plan is now at version {version}."
        case Proposed(proposal_id=proposal_id):
            return f"Proposed adding the task ({proposal_id}); the user will review it."
```

`ctx.deps.workspace` acts as the agent (an `AgentActor` for this thread and run), so everything a tool commits is attributed to it. Reading, creating or editing an artifact through the generic tools also adds it to the thread's focus, so the agent hears about later changes to it.

Application tools emit ephemeral progress with `ctx.emit(...)`. `ArtifactDraft(kind=..., snapshot=...)` is a ready-made `CustomEvent` for a draft of an artifact being generated; other `CustomEvent`s reach live channels as `app_live` frames. Neither ever reaches the log.

### Change notes and steering

- When a run starts, the agent receives the notes it has missed, such as *"Alice changed plan_1 (plan, v7 → v8): completed Ship v1"*. They cover only the artifacts the thread follows (plus artifacts created in the thread), exclude the agent's own changes, and are delivered as a user-prompt part wrapped in `<workspace-changes>` tags, so they are stored in history with the rest of the conversation.
- The last-seen point is the `seq` at which the thread's history was last saved, so nothing is reported twice and nothing is skipped.
- While a run is in progress, a watcher subscribes to the log. Others' changes to followed artifacts are delivered the same way, and a new message in the thread is delivered as-is: a person can steer a long run without stopping it. Both use `ctx.enqueue(priority="asap")`, so they reach the model at its next request.
- A run acts for whoever's message or answer started it, `AgentActor.on_behalf_of`, so every check of its writes sees the person, and a turn takes messages from one author ([ADR-0057](adr/0057-a-turn-acts-for-one-author.md)). The watcher stops, before marking it delivered, at the first message from someone the run does not act for, so the run's hand-over starts the next turn with it. A resumed run acts for whoever answered it last, and takes the messages waiting for it only up to the first from someone else. An answer to an approval lattice's enforcer asked doesn't count: it decides a call, so the run goes on for whom it asked ([ADR-0107](adr/0107-a-run-resumed-on-an-enforcers-approval-goes-on-for-whom-it-asked.md)).
- The log decides what each turn carries out ([ADR-0055](adr/0055-turns-from-the-log.md)). A thread's messages are taken in order, each by one turn: as a run's prompt, as a paused run's reply, or through the watcher of the run that holds the thread. Each thread keeps how far messages were asked for and how far turns have taken them, as two storage cursors. Whoever holds the thread starts the next turn with the oldest message not taken, and a run that ends hands its thread over, so a message sent as a run ends is taken by the next turn. A message committed without the runner starts no turn, but the next turn takes it, and `Runner.ask(workspace, thread_id)` asks for that turn ([ADR-0064](adr/0064-asking-for-a-threads-next-turn.md)).
- A notice, a message of kind `notice`, is for people: it starts, steers and answers no run, and clients can show it apart from the conversation. The agent is told of notices only if the application asks, with `ArtifactWorkspace(notices=True)`: they then arrive as notes, when a run starts and while it runs ([ADR-0051](adr/0051-notices.md)).

### Proposals and pausing

- Each artifact type declares a `write_policy`: `"direct"` or `"propose"`. A thread can be switched into suggest mode, which forces proposals for every type. With `Workspaces(direct_writes=...)`, the workspace's `agent-writes:direct` setting replaces the policy as the kinds that apply in Auto, and `commit` takes that set as `direct`. `edit_text(..., propose=True)` proposes explicitly.
- Proposals do not block the run. The agent keeps working; the person accepts, rejects or edits the proposal whenever and from any surface; the outcome reaches the agent as a change note. When a proposal is accepted with edits, the note includes the person's changes.
- Blocking points use pydantic-ai's deferred tools: `ask_user` (or any tool raising `CallDeferred`) asks questions, with options whose answers core holds to them ([ADR-0083](adr/0083-ask-user-asks-questions-with-options.md)), and tools declared `requires_approval=True` need approval. The agent's `output_type` must include `DeferredToolRequests`. The run ends with `DeferredToolRequests`, recorded as `run_paused` with its history. Answers arrive as `answer_deferred` commands from any surface, and each `deferred_answered` names the tool whose call it answers; an application's check may refuse an answer ([ADR-0073](adr/0073-checks-that-refuse-a-command-before-it-commits.md)). Once every request is answered, `Runner.resume` continues the run under the same `run_id` with `deferred_tool_results`. The pause survives restarts because nothing waits in memory.
- A chat message sent while a run is paused is the reply: it answers the pending questions and declines pending approvals with the message as the reason, and the run resumes. The conversation history therefore never ends in an unanswered tool call. A form, and an approval lattice's enforcer asked, are answered only by their own answer: the message waits, untaken, and reaches the run as it resumes.
- **An approval lattice's enforcer asked** (lattice RFC-0011) is answered in the application's store of approvals, which the `Runner` is given as `approvals` ([ADR-0101](adr/0101-a-run-paused-on-an-enforcers-approval-names-it-and-is-answered-in-its-store.md)).
  - The request names it: `DeferredRequest.approval`, read from the call's metadata as lattice-core's agents bridge raises it. As the run resumes, the call gets the id back as its metadata, so the enforcer lets it through on that approval alone.
  - The request says what the thread had read: `DeferredRequest.read`, a tuple of `ReadCause` (the capability or event, and when; never content or hosts), read from the metadata's `READ` key, which the bridge sets from the causes the enforcer gave the approval's own `read`. It is empty for a clean thread and in events stored before, and is what the card in the thread lists above the call's arguments ([ADR-0111](adr/0111-a-paused-approvals-request-carries-what-the-thread-had-read.md)).
  - `Runner.answer` asks `artifactr:answer_deferred`, then answers the store as the person sending it, bound to the request's arguments by their digest, on `surface` (`portalr`), and then commits the answer. The store's refusal is the answer's: `Forbidden` for one who may not answer, `InvalidState` for one settled already, which the thread then takes. Only a person answers one.
  - The `Runner` follows each approval a paused run waits on through the store's `watch`, from when a run of its process pauses and for every paused run at `recover`. One answered anywhere else, as on portalr's approval page, or that expires or is withdrawn, is committed in the thread as the person who answered, or else the person it was asked for. Then the run resumes, for whom it asked.
  - A run that is stopped, or fails, after the enforcer asked an approval and before it paused on it withdraws the approval, since no run will make the call: its session notes each approval asked as the bridge raises it, and the `Runner` withdraws them as the run ends, `its run was stopped` or `its run failed` ([ADR-0102](adr/0102-an-approval-a-run-asked-is-withdrawn-when-the-run-ends-before-it-pauses-on-it.md)). One settled meanwhile is left as it was settled; one a dead process's run asked expires at its deadline.
- A form, `artifactr.ui`'s `ask_form`, is answered only by its own answer: a reply leaves it open, and the run stays paused. A message posted while only forms are open answers nothing and is not taken, and reaches the run as it resumes, beside the form's values ([ADR-0055](adr/0055-turns-from-the-log.md)'s amendment).

## Feedback

People's reactions and evaluators' verdicts are typed like artifacts ([ADR-0028](adr/0028-typed-feedback-as-events.md), [ADR-0037](adr/0037-feedback-targets-and-evaluators.md)). A feedback type is a Pydantic subclass of `Feedback`, registered by name, that declares the targets it can be given on:

```python
class Helpfulness(Feedback, name="helpfulness", targets={"turn", "thread"}):
    rating: Annotated[int, Field(ge=1, le=5)]
    reason: str | None = None
```

| Target | Identifies | Scope of its `feedback_given` |
|---|---|---|
| `ArtifactTarget(artifact_id, version)` | One version of an artifact | Workspace |
| `ThreadTarget(thread_id)` | A thread: the session | The thread |
| `TurnTarget(run_id)` | The agent's run, across its pauses | The run's thread |
| `MessageTarget(message_id, thread_id, run_id?)` | A message; `run_id` for the agent's, from its `message_posted` | The thread |

Feedback is the `give_feedback` command, so it goes through the one write path and every surface has it. Core checks the type is registered and declares the target's kind, validates the value, and checks the target exists, then records `feedback_given` with the validated value. An evaluator's verdict is an instance of the same types, given by an `EvaluatorActor(name, version)`, which may give feedback and nothing else; people's and evaluators' judgements can then be compared directly. Feedback is counted in `artifactr.feedback` by type, target and kind of actor.

**Scores.** Evaluation backends see feedback as scores, one per field, named `{type}.{field}` and typed by the field: numbers are numeric, `bool` boolean, `Literal` and `Enum` categorical, `str` text ([ADR-0049](adr/0049-scores-on-evalr.md)). The mapping and the ports are evalr's, shared with reflexr and with evalr's evaluators, so a person's scores and an evaluator's match by construction; `artifactr.scores` passes each type's registered name as the `{type}`. `artifactr.scores.FeedbackMirror` follows a workspace's log and records each `feedback_given`'s scores in a `ScoreSink`, attached to a trace or else a session:

| Target | Scored on |
|---|---|
| A turn | The trace of the run's latest attempt |
| A message | The latest trace of the run that posted it, when the target names it; else the thread's session |
| An artifact version | The trace the version was committed in; else the session of the agent that wrote it |
| A thread | The thread's session |

Score ids are derived from the envelope's id in artifactr's own namespace, so mirroring the log again replaces scores rather than adding more. A mirror keeps a named cursor in the workspace, saved after it records a piece of feedback and every 500 other envelopes, and carries on after it when it restarts; mirroring is at least once ([ADR-0046](adr/0046-telemetry-that-composes-across-libraries.md)). A score has no evaluator; where the feedback came from (tenant, workspace, type, target, actor and `seq`) is its `source`, recorded as metadata. `sync_score_configs` creates each type's missing score configs in a `ScoreConfigStore`, through evalr's `sync_score_configs`. `Score`, `ScoreConfig`, `ScoreSink` and `ScoreConfigStore` are evalr's, imported from `evalr.core`, and `evalr.langfuse`'s `LangfuseScoreSink` and `LangfuseScoreConfigStore` adapt Langfuse to the ports. `artifactr.scores` needs evalr, so it is used through the `langfuse` or `evals` extra; the inner layers never import it.

**Evaluation.** With the `[evals]` extra, feedback feeds evalr, the eval kit shared with reflexr ([ADR-0029](adr/0029-evalr-shared-eval-kit.md), [ADR-0044](adr/0044-the-evalr-adapter.md)):

- **Datasets:** `LogFeedbackSource` is evalr's `FeedbackSource` over a workspace's log. Each piece of one feedback type is an example: the feedback is its verdict, and the application builds its input from a `FeedbackContext`, the envelope plus the target's context. A target's context is read as of the target's end (a turn up to its run's last event, a message up to itself, an artifact version up to its change, a thread up to the feedback), with the thread's transcript, the run's events, the artifacts the thread followed then, and for an artifact version its revision. Evaluators' own verdicts are left out unless asked for.
- **Experiments:** `replay_task` is an evalr `Task` that seeds an isolated in-memory workspace with an example's thread (its followed artifacts, then its messages as the agent's history), sends the turn's message to a candidate agent through a `Runner`, and hands the turn's run, events, revisions and reply to an output builder.
- **Online evaluation:** `Runner(evaluators=[...])` takes `TurnEvaluator`s, a port. As each turn ends, inside its span, the `Runner` hands each one the turn, and a failure is recorded on the span, never raised. `OnlineEvaluator` adapts evalr's `OnlineEvaluation`: in the background, sampled and within a budget, it builds the input from the turn's context (with `on="revision"`, from each artifact revision the turn made, sampled and budgeted per revision), has evalr judge it, and gives each verdict as feedback from `EvaluatorActor(name, version)`, so the mirror scores verdicts like people's feedback.
- **End-to-end measures:** `thread_sessions` and `artifact_histories` put the log into evalr's inputs, for drop-off and the rewrite rate. A version is written by whoever wrote its content: an accepted proposal is its proposer's, and one accepted with the reviewer's changes is the proposal and the person's rewrite at once. `TaskCompletion` is evalr's task-completion verdict as a feedback type, and `completion_transcript` builds a judge's input from a thread's transcript and final artifacts.

## The LLM gateway

Agents reach models through a LiteLLM proxy, which owns routing, budgets, rate limits and guardrails ([ADR-0031](adr/0031-litellm-proxy-first.md)). The `[litellm]` extra's `litellm_model` is a pydantic-ai model over the proxy, with default model settings like any other, and its `LiteLLMGateway` capability adds to each request, in `before_model_request`, the tenant, workspace, thread and run as LiteLLM metadata and tags, the thread as the session, the person as the user, the trace id and trace context, the workspace's guardrails from an application policy, and the tenant's virtual key from an application callback ([ADR-0043](adr/0043-the-litellm-adapter.md)). The guardrails that read only tool results (`prompt-injection`) are left out of a request whose every tool result came from an echo tool, `read_app` by default ([ADR-0098](adr/0098-a-mini-apps-html-read-by-its-own-tool-whose-results-skip-prompt-injection.md)). A request a guardrail blocks fails the run with the reason `guardrail_blocked` and is not retried ([ADR-0042](adr/0042-typed-run-failures.md)).

### What a model holds, and how full a thread is

A chat that outgrows its model fails the turn, so lattice knows both sizes ([ADR-0108](adr/0108-what-a-model-holds-and-how-full-a-chat-is.md)). What a model holds is `lattice_core.context`'s `ContextWindow`: the operator's `context` for it, else its `max_input_tokens` in the proxy's `GET /v1/models` (`fetch_windows`, kept by `GatewayWindows`), else unknown, a value of its own that is never guessed. The operator's wins because LiteLLM never asks a local server what it was started with, and may give the model's nominal size. How full a thread is, `GET /v1/workspaces/{id}/threads/{thread}/context?model=`, is `artifactr.core.thread_usage` over the thread's log, newest page first as far as the last run that counted a request: what that request used, as measured, and an estimate of the messages posted since, less what a compaction took out. What people's edits of a summary changed since is kept apart (`changed_tokens`): a compaction leaves a thread's size unknown until its next request is counted, and an edit doesn't ([ADR-0117](adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)). `lattice_core.context.context_fill` sums them and divides by the window the host's `window_of` gives, and says `measured`, `not_measured` (no request yet), `other_model` or `uncounted`: a request answered with 0 input tokens had its usage left out, and where a run's requests were all so, the thread has no size, an older run's count isn't used, and nothing is compacted or refused by an estimate ([ADR-0120](adr/0120-a-request-its-provider-didnt-count-leaves-a-chats-size-unknown-and-the-chat-says-so.md)). The compaction of RFC-0018 asks the same functions.

### How long a chat may get

A chat has three limits: whether it is compacted by itself, at what percent of its maximum, and the most tokens it may use with each model ([ADR-0113](adr/0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md)). A thread keeps its own values (`Thread.settings`, set one at a time by `SetThreadSetting`) and the person who started it (`Thread.started_by`). `artifactr.core.limits_in_effect` decides from plain values: the chat's own, else its starter's, else the workspace's, and never past `ceiling_of`, which is the workspace's and, for a maximum, what the model can read. `artifactr.workspace.Limits`, which the application gives to `Workspaces`, gathers the values from the settings' port and the windows from the host. The `Workspace` asks it as a limit is set, so that one past the ceiling is refused, and in `Workspace.thread_context`, which the context read answers with. A thread's own maximum below what the thread could be compacted to is refused too, by the `Runner`, since only its history says how far that is.

A turn that makes more requests to the model than `turn-requests` allows stops at the limit, with its work kept ([ADR-0119](adr/0119-a-turn-that-reaches-its-limit-of-requests-stops-keeps-its-work-and-says-so.md)): the runner resolves the setting for the person the turn acts for and gives pydantic-ai a `TurnLimits`, whose `check_before_request` raises `TurnRequestsReached`; `wrap_run` captures the run's messages, saves them as the history, and records `run_ended` as `stopped` with the reason `turn_requests` and the `limit`. `RunEnded.kept` says whether a run's messages are in the chat's context, which a completed run's and this stop's are.

A chat that is due compacts by itself as a turn begins ([ADR-0114](adr/0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md)). `artifactr.core.compaction_due` decides from the thread's context whether it has reached its start. The `Runner` gives each new turn's `Session` a `make_room`, which `wrap_run` awaits once `run_started` is on the log and before the first request. There the `Runner` tries clearing alone, then a summary written by the turn's model from what the turn's author may see, and commits what leaves the chat a tenth of its maximum below the start, or frees a tenth where the summary came to nothing. It commits as itself, with `ThreadCompacted.automatic` saying for which run. `authorize` is asked `artifactr:record` for a cut that is `automatic`, as for the turn's other steps, and `artifactr:compact_thread` for any other. Before a model is asked, the last envelope that has grown old is saved under a cursor of its own, `artifactr.runner/<thread>/tried`, so that a crash, a second process or a retried turn doesn't ask again until a tenth more has grown old. An error is logged and the turn goes on.

How a chat is compacted is the choice of whoever is nearest to it, `compact:how` and `compact:keep` ([ADR-0116](adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md)), which `limits_in_effect` answers beside the limits. `artifactr.agent.compaction` makes the two cuts: `Keeps` shares out the room, in tokens, between the turns that stay whole, those of which the words stay, people's own words and the lines, and `parts_of` finds the turns by it. The strategies differ in nothing else. The model is asked message by message for the lines (`artifactr.agent.summary`), and code adds how the replies began that no line quotes. The event and `Thread.compaction` hold all that the start of a request is made from: `view` reads it, and never a setting, so that nothing at the start changes between two compactions.

People correct a summary with `EditSummary` ([ADR-0117](adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)). Each version is a `ThreadCompacted` of its own, whole, that says what `change` it is and what it was `made_from`; `artifactr.core.rules.edited` makes one from another. The change is made to the version as it is saved, since what someone reads of it lacks what is hidden from them: `Workspace.commit` refuses to take out a line that its actor can't read whole. How long the thread is before and after needs its history, so `Runner.edit_summary` works that out, with whether there is room (`takes_more`), and hands both to the commit in the `Cut`. `Compaction.mark` is what the artifacts the thread follows are told under: an edit keeps it, so that they aren't told again.

`UndoCompaction` puts an earlier version back, or the messages whole, which is a version that clears and summarizes nothing (`Compaction.whole`). `Workspace.commit` reads the version from storage as it was saved, by its id and in that thread alone, and `artifactr.core.rules.restored` makes the new one of it, under its own `mark`: what was told of artifacts then holds again, and a request begins as it did. Two things go by where a version comes from. `thread_usage` calls a chat's size unknown while the version in effect comes of a compaction since the last count, and known once that is undone, whichever is longer: a full chat is full again. And the cursors that say when a summary was last asked for carry the last undo's id (`undone_at`), since cursors only move forward and the turns that are back lie behind them. An undo that makes a chat longer is refused while a turn runs, where there would be no room, and where the chat would be compacted by itself before its next turn (`would_compact`).

A message to a full chat is refused before it is posted ([ADR-0115](adr/0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md)). `artifactr.core.full_for` decides from the last request's count, the message and the maximum whether the chat is known to be too full, with room for a reply. `artifactr.agent.full` then works out from the chat's history, with no model, what clearing and the shortest summary could free, and so whether the message is refused and what the refusal offers. The `Runner` asks it at three places, so that they agree: in `send`, which hands `Workspace.commit` the refusal to raise once nothing else refuses the command; as it plans a turn, where a message that no longer fits is passed over with a notice; and as a turn makes room, where a chat that is too full for its message is compacted if that makes it fit, whatever `tried` says. A summary that was needed and came to nothing is kept under a cursor of its own, `artifactr.runner/<thread>/unkept`, for as long as a tenth of the maximum takes to grow old.

### Naming a chat

A chat started with a first line as its title and `stand_in=True` is named by a job beside its first turn ([ADR-0123](adr/0123-a-new-chat-is-named-by-a-small-model-beside-its-first-turn-and-never-over-a-persons-name.md)). `Runner(naming=Naming(model=..., capabilities=[...], model_settings=...))` starts a `ChatNamer` as a message's turn starts (or after its answer, `after_answer=True`, where the naming model is the turn's own), and again when a turn in which a message joined ends; a resumed turn starts none. The job reads only the people's first messages (at most three, 2,000 characters in all, framed as text to name), asks `chat:name` for the chat's starter, checks that the author of the message may use the model as a message that names it would, makes one request with no tools, thinking off, a small output limit and a 20-second deadline over the whole job, saves only an answer that finished, cleans it (`name_from`: a refusal, `NONE`, "Untitled" and a mask are no name), and commits `RenameThread(only_if_standing_in=True)` as the `SystemActor` acting in the chat. The rule that decides whether a name still stands in runs in the commit's transaction, so a person's rename always wins. The agent has no tool, instruction, history or usage of it; its tokens are in the job's own span (`invoke_workflow naming`), the `artifactr.naming.tokens` metric and the gateway's `naming` tag. A failure, a refusal or a deadline logs one warning (the error's type, never its text) and leaves the first line; the job's outcomes are counted by `artifactr.chat.names` (`named`, `unnamed`, `unfinished`, `timeout`, `refused`, `failed`, `kept`, `off`, `skipped`).

## Live output

The event log carries durable domain events only. Token-level output belongs to whoever drives the run ([ADR-0007](adr/0007-caller-owned-live-output.md)). pydantic-ai hands the run's event stream to its caller through `event_stream_handler`, and `forward_live(channel)` sends it to a `LiveChannel` as protocol live frames:

```python
await agent.run(
    prompt,
    deps=Session.start(workspace, thread_id, app=deps),
    message_history=await load_history(workspace, thread_id),
    event_stream_handler=forward_live(channel),  # caller-owned
)
```

The `Runner` does this for every run it starts, sending frames to its `FanoutChannel`, an in-process fan-out keyed by `run_id`. It keeps each active run's frames (bounded), so any connection can `runner.watch(run_id)` mid-run and receive what the run has produced so far, then the rest until it ends; watchers that fall behind lose their oldest frames rather than slowing the run. `NullChannel` drops frames for headless runs.

The run holds a thread claim, not a socket: if the connection that started it drops, the run continues. Losing live frames is harmless, because the durable `message_posted`, `tool_returned` and `artifact_changed` events are authoritative. A client that reconnects mid-run replays the log from its last `seq` and watches the run again if it is still active.

## Tenancy and concurrency

- **Scoped handles.** `await workspaces.open(tenant_id, workspace_id, actor=...)` returns a `Workspace` bound to that tenant, workspace and actor. Nothing below it accepts a raw tenant id, so a query that crosses tenants cannot be written. Postgres row-level security can be layered underneath as defence in depth.
- **Actors are bound to handles.** `ws.acting_in(agent_actor, thread_id)` returns a handle for the agent, and commits through it are attributed to the agent, and checked as it.
- **A handle's reader is apart from its actor.** `ws.reader` says whose private chats and files the handle reads: a person's own, everybody's for a keeper (`Workspaces.keeper`, for the application's own jobs), and otherwise nobody's. `acting_in` keeps it and narrows it to a thread, so an agent will read what is private only in a chat that is as private; `as_actor` drops it for anyone but the person ([ADR-0122](adr/0122-a-handle-says-whose-private-chats-it-reads-apart-from-whom-it-acts-as.md)). Nothing can be made private yet, so it changes nothing that is read.
- **Every method asks `authorize`.** `Workspaces(storage, authorize=, on_open=)` holds the hooks, and each `Workspace` method asks `authorize(tenant_id, workspace_id, actor, access)` before it reads or writes, with its action from `ACTIONS` ([ADR-0056](adr/0056-access-asked-in-every-workspace-method.md)). Opening a workspace asks `artifactr:open`, then calls `on_open`. `Workspaces.list` asks `artifactr:read_workspaces` with no workspace, then `artifactr:open` in each workspace it finds, and lists those allowed without opening them ([ADR-0058](adr/0058-a-tenants-workspaces-listed-by-what-each-actor-may-open.md)). The runner's own work, holding threads and keeping its cursors, asks as `SystemActor(name="runner")`. `tests/test_access.py`, the permission matrix, lists every method and surface with what it asks. A command may ask another command's action: `edit_summary` asks `compact_thread`'s, and `rename_thread` asks `post_message`'s, so that whoever may write in a thread may rename it and a reader who may only read it may not.
- **Every read leaves out what `hidden` hides.** `Workspaces(hidden=, hidden_refresh=)` holds a second hook, which returns the threads and artifacts an actor may not see; a hidden item is `NotFound`, listings and the log leave it out, and an open subscription asks again every `hidden_refresh`. A call, its result and a call waiting for approval that name a hidden artifact lose their text in the log, and a turn isn't sent them ([ADR-0062](adr/0062-restricted-items-left-out-of-every-read.md)). `tests/workspace/test_hidden.py` lists every method with what it hides.
- **A stream asks again who may read it.** About every 30 seconds, spread (`stream_recheck`), the stream resolves who is asking from the same connection, opens the workspace and reads the log's head and each chat the client follows; a right that is gone ends it with `4401` or `4403` after what waits in the outbox is dropped, a read that failed three times in a row with `1013`, and the portal asks for a fresh token on `4401` before it shows anything ([ADR-0126](adr/0126-a-stream-asks-again-who-may-read-it.md)). `tests/fastapi/test_rights.py`.
- **A gate refuses what an integration switched off governs.** `Workspaces(gate=)` holds a third hook, asked by `commit` once what a command names and implies passes `hidden`, and before `authorize` hears it, with what the command changes; it refuses with `NotEnabled`, so a hidden item stays missing and "off" says nothing of grants. `integration_gate(integrations, key_of)` builds one on lattice-core's `Integrations` port, from the integration that governs each artifact's kind and data ([ADR-0081](adr/0081-a-gate-before-access-integrations-switched-off-answer-not-enabled.md)). Reads and facts are never gated.
- **Type allowlist.** `Workspaces(storage, types=[Doc, Plan])` rejects creating any other artifact type, even one registered elsewhere in the process.
- **The application checks what a command carries.** `Workspaces(checks=)` maps a command's `type` to an async `Check(workspace, command)`, which `commit` calls once `authorize` allows the command and before its transaction, with the committing handle, so it reads as the command's actor ([ADR-0073](adr/0073-checks-that-refuse-a-command-before-it-commits.md)). It refuses with a `Rejection`, such as `ValidationFailed` with a field's errors; a `propose_change` is checked under its own type, and facts are not checked. A check holds nothing, so what it read may change before the command commits. `artifactr.ui`'s checks hold forms to their schemas this way ([Forms and dashboards](#forms-and-dashboards)) ([lattice RFC-0005](../rfcs/0005-forms-dashboards-and-mini-apps.md)).
- **Optimistic concurrency.** Every edit names the version it was based on. A stale edit is rejected with the changes made since, so the agent retries against fresh state and a UI can rebase or ask the person.
- **One active run per thread**, enforced by `Workspace.claim_thread`: a storage lease with a time-to-live, renewed while held, that works across replicas and lapses if its holder dies. Concurrency happens across threads. A message sent during a run steers it instead of queueing, and one sent as the run ends is taken by the turn the run hands the thread over to. Each claim has a holder of its own.
- **A run whose process died, or whose claim lapsed,** is recorded as failed, with the reason `abandoned`, when the `Runner` next claims its thread. A run still going is cancelled when its claim lapses ([ADR-0020](adr/0020-running-agents-in-threads.md), [the agent guide](guides/agent.md#running-the-agent)).
- **What a dead holder was asked is taken.** A claimant refused as busy looks at the thread again a `claim_ttl` later (`look_again_after`), until what was asked is taken, and `Runner.recover(workspace)`, given a keeper's handle, sweeps a workspace's threads as an application starts ([ADR-0070](adr/0070-a-runner-looks-again-for-what-a-dead-holder-was-asked.md)). Steering the dead run was given is given again: it is delivered at least once ([ADR-0055](adr/0055-turns-from-the-log.md)).
- **Sequencing.** `seq` is assigned inside the commit transaction, which holds its workspace's lock from the moment it begins (in SQL, the workspace row, locked `FOR UPDATE`). The lock's holder advances the workspace's `head_seq`, giving a gap-free total order per workspace. This serializes commits within one workspace; tokens are not in the log, so commit volume stays modest.

## Surfaces

Every surface is a thin adapter: it authenticates, opens the workspace for the client, turns its input into commands, and hands each to `Runner.execute(workspace, command, command_id=...)`, which returns its `command_result` ([ADR-0048](adr/0048-surfaces-over-the-runner.md)). Messages therefore start, steer or answer runs the same way everywhere, and `CompactThread` is worked out there too: the runner reads the saved history, which core and the workspace don't, and hands the cut to `Workspace.commit(command, cut=)` ([ADR-0110](adr/0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md)), and every other command, notices included, is a plain `Workspace.commit`. Authentication and authorization are the host's: the router takes `resolve_actor` and the MCP server `resolve`. Neither takes an `authorize` hook: the `Workspaces` they are given holds it, and every `Workspace` method asks it, so a surface cannot reach storage unasked ([ADR-0056](adr/0056-access-asked-in-every-workspace-method.md)). The MCP server asks `artifactr:read_artifacts` itself for each artifact a subscription names, as a read of it is asked, and the runner asks `artifactr:stop_run` before it stops a run, and `artifactr:use_model`, as a turn's agent acting for its author, before it answers with the model a message names ([ADR-0097](adr/0097-a-message-chooses-the-model-of-the-turn-it-starts.md)).

| Surface | Package | Role |
|---|---|---|
| WebSocket | `artifactr.fastapi` | The thread protocol ([`protocol.md`](protocol.md)): `hello` and `welcome`, replay from a `seq` (or none, from the head of the log) then live events on one subscription, command frames and results, and live frames for runs in followed threads or on request. |
| REST | `artifactr.fastapi` | The same command frames at `POST .../commands`, and reads of artifacts, revisions, the log (a window of it, for some threads, from its start or its end), threads, proposals and runs. |
| MCP | `artifactr.mcp` | External agents join as `ExternalAgentActor`s: artifacts are resources at `artifactr://{tenant}/{workspace}/artifacts/{id}`, commands are tools that take an optional `command_id`, REST's reads (artifacts, revisions, the log, threads, proposals and runs) are tools too, and artifact changes become resource-updated notifications on the server's `SubscriptionBus`. |

Each REST operation, native files' and diagrams' too, says in the document's `x-lattice-command` the command it calls, the member of its body that carries command frames, or why it calls none: native files' upload and check-out, whose commands come in 0.3.x (#924), and the stream's own subscriptions, `watch_run`, `watch_artifact` and `unwatch_artifact`, which `POST .../commands` refuses. lattice's parity test holds them to the catalogs (lattice [ADR-0042](../adr/0042-parity-every-operation-names-its-command-and-one-test-holds-the-catalogs-to-grantr.md)).

```python
app = FastAPI(lifespan=lifespan)
app.include_router(artifactr_router(workspaces, runner, resolve_actor=resolve_actor), prefix="/v1")

mcp = ArtifactrMcp(workspaces, runner, resolve=resolve_client)
app.mount(
    "/mcp", mcp.http_app(streamable_http_path="/")
)  # run mcp.lifespan() in the app's lifespan
```

The WebSocket session reads with a single task and runs each command as its own task, so a `stop_run` is never stuck behind a slow command. All outgoing frames pass through one bounded outbox and one writer; a client too slow to keep up is disconnected (close code 4429) rather than holding events back, and resumes by `seq` when it reconnects. Only events, results and errors overflow the outbox; a run's live frames wait (for 30 seconds at most) for room outside its last tenth, so a replay burst of a run's buffer never crowds them out. `Runner.execute` remembers each command's result in a `CommandResults` port, keyed by tenant, workspace, sender and `command_id`, so a retried command returns its original result on every surface; an MCP tool call without a `command_id` gets a new one. The default adapter, `InMemoryCommandResults`, keeps the 10,000 most recent per process. Beyond that memory, core refuses a create or message whose id is already used, as `invalid_state` ([ADR-0045](adr/0045-a-message-id-is-used-once.md)).

The protocol's frames are Pydantic models in `artifactr.core.protocol`. `schemas/artifactr.v1.json` is generated from them (`moon run artifactr:schema`) for clients to generate types from, and a test fails if it drifts.

pydantic-ai's AG-UI and Vercel AI adapters may be added later as compatibility surfaces for simple frontends. They are request-scoped with client-supplied state, so they sit beside the thread protocol rather than replacing it.

## Capabilities

`artifactr.capabilities.ArtifactrProvider` offers the agent's artifact tools to lattice-core's capability registry, for callers outside artifactr's own threads: another library's agent, a code session or a person's outside client ([ADR-0099](adr/0099-artifactrs-tools-as-capabilities-called-through-the-enforcer-whose-policy-asks-approval.md), [lattice RFC-0011](../rfcs/0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md)). It offers six `command` capabilities: `artifactr.list_artifacts` and `artifactr.read_artifact` (tier `read`), and `artifactr.create_artifact`, `artifactr.edit_text`, `artifactr.propose_text` and `artifactr.archive_artifact` (tier `write`), each gated by the workspace action its command asks.

- **Every call comes through lattice-core's `Enforcer`,** which checks the gate, the tier, the limits, taint and approval, and audits the call, before the provider hears of it.
- **The provider opens the call's workspace as the call's actor** (`actor_for`). That's the outside client's `ExternalAgentActor`, for the person; a person's own `UserActor`; or an `ExternalAgentActor` for an agent's run (`agent:<agent>`) or a code session (`session:<id>`). It commits as the agent's tools do, in no thread, so the workspace's `authorize`, gate and checks hear each command again. A capability call is a tool call, like the agent's own, not a surface's command: it doesn't go through `Runner.execute`, and the enforcer's audit, not a `command_id`, records it.
- **No capability declares an approval.** The application's `ApprovalPolicy` decides at the enforcer's step 6, and a call it defers pauses an agent's run through lattice-core's agents bridge, as `requires_approval` would (RFC-0011's T5).
- **The thread agent keeps its own toolset.** The runner carries an approval's id back as it resumes, and answers and follows the approvals store ([ADR-0101](adr/0101-a-run-paused-on-an-enforcers-approval-names-it-and-is-answered-in-its-store.md)), so an application may offer capabilities to it through the bridge beside it.
- **The thread agent's own tools go through the enforcer where they run** ([lattice ADR-0050](../adr/0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md)). Give the agent lattice-core's `Enforced` capability after `ArtifactWorkspace`, with the names `ARTIFACT_TOOLS` and each other toolset's (`UI_TOOLS`, `DIAGRAM_TOOLS`, `NATIVE_FILE_TOOLS`, and `connected_app_capabilities(server)` for a connected app), and every tool the agent runs is checked, limited, held for taint and approval, and audited as the capability it is named as. The tool still runs as the thread's agent, in its run, so an edit is still attributed to it and is still a proposal where the kind isn't written directly. A tool that is also one of the provider's capabilities, such as `edit_text`, is named as it; one that isn't, such as `ask_user` (tier `read`, nothing read, no one's approval to ask: it asks the thread's own person), is declared beside its toolset (`own_capability`, `ASK_USER`, `SEARCH_CAPABILITIES` for the three tools that look a compacted chat up, `UI_CAPABILITIES`, `DIAGRAM_CAPABILITIES`, `NATIVE_FILE_CAPABILITIES`) for the registry's `OwnTools`. `Enforced(review=connected_app_review(connection, integrations=...))` carries a connected app's own review into the enforcer's approval, so the person is asked once and sees the findings, what the call runs as and the hour's count; arguments the review refuses go back to the model before an approval is asked. A refused call is recorded in the thread as called and returned with the reason, and told to the model. `thread_caller(session, rule=..., client=...)` builds the call's `RunCaller` (an outside client that acts for no one names nobody, as its `client_id` is not known to be a verified principal's: the application passes `client` only with the id grantr authenticated, and the run is then that principal, never the person who approves its own ask), and `thread_taint(recorded)` its starting taint: clean, or the causes the thread's log records for what the model is no longer sent. Taint is read from the thread's messages, so a page read in one turn taints the next, in another `Runner`, and a run resumed after a pause. The reference implementation does this in [`examples/docplan/src/docplan/controls.py`](https://github.com/alexnodeland/lattice/blob/main/examples/docplan/src/docplan/controls.py): the registry offers artifactr's provider and `OwnTools(ASK_USER, *SEARCH_CAPABILITIES, *PLAN_CAPABILITIES)`, docplan's own plan tools are named beside them (`PLAN_TOOLS`, each a `write` that proposes), there is no access control (the permissive gate, `LoggedCalls`, `RefusedApprovals`, `NoLimits`), and its test fails on any tool of the composed agent that has no name.

`artifactr.capabilities.ArtifactrCatalogProvider(workspaces, runner, *, types)` serves the rest of the catalog: every command a client may call, for surfaces such as portr's MCP server ([ADR-0103](adr/0103-artifactrs-catalog-bound-to-its-workspaces-and-runner-every-command-a-client-may-call.md), [lattice RFC-0014](../rfcs/0014-portr-the-command-catalog-and-the-mcp-acp-gateway.md)). It is lattice-core's `Commands` too.

- **It offers each exposed command but native files', 20 of them.** `artifactr.answer_deferred` and `artifactr.set_focus` are portalr's alone, and `artifactr.list_files` and `artifactr.read_file` need the files extra's `NativeFiles`, so it offers none of them.
- **It is a surface:** it carries each write out through `Runner.execute` under a new command id, so a message starts or steers its thread's turn (one with no thread starts a thread first), and stopping a run stops it. A refusal raises `CommandRejected` with the workspace's payload. It opens the call's workspace as `actor_for`'s actor, as `ArtifactrProvider` does.
- **`artifactr.list_workspaces` is tenant-wide** ([lattice ADR-0044](../adr/0044-tenant-wide-commands-called-with-no-workspace-and-checked-on-the-tenant.md)): it lists the tenant's workspaces the actor may open. Every other command called with no workspace is refused.
- **It validates a call with the command's own arguments model** from `artifactr.commands.ARGUMENTS`, and `artifactr.create_artifact` names the application's kinds, as `ArtifactrProvider`'s does.
- **The two providers share six names,** so a registry holds one of them: portr's the catalog provider, an agent's bridge the six tools.

Native files' two commands, `artifactr.list_files` and `artifactr.read_file`, are the files extra's: `artifactr.files.capabilities.NativeFilesProvider(workspaces, files)` serves them, beside the catalog provider, with which it shares no name ([ADR-0104](adr/0104-native-files-commands-a-provider-of-the-files-extras-own.md)). It opens the call's workspace as `actor_for`'s actor, lists the workspace's native files as JSON lines, and reads a file's words as kept, 8,000 characters a page.

## Storage protocols

One protocol, `Storage`, covers everything a workspace persists ([ADR-0019](adr/0019-storage-protocol-and-workspace-handles.md)). Every method but `workspaces` takes a `Scope` (tenant and workspace); `Workspace` handles hold the scope so application code never passes it. `workspaces` lists a tenant's.

```python
class Transaction(Protocol):
    async def load(self, needs: Needs) -> State: ...  # only what the reader reads
    async def save(
        self,
        result: CommitResult,
        *,
        actor: Actor,
        traceparent: str | None = None,
        privately: Privately = NOTHING_PRIVATE,  # nothing in artifactr makes a row private yet
    ) -> list[Envelope]: ...  # assigns seq
    async def append_history(self, thread_id: ThreadId, messages: bytes) -> None: ...
    async def save_cursor(self, name: str, seq: int) -> None: ...  # with the transaction
    async def holds_lease(self, key: str, holder: str) -> bool: ...  # kept until it ends


class Storage(Protocol):  # every method takes `reader: Reader`, keyword-only, with no default
    def transaction(
        self, scope: Scope, *, reader: Reader
    ) -> AbstractAsyncContextManager[Transaction]: ...
    async def workspaces(
        self, tenant_id: TenantId, *, reader: Reader, after: WorkspaceId | None = None, limit: int = 100
    ) -> list[WorkspaceId]: ...
    async def read(
        self,
        scope: Scope,
        *,
        reader: Reader,
        after_seq: int = 0,
        before_seq: int | None = None,
        threads: Collection[ThreadId] | None = None,
        limit: int | None = None,
        last: int | None = None,
    ) -> list[Envelope]: ...
    def subscribe(
        self, scope: Scope, *, reader: Reader, after_seq: int = 0
    ) -> AsyncIterator[Envelope]: ...
    async def acquire_lease(
        self, scope: Scope, key: str, holder: str, ttl: timedelta, *, reader: Reader
    ) -> bool: ...
    # renews only while the lease is still holder's, expired or not; never takes one
    async def renew_lease(
        self, scope: Scope, key: str, holder: str, ttl: timedelta, *, reader: Reader
    ) -> bool: ...
    async def save_cursor(self, scope: Scope, name: str, seq: int, *, reader: Reader) -> None: ...
    # forgets earlier revisions, never the current one; a keeper's (reader.everyone), not a command's
    async def drop_revisions(
        self, scope: Scope, artifact_id: ArtifactId, versions: Collection[int], *, reader: Reader
    ) -> int: ...

    # plus reads: artifact(s), revisions, thread(s), proposal(s), run, head_seq, history, cursor,
    # search and said (what was said in a thread, ADR-0121)
```

- **Transactions serialize per workspace from the moment they begin**, so what a transaction loads cannot change before it saves. Writes are staged and applied atomically when the block exits normally; an exception rolls back entities, log and history together.
- **A tenant's workspaces are those with an event in their logs,** a page at a time, ordered by id ([ADR-0058](adr/0058-a-tenants-workspaces-listed-by-what-each-actor-may-open.md)). Reading a workspace, or keeping its cursors or leases, doesn't list it.
- **Message ids are looked up by key.** `load` says whether each message id in `needs` is used, and `save` records a result's `messages` as used.
- **`read` takes a window of the log** (`after_seq < seq < before_seq`), for some threads by `delivered_to`'s rule, and its first `limit` or last `last` envelopes, oldest first. Storage filters, so a tail read of a long log reads only its tail; `Workspace.read` refuses both `limit` and `last`.
- **`subscribe(after_seq)` replays, then follows live**, on one iterator. Because a subscription starts from a `seq`, there is no gap to manage between history and live events. The WebSocket's replay, MCP notifications, the feedback mirror and a run's watcher follow the log this way; the notes a run starts with are a window `read`.
- **Leases** back `Workspace.claim_thread`: a time-limited, renewed claim that holds across processes and lapses if its holder dies.
- **A cancelled caller leaves no lock or connection behind**; cancellation may be deferred until the current statement ends ([ADR-0047](adr/0047-cancel-safe-storage.md)). Runs, connections and claims are cancelled wherever they are, so every storage keeps this, and the behaviour suite checks it.
- **Cursors** record how far a named consumer of the log has got, such as a feedback mirror. A cursor only moves forward, so a consumer running in several processes cannot move it back ([ADR-0046](adr/0046-telemetry-that-composes-across-libraries.md)).
- **What was said** is a row for each message, notice, tool result and answer to the agent's questions (a person's answer to `ask_user`; `ask_form`'s are not kept), in the transaction that writes the envelope (`artifactr_said`, [ADR-0121](adr/0121-what-was-said-in-a-chat-is-kept-as-rows-searched-by-its-words-and-the-agent-looks-it-up-once-compacted.md)). `search(scope, thread_id, query, ...)` finds a thread's rows by their words, best first, and `said(...)` reads the rows around one; each row is read through its envelope, so what a reader may not see is left out and never counted. PostgreSQL has a generated `tsvector`, SQLite an FTS5 table kept by a trigger; no GIN index, which row-level security would stop PostgreSQL using. A result's row has all the text a tool returned (up to 100,000 characters), not the log's 2,000.
- **History** is opaque bytes (pydantic-ai `ModelMessage`s serialized by the agent layer), appended in the same transaction as the run fact that ends each run segment.
- **A row may be private to a person** ([ADR-0124](adr/0124-storage-keeps-each-private-row-to-its-person-in-its-reads-and-in-a-policy-of-its-own.md)). Every method takes the reader of the handle that asks ([ADR-0122](adr/0122-a-handle-says-whose-private-chats-it-reads-apart-from-whom-it-acts-as.md)), and a read leaves out what is private to anyone else: the thread, its log, history, what was said, runs, and the files and proposals it made. A window counts only what the reader reads, a subscription moves past a private tail, and search neither finds nor ranks a row it can't read. `private_to` is on each of those tables, and `origin_private_to` on the artifacts, revisions, proposals and events a private chat changed in a shared place. A save works every mark out in one pure function (`artifactr.workspace.marks.derive`), so the storages agree, and refuses to write over a row its reader can't read: `AlreadyExists` for an id that is another's private row, `NotFound` for what names one, `ValueError` for marking a row private to anyone but its own reader. What a chat says is the chat's, whatever it names (`marks.EVENT_RULE` has a row for each type of event); a write that names or appends to a row its reader can't read is refused as for one that is missing. On PostgreSQL, with row-level security on, a restrictive policy on each table says the same as a second line. **Nothing makes a row private yet**: no command, setting or API; only the storage's own tests.

Two implementations ship:

- **`InMemoryStorage`** (`artifactr.workspace`), for tests, examples and single-process prototypes. A per-workspace `asyncio.Lock` serializes transactions and an `asyncio.Condition` wakes subscribers. Its clock is injectable, so tests control lease expiry.
- **`SqlStorage`** (`artifactr.sql`), for production: SQLAlchemy 2 async, with the same code on PostgreSQL and SQLite ([ADR-0021](adr/0021-sql-storage.md)). A SQLite engine keeps one connection, so a process's transactions take turns in order.

```python
engine = create_async_engine("postgresql+asyncpg://localhost/app")  # artifactr-ai[postgres]
await migrate(engine)  # the packaged Alembic migrations, up to the latest
workspaces = Workspaces(SqlStorage(engine))
```

`SqlStorage` works like this:

- **Locking.** A transaction creates its workspace's row if the workspace is new, then locks it (`SELECT ... FOR UPDATE`) before it loads anything. `save` assigns `seq` from the row's `head_seq`. PostgreSQL runs at its default `READ COMMITTED` isolation. SQLite has no row locks, so engines from `create_sqlite_engine` begin every transaction with `BEGIN IMMEDIATE`, which takes the database's write lock instead.
- **Tables.** Every primary key starts with the tenant and the workspace, and every table name with `artifactr_`. Entities are stored as the JSON of their Pydantic models, beside the columns that reads filter on (kind, archived, status, thread, and each event's type and thread). Lists come back oldest first, by a creation position counted on the workspace row. `artifactr_messages` holds the message ids used in each workspace, so checking an id is one key lookup.
- **Subscriptions** read the log a page at a time. Once caught up, they wait for a commit through the same `SqlStorage`, which wakes them at once, or poll every `poll_interval` (0.5 s by default) for commits from other processes. `Workspace.subscribe` reads untraced, so polls make no traces.
- **Leases** are rows, taken with a conditional update or an insert, so two processes racing for a lease cannot both win.
- **Cancellation** waits for the statement in flight. Every database call is awaited to its end, and a cancellation that came meanwhile is raised after it, since SQLAlchemy takes a statement cancelled part-way for a lost connection. A transaction cancelled before it commits rolls back.
- **Migrations** ship in the package and record their version in `artifactr_alembic_version`, apart from the application's own. `migrate(engine)` upgrades a database; `create_schema(engine)` creates the tables without migrations, for tests and prototypes. A test checks that the migrations build exactly the models' schema.

The workspace behaviour suite in `tests/workspace/` runs against every implementation: in memory, on SQLite, and on PostgreSQL.

## Observability

artifactr is traced and measured through the OpenTelemetry API only, under the instrumentation scope `artifactr` at the package version ([ADR-0027](adr/0027-opentelemetry-observability-with-langfuse.md)). It never configures the SDK, never calls `Agent.instrument_all()`, and never creates a backend client; with no SDK configured, recording is a no-op. `Workspaces`, `Runner` and `artifactr_router` take an optional `tracer_provider` and `meter_provider`, defaulting to the global ones. The [observability guide](guides/observability.md) shows how an application turns it on.

### Spans

| Span | Name | Key attributes |
|---|---|---|
| A turn: the `Runner` handling a message, or answers that resume a run | `invoke_workflow turn`, a new trace linked to the span that started it, and from an empty context, so it carries nothing its caller propagated ([ADR-0035](adr/0035-a-turn-is-its-own-trace.md), [ADR-0059](adr/0059-a-turn-starts-from-an-empty-context.md)) | `gen_ai.operation.name=invoke_workflow`, `gen_ai.workflow.name=turn`, `artifactr.turn.trigger`, `artifactr.turn.outcome`, `langfuse.observation.type=chain` |
| A command committed through `Workspace.commit` | `artifactr.commit {type}` | `artifactr.command.type`, `artifactr.outcome`, `artifactr.rejection`, and what the command is about: `artifactr.artifact.id`, `artifactr.artifact.version`, `artifactr.proposal.id`, `artifactr.patch.kind`, `artifactr.patch.size` |
| The agent run inside a turn | pydantic-ai's `invoke_agent` | artifactr's attribution, added by the capability's `wrap_run` |
| A tool call | pydantic-ai's `execute_tool` | artifactr's attribution, and `artifactr.artifact.id` when the tool is about one artifact |
| A WebSocket connection | `artifactr.stream` | `artifactr.stream.close_code` |
| A REST request | FastAPI's own, when the application instruments FastAPI | artifactr's attribution |
| An MCP request | The MCP SDK's own | artifactr's attribution |

Every span artifactr owns or wraps is attributed: `artifactr.tenant.id`, `artifactr.workspace.id` and `artifactr.actor.kind`; with a thread, `session.id`, `gen_ai.conversation.id` and `artifactr.thread.id` set to the thread id, which is the session; with a run, `artifactr.run.id`; and for a person, `user.id`. The `Runner` passes the thread as pydantic-ai's `conversation_id`, and never passes artifactr's run id as pydantic-ai's `run_id`: an artifactr run spans pauses, and each attempt is a separate pydantic-ai run. artifactr's own spans carry ids, kinds, versions and counts, never content; prompts and messages are on pydantic-ai's spans when its `include_content` is on.

Each attempt's trace id is recorded with `run_started`, each revision records the trace it was committed in, and each envelope the W3C trace context (`traceparent`) of the span that committed it, from `current_traceparent()` ([ADR-0033](adr/0033-trace-links-on-runs-and-revisions.md)).

### Metrics

The metric registry, `artifactr.telemetry.metrics`, declares every metric with its instrument, unit, description and allowed attributes. artifactr records only declared attributes. Commands are counted by `Workspace.commit`, turns by the `Runner`, connections by the stream, and everything else from the events each commit or fact appends, so every surface is counted the same way.

| Metric | Instrument | Attributes, besides tenant and workspace |
|---|---|---|
| `artifactr.commands` | counter | `artifactr.command.type`, `artifactr.outcome`, `artifactr.rejection`, `artifactr.actor.kind` |
| `artifactr.commit.duration` | histogram, s | `artifactr.command.type`, `artifactr.outcome` |
| `artifactr.turns`, `artifactr.turn.duration` | counter; histogram, s | `artifactr.turn.trigger`, `artifactr.turn.outcome`; each turn starts its `failed` series at zero, so a first failure counts ([ADR-0067](adr/0067-a-failed-turns-series-starts-at-zero.md)) |
| `artifactr.runs` | counter | `artifactr.run.status` and `artifactr.run.reason`, for each segment that ends or pauses |
| `artifactr.tool_calls` | counter | `gen_ai.tool.name`, `artifactr.tool.status` |
| `artifactr.tokens` | counter | `gen_ai.token.type` |
| `artifactr.messages` | counter | `artifactr.message.kind` (`message`, `notice`), `artifactr.actor.kind` |
| `artifactr.artifact.changes` | counter | `artifactr.artifact.kind`, `artifactr.change`, `artifactr.actor.kind` |
| `artifactr.proposals` | counter | `artifactr.proposal.action`, `artifactr.actor.kind` |
| `artifactr.feedback` | counter | `artifactr.feedback.type`, `artifactr.feedback.target`, `artifactr.actor.kind` |
| `artifactr.stream.connections` | up-down counter | |
| `artifactr.stream.disconnects` | counter | `artifactr.stream.close_code` |

pydantic-ai adds `gen_ai.client.token.usage` and `operation.cost` per model request, by model; the registry lists them, and the instrumentations' HTTP and database metrics, as external metrics the dashboards may read.

**Cardinality.** Thread, turn, run, artifact and message ids are never metric attributes; those granularities come from traces. Tenant and workspace are attributes by default. `metrics_detail="workspace" | "tenant" | "none"` limits them, applied by OpenTelemetry views before aggregation (`artifactr.otel.metric_views`) rather than by the library ([ADR-0036](adr/0036-metric-cardinality-through-sdk-views.md)).

### Dashboards

Grafana dashboards live in `deploy/grafana/dashboards/`, generated by `scripts/grafana_dashboards.py`:

| Dashboard | What it shows |
|---|---|
| Overview | Every tenant: commands, rejections, turns and their latency, connections, tokens |
| Tenant | One tenant's busiest workspaces, tokens, messages and turn latency |
| Workspace | One workspace's commands, rejections, artifact changes, turns, tool calls and feedback |
| Agent and LLM | Tokens and cost by model, time to first chunk, run outcomes, tool failure and retry rates |
| Collaboration | Proposals and their acceptance, who edits artifacts, the agent's share of edits, feedback |
| Surfaces | REST and MCP traffic and latency, WebSocket connections and close codes, commands by kind of actor |
| Storage | Commit latency, version conflicts, failed commits and the database pool |

They read Prometheus through the data source uid `prometheus`, as stackr provisions it, and a test checks that every query reads a metric in the registry, with labels its attributes declare ([ADR-0041](adr/0041-dashboards-generated-tested-and-released.md)). Every query has a one-minute min step, so rates span several of the OpenTelemetry SDK's minutely exports, and the `$job` variable's "All" is the services that record artifactr's metrics, since other services share the external metrics' names. stackr provisions them from its checkout of lattice, so its Grafana has the dashboards of the same commit.

### Configuring the SDK

The `[otel]` extra's `configure_telemetry(...)` is for applications and the reference implementation; no part of the library requires it. It sets up the tracer, meter and logger providers with the service's resource, OTLP over HTTP, the metric views, a `BaggageSpanProcessor` that copies a turn's `session.id` onto every span in it (database and HTTP spans included), the open instrumentations for FastAPI, SQLAlchemy, httpx and httpx2, and pydantic-ai's `InstrumentationSettings`. It returns a handle that instruments FastAPI apps and SQLAlchemy engines created later, gives agents pydantic-ai's `Instrumentation` capability, and shuts everything down.

It composes with reflexr's, which is built the same way ([ADR-0046](adr/0046-telemetry-that-composes-across-libraries.md)). `artifactr.otel.telemetry()` is artifactr's contribution: its metric views, a span filter for its traces (the scopes in `TRACE_SCOPES`), and the instrumentations it advises. `configure_telemetry(*contributions)` takes other libraries' contributions, such as `reflexr.otel.telemetry()`, and adds its own. It reads them through the `TelemetryContribution` protocol, so neither library imports the other.

**Polling is untraced.** Subscriptions and the feedback mirror poll storage inside `untraced()`, which makes every span started in it a child of a span that is never sampled. Under a parent-based sampler, the SDK's default, an idle application exports no spans, and the instrumentations' metrics are still recorded (a sampler such as `always_on` or `traceidratio` would trace polls again). The work a poll finds is traced where it happens, never inside `untraced()`.

The `Runner` takes a `turn_context`: an async context entered around each turn, inside its span, given the run's session. It is a port for backends that attribute a turn in their own way, such as Langfuse's propagated trace attributes. Its `evaluators` are another port, for judging turns after they end (see [Feedback](#feedback)).

### Langfuse

Langfuse is the primary backend for traces and scores ([ADR-0027](adr/0027-opentelemetry-observability-with-langfuse.md), [ADR-0039](adr/0039-the-langfuse-adapter.md)). The `[langfuse]` extra adds `should_export_span`, a filter that keeps artifactr's, pydantic-graph's, the MCP SDK's and the HTTP and database instrumentations' spans as well as Langfuse's default LLM spans, so traces stay whole, and `langfuse_turn`, a `TurnContext` that propagates each turn's session, user, tags (tenant, workspace, the kinds of artifact followed), trace name and metadata. A `FeedbackMirror` puts feedback in Langfuse through evalr's `LangfuseScoreSink` and `LangfuseScoreConfigStore`. `configure_telemetry(langfuse="traces")` adds Langfuse to the same tracer provider, keeping a span if any library's contribution keeps it. A Collector can also send plain OTLP to Langfuse's HTTP endpoint, with the `x-langfuse-ingestion-version: 4` header; then `langfuse="scores"` sends Langfuse no spans, and the client only sets trace attributes and records scores.

## Forms and dashboards

`artifactr.ui`, behind the `forms` extra, puts forms, dashboards and mini apps in the chat ([lattice RFC-0005](../rfcs/0005-forms-dashboards-and-mini-apps.md), [the guide](guides/forms-and-dashboards.md)): an agent asks a form with `ask_form`, which pauses its run until a person answers, or makes a form artifact that takes submissions without a run waiting, shows figures as a dashboard, and, where mini apps are on, makes an app, one HTML file portalr runs sandboxed, loading nothing ([portalr ADR-0051](../portalr/adr/0051-mini-apps-the-sandboxed-frame-and-its-bridge.md)). Whatever a person sends is one command, as that person, which its checks, on the [check hook](adr/0073-checks-that-refuse-a-command-before-it-commits.md), refuse before it commits if it doesn't fit.

### Its modules

| Module | Imports | Holds |
|---|---|---|
| `_common` (private) | `artifactr.core`, pydantic | The size measure, the bounded `Number`, and the refusal that names every error |
| `_html` (private) | the standard library | `loaded` and `refused`: what an app's HTML would load, its first filter |
| `schema` | `_common`, `artifactr.core`, pydantic | `FormSchema`, its properties, `UiHints`, the limits |
| `ids` | the standard library | `submission_id` |
| `types` | `_common`, `schema`, `artifactr.core` | `Form`, `Submission`, `Dashboard` and its panels, `App`, `FormRequest`, `UI_TYPES`, `AGENT_TYPES`, `ASK_FORM` |
| `integrations` | pydantic | The keys `FORMS`, `DASHBOARDS` and `MINI_APPS`, and `ui_key_of` for artifactr's `integration_gate` |
| `checks` | `_common`, `_html`, `ids`, `integrations`, `types`, `artifactr.core`, `artifactr.workspace` | `ui_checks`, `IsAdmin`, `FormChanged`, `FormClosed`, `RefusalReason` |
| `wire` | `types`, `checks`, `integrations` | `wire_schema`, run as `python -m artifactr.ui.wire` by the `schema` task |
| `agent` | `_common`, `_html`, `integrations`, `schema`, `types`, `artifactr.agent`, `artifactr.core`, pydantic-ai | `ui_tools` |

- **It is a plugin, and depends inward only** ([ADR-0074](adr/0074-forms-and-dashboards-in-artifactr-ui-behind-the-forms-extra.md)). Nothing else in artifactr imports it, and every name it takes from artifactr is in `__all__` of `artifactr.core`, `artifactr.agent` or `artifactr.workspace`; `tests/ui/test_layering.py` holds both. relayr bridges it, in `relayr.ui`.
- **No module imports `wire`,** so running it as `__main__` registers the artifact types once.

### The schema subset

`FormSchema` is a Pydantic model of the subset ([ADR-0076](adr/0076-the-form-schema-an-allow-list-compiled-to-pydantic.md)), strict and closed: a keyword it doesn't hold is an extra input, refused at its place, and `$ref`, `$defs`, `pattern`, `if`, `then`, `else`, `allOf`, `anyOf`, `not`, a nested object and `format: "password"` are refused by name before anything else is read. A property is told apart by its `type`, or as choices by `enum` or `oneOf`; its name is an identifier, and bounds no value meets are refused. Each property gives the type its values are validated as, and a schema compiles them into a model of its values, once for each schema, kept by its JSON for the 256 used last, with each property's name as the field's alias, so an error's `loc` is `[name]`. A schema is stored as JSON Schema, with what was left out still left out, and reads back unchanged.

- **An app's HTML loads nothing** ([ADR-0082](adr/0082-mini-apps-the-agents-tools-and-html-that-loads-nothing.md)): the agent's tools and the checks refuse, as an app is made or its HTML changed, a URL in an attribute that loads or goes somewhere, in one that lists URLs, in CSS, in a script's static imports or import map, or in a frame's `srcdoc`, and a `<meta http-equiv="refresh">`, unless it is empty or starts with `#`, `data:`, `javascript:`, `mailto:`, `tel:` or `about:blank`, naming each. It runs no script: the policy portalr runs the app under is the guard, and this a first filter, kept out of `App` so a stricter one never makes an app that exists unreadable.
- **The limits** are constants: 50 properties, 64 choices, 10,000 characters a string whatever its `maxLength`, every number within ±(2⁵³ − 1), 32 KB of form (title, schema and hints) as stored, 64 KB of values, 256 KB of dashboard, 256 KB of an app's HTML, 64 KB of its state, 200 characters of a title and 2,000 of an app's summary. Each is measured by `json_size`, the UTF-8 bytes of compact JSON, as JavaScript's `JSON.stringify` writes it ([ADR-0077](adr/0077-formats-and-sizes-checked-by-artifactrs-own-code.md)).
- **Formats and `multipleOf`** are artifactr.ui's own checks, which portalr's TypeScript repeats; `tests/ui/vectors/forms.json` holds the cases both sides test.

### The artifact types

| Kind | Holds | Who changes what |
|---|---|---|
| `form` | `title`, `schema`, `ui`, `submissions` (`once`, `per_person`, `many`), `closed` | `schema`, `submissions`, `closed` and archiving only its author or an admin |
| `submission` | `form_id` or `app_id`, `version`, `values`, and `nonce` for a `many` form or an app | Made by a person, never proposed or edited; archived only by its author or an admin |
| `dashboard` | `title`, `panels` (`stat`, `bar`, `line`, `donut`, `table`, `text`, `form`), `as_of` | Anyone who may edit |
| `app` | `title`, `summary`, `html` (loading nothing), `state` | Made by an agent, through `create_app` and `update_app`; a person changes only its `state`; archiving it switches it off |

`UI_TYPES`, all four, are what `Workspaces(types=...)` takes. The agent's `ArtifactWorkspace` takes the application's own types alone, since `ui_tools()` makes and describes forms and dashboards; `AGENT_TYPES`, those two, is for an agent without `ui_tools()`.

A submission's id is derived ([ADR-0075](adr/0075-forms-refused-at-the-boundary-through-the-checks.md)): `sub_` and 32 hex digits of SHA-256 over the policy and the form's id, with the person's principal for `per_person`, or the submit's nonce for `many` and apps, joined by NUL. artifactr's refusal of an id in use makes a retried submit one artifact and a form's policy hold. `tests/ui/vectors/submission_ids.json` holds ids portalr derives too.

### The checks

`ui_checks(is_admin=...)` returns a check per command type, which artifactr's `Workspace.commit` calls after `authorize` and its own checks of what the command names, and before its transaction, with the committing handle:

| Command | Refused |
|---|---|
| `answer_deferred` to an `ask_form` request | Values that don't fit the schema in the request's `args` (`ValidationFailed`, each error at its property) |
| `answer_deferred` whose request's `args` aren't a form | `ValidationFailed` |
| `create_artifact` of a `submission` | A form the submitter can't read (`NotFound`); a closed or archived one (`FormClosed`), or one changed since its version (`FormChanged`); values that don't fit, a missing nonce or one a form doesn't take, or an id that isn't its derivation (`ValidationFailed`); a `per_person` submission from whoever acts for no one (`Forbidden`) |
| `create_artifact` of an `app` | One a person makes (`Forbidden`); HTML that loads from outside (`ValidationFailed`) |
| `edit_artifact` | Any edit of a submission; a change to a form's `schema`, `submissions` or `closed` by anyone but its author or whom `is_admin` allows; a person's change to an app outside `state` (`Forbidden`); an app's HTML changed to load from outside (`ValidationFailed`) |
| `archive_artifact` | A form's or a submission's, by anyone but its author or whom `is_admin` allows (`Forbidden`) |
| `propose_change` | A submission; otherwise what the change it wraps would be refused for |
| `respond_to_proposal`, accepting | What the change would be refused for now, as its proposer, on the head; a reviewer's own `changes` on a form, an app or a submission (`Forbidden`) |

With `Workspaces(gate=integration_gate(integrations, ui_key_of))` ([ADR-0080](adr/0080-integrations-on-or-off-per-workspace.md), [ADR-0081](adr/0081-a-gate-before-access-integrations-switched-off-answer-not-enabled.md)), making or changing a form, a submission, a dashboard or an app while its integration, `ui:forms`, `ui:dashboards` or `ui:mini-apps`, is off is refused as `not_enabled`; `ui_checks(integrations=...)` refuses an answer to `ask_form` while forms are off the same way, and `ui_tools(integrations=...)` leaves the integration's tools out of each model request. Without an `Integrations`, lattice-core's `Defaults` answer: forms and dashboards on, mini apps off.

`FormChanged` and `FormClosed` are `invalid_state` refusals whose payload adds `reason`, `"changed"` or `"closed"`, and the target, so a client tells them apart without reading the message; every surface sends a refusal's payload as it is.

What artifactr refuses itself, a second answer, a stale edit or an id in use, is left to it, so its refusal is the one a client sees. An id in use is `AlreadyExists`: `invalid_state` with `reason: "already_exists"`, the `entity` and the `id`.

### The agent's tools

`ui_tools(forms=True, dashboards=True, apps=True)` is an application toolset. Each tool validates what the model wrote before anything is recorded, and gives a refusal back as `ModelRetry` naming every field and keyword. `ask_form` raises `CallDeferred`, so the run pauses with a `DeferredRequest` whose `args` are the tool's own; the answer, already checked, is the tool's result when the run resumes. A chat message doesn't answer it (artifactr's runner skips `ask_form` requests). `create_form` and `show_dashboard` create artifacts in the thread; `update_dashboard` edits one, as its next version. `create_app` and `update_app` make and replace an app, its state kept, and `read_app` returns its HTML, which `read_artifact` leaves out (`App.render_for_tool`), and `UI_TOOLS` and `UI_CAPABILITIES` name and declare the tools for lattice-core's `Enforced` and `OwnTools`; they are offered only while `ui:mini-apps` is on; their description is the bridge portalr's host speaks: JSON-RPC 2.0 over `postMessage`, on MCP Apps' method names, with the tools `get_state`, `set_state` and `submit` ([ADR-0082](adr/0082-mini-apps-the-agents-tools-and-html-that-loads-nothing.md)).

## Aligned with reflexr

reflexr, the sibling library for event-driven agents, is released on its own, and neither imports the other. Their conventions are aligned, so that a system using both can bridge them with thin adapters (reflexr's [ADR-0003](../reflexr/adr/0003-independent-sibling-of-artifactr.md)).

| Convention | artifactr | reflexr |
|---|---|---|
| Tenancy | Tenants own workspaces; `workspaces.open(tenant, workspace, actor=)` | The same |
| Authorization | `Workspaces(authorize=)`, asked with an `Access` in every `Workspace` method, and no workspace for listing a tenant's | The same, with the rule in `Access`, and no workspace for reads across a tenant |
| Log | One per workspace, envelopes with a gap-free `seq` and a `traceparent` | The same |
| Actors | user, agent, external agent, system, evaluator | The same, plus source |
| Types | `Artifact` subclasses registered by name | `Event` subclasses registered by name |
| Core | Sans-IO `commit`, conformance fixtures | Sans-IO `evaluate`, conformance fixtures |
| Storage | Protocol, in-memory and SQL, leases, one behaviour suite, cancel-safe | The same |
| Telemetry | `configure_telemetry(*contributions)`, `telemetry()`, `untraced()`, `langfuse="traces" \| "scores"` | The same, each taking the other's contribution |
| Log consumers | `cursor` and `save_cursor`, which only move forward; `FeedbackMirror(cursor=)` | The same |
| pydantic-ai | A capability plus a deps type (`ArtifactWorkspace`, `Session`) | A capability plus a deps type (`EventContext`, `Reaction`) |
| WebSocket | `hello`, replay, `replay_complete`, close codes | The same shape |
| MCP | Tenant in resource URIs | The same |
| Commands | `Runner.execute(workspace, command, command_id=)` returns the `command_result`, remembered in a `CommandResults` port by tenant, workspace, participant and id; every MCP tool that changes something takes `command_id` | The same, as `Workspaces.execute` |

What artifactr and reflexr shared verbatim is in [lattice-core](../lattice-core/index.md), which both depend on ([lattice ADR-0018](../adr/0018-lattice-core-what-the-libraries-share.md)): `tag_required`, the NUL search, the SQL helpers, the OpenTelemetry setup with its access-token redaction, Langfuse's span filters, `litellm_model`, the guard that leaves logging alone as the MCP server is built, and the REST routers' refusal schema ([lattice ADR-0021](../adr/0021-the-refusal-schema-needs-no-extra.md)). artifactr keeps its public API: it re-exports what it made public, except the refusal schema, which its router and tests take from lattice-core. Its `langfuse_client` stays its own: it defaults to artifactr's own span filter. The contract a contribution follows, `MetricsDetail` among it, is lattice-core's too, and needs no extra ([lattice ADR-0020](../adr/0020-the-telemetry-contract-needs-no-extra.md)).

## Dependencies

| Dependency | Used for | Current major (2026-09) |
|---|---|---|
| pydantic | Artifact types, commands, events, JSON Schema | 2.13 |
| lattice-core-ai | What artifactr shares with lattice's other packages ([lattice-core](../lattice-core/index.md)); on PyPI | 0.2 |
| jsonpatch | RFC 6902 apply and diff in core | 1.33 |
| pydantic-ai-slim | Agent runtime: capabilities, toolsets, deferred tools, message history | 2.53 |
| SQLAlchemy (asyncio) | SQL storage | 2.1 |
| Alembic | SQL migrations | 1.20 |
| asyncpg, aiosqlite | PostgreSQL and SQLite drivers (extras; the library imports neither) | 0.31, 0.22 |
| FastAPI | WebSocket and REST adapter | 0.141 |
| mcp | MCP server (`MCPServer`, subscriptions) | 2.2 |
| langfuse (extra) | Traces, scores and score configs in Langfuse | 4.15 |
| evalr (extras) | Evaluators, datasets, experiments, online evaluation and end-to-end measures (`evals`); the score mapping and ports (`langfuse`, `evals`); from lattice until published | 0.1 |
| opentelemetry-api | Spans and metrics, through the API only | 1.45 |

Python 3.12+. Tooling: uv, ruff, pyright in strict mode, pytest, and Zensical with mkdocstrings for the documentation site ([ADR-0023](adr/0023-documentation-site.md)).

## Testing

- **Core:** conformance fixtures, plus property tests (hypothesis) that patches round-trip: applying `diff(a, b)` to `a` gives `b`.
- **Workspace:** one suite runs against in-memory storage, SQLite and PostgreSQL. SQLite alone reaches the coverage gate; PostgreSQL runs when `ARTIFACTR_TEST_POSTGRES_URL` is set, and always in CI.
- **SQL:** concurrent transactions, lease races, cross-process subscriptions and calls cancelled at random on both databases, and a check that the migrations build exactly the models' schema.
- **Agent:** scripted runs with pydantic-ai's `TestModel`, and `FunctionModel`s built by `function_model`, which streams as the `Runner` needs, so no test calls a model API. Assertions are on the events written, including conflicts, steering and deferred pauses.
- **Adapters:** WebSocket contract tests with FastAPI's `TestClient`, and an MCP client round-trip.
- **Evaluation:** the feedback source passes evalr's `check_feedback_source` contract, and the mirror records through evalr's `LangfuseScoreSink` against a fake Langfuse; experiments run through evalr's in-memory tracker, and evaluators are evalr's `FunctionEvaluator`s.
- **Telemetry:** spans and metrics are asserted through the OpenTelemetry SDK's `InMemorySpanExporter` and `InMemoryMetricReader`, and the registry's cardinality policy is checked for every metric.
- **Protocol:** the JSON Schema in `schemas/` is generated from the models and checked in. CI fails if it drifts.

The contributor stack is `compose.yaml`: PostgreSQL for the tests, and docplan under the `app` profile. `compose.stackr.yaml` puts docplan on stackr's network when stackr's stack runs ([ADR-0030](adr/0030-compose-and-dev-containers.md), [ADR-0040](adr/0040-joining-stackrs-network.md)), and lattice's dev container runs Docker inside it, so `compose.yaml` and `compose.stackr.yaml` work there too. CI's Images job builds docplan's image from lattice's root and starts it on the Compose PostgreSQL.

## Build plan

The phases, their exit criteria and their progress are tracked in [RFC-0001](rfcs/0001-v0.1-implementation-plan.md) for v0.1, and in [RFC-0002](rfcs/0002-observability-feedback-and-evaluation.md) for observability, feedback, evaluation and the LLM gateway.

1. `artifactr.core` and its conformance fixtures.
2. `artifactr.workspace` with in-memory storage.
3. `artifactr.agent` on pydantic-ai 2.x.
4. `artifactr.sql` and migrations.
5. `artifactr.fastapi` and `artifactr.mcp`, plus protocol schema generation.
6. `examples/docplan` and the CLI.
7. The documentation website and brand.

## Decisions

| ADR | Decision |
|---|---|
| [0001](adr/0001-python-library-with-sans-io-core.md) | Python library with a sans-IO core |
| [0002](adr/0002-single-write-path.md) | One write path: commands through `Workspace.commit` |
| [0003](adr/0003-artifact-types-as-pydantic-subclasses.md) | Artifact types are Pydantic subclasses with library-defined patch kinds |
| [0004](adr/0004-optimistic-concurrency-and-revisions.md) | Optimistic concurrency and append-only revisions |
| [0005](adr/0005-one-event-log-per-workspace.md) | One durable event log per workspace |
| [0006](adr/0006-agent-integration-as-pydantic-ai-capability.md) | Agent integration as a pydantic-ai capability |
| [0007](adr/0007-caller-owned-live-output.md) | Live output is owned by the caller, not the log |
| [0008](adr/0008-agent-perception-and-steering.md) | Agent perception: change notes, fresh rendering, steering |
| [0009](adr/0009-write-policies-and-non-blocking-proposals.md) | Write policies and non-blocking proposals |
| [0010](adr/0010-pausing-with-deferred-tools.md) | Pausing with pydantic-ai deferred tools |
| [0011](adr/0011-workspace-scoped-artifacts-and-tenant-handles.md) | Workspace-scoped artifacts and tenant-scoped handles |
| [0012](adr/0012-surfaces-websocket-rest-mcp.md) | Surfaces: WebSocket thread protocol, REST commands, MCP (superseded by 0048) |
| [0013](adr/0013-library-with-reference-implementation.md) | A library with adapters and a reference implementation |
| [0014](adr/0014-trunk-based-development-with-rfcs-and-adrs.md) | Trunk-based development with RFCs, ADRs and evergreen docs |
| [0015](adr/0015-quality-gates.md) | Quality gates |
| [0016](adr/0016-mit-license.md) | MIT license |
| [0017](adr/0017-application-toolsets-and-capability-events.md) | Application toolsets register on the agent; the capability emits capability events |
| [0018](adr/0018-core-host-contract.md) | Core's host contract: needs, commit and record |
| [0019](adr/0019-storage-protocol-and-workspace-handles.md) | One storage protocol behind workspace handles |
| [0020](adr/0020-running-agents-in-threads.md) | Running agents in threads |
| [0021](adr/0021-sql-storage.md) | SQL storage with one dialect-neutral implementation |
| [0022](adr/0022-surfaces-over-one-command-handler.md) | Surfaces over one command handler (superseded by 0048) |
| [0023](adr/0023-documentation-site.md) | The documentation site |
| [0024](adr/0024-reference-implementation-as-a-workspace-member.md) | The reference implementation as a workspace member |
| [0025](adr/0025-distribution-name.md) | Distributed as artifactr-ai, imported as artifactr |
| [0026](adr/0026-publishing-the-documentation-site.md) | Publishing the documentation site from main |
| [0027](adr/0027-opentelemetry-observability-with-langfuse.md) | OpenTelemetry-native observability, with Langfuse primary |
| [0028](adr/0028-typed-feedback-as-events.md) | Typed feedback as events, mirrored to Langfuse |
| [0029](adr/0029-evalr-shared-eval-kit.md) | evalr, a shared eval kit |
| [0030](adr/0030-compose-and-dev-containers.md) | Contributor Compose and dev containers here, infrastructure in stackr |
| [0031](adr/0031-litellm-proxy-first.md) | LiteLLM, proxy first, for routing and guardrails |
| [0032](adr/0032-libraries-and-the-stackr-template.md) | Libraries, and stackr as the infrastructure template |
| [0033](adr/0033-trace-links-on-runs-and-revisions.md) | Trace links on runs and revisions |
| [0034](adr/0034-ports-and-adapters-for-integrations.md) | Ports and adapters for integrations |
| [0035](adr/0035-a-turn-is-its-own-trace.md) | A turn is its own trace |
| [0036](adr/0036-metric-cardinality-through-sdk-views.md) | Metric cardinality through SDK views |
| [0037](adr/0037-feedback-targets-and-evaluators.md) | Feedback targets and evaluators |
| [0038](adr/0038-feedback-as-scores.md) | Feedback as scores, through ports (superseded by 0049) |
| [0039](adr/0039-the-langfuse-adapter.md) | The Langfuse adapter (its score adapters superseded by 0049) |
| [0040](adr/0040-joining-stackrs-network.md) | Joining stackr's network when it runs |
| [0041](adr/0041-dashboards-generated-tested-and-released.md) | Dashboards generated, tested and released |
| [0042](adr/0042-typed-run-failures.md) | Typed run failures |
| [0043](adr/0043-the-litellm-adapter.md) | The LiteLLM adapter |
| [0044](adr/0044-the-evalr-adapter.md) | The evalr adapter |
| [0045](adr/0045-a-message-id-is-used-once.md) | A message id is used once in a workspace |
| [0046](adr/0046-telemetry-that-composes-across-libraries.md) | Telemetry that composes across libraries, untraced polling and mirror cursors |
| [0047](adr/0047-cancel-safe-storage.md) | Cancel-safe storage |
| [0048](adr/0048-surfaces-over-the-runner.md) | Surfaces over the runner |
| [0049](adr/0049-scores-on-evalr.md) | Scores on evalr |
| [0050](adr/0050-one-docs-build.md) | One docs build |
| [0051](adr/0051-notices.md) | Notices: messages that start no turn |
| [0052](adr/0052-artifactr-in-lattice.md) | artifactr in lattice |
| [0053](adr/0053-one-site-for-the-family.md) | One site for lattice |
| [0054](adr/0054-dashboards-from-the-checkout.md) | Dashboards from the checkout |
| [0055](adr/0055-turns-from-the-log.md) | Turns from the log |

## Open questions

- **Log retention.** When old envelopes are compacted, `resume` falls back to a snapshot. The snapshot format is not yet specified.
- **Very hot workspaces.** Assigning `seq` serializes commits per workspace. If that becomes a bottleneck, the log could be sharded by artifact group behind the same per-workspace cursor.
- **Change-note volume.** With many concurrent chats, notes may need coalescing beyond focus filtering.
- **Crash recovery for runs.** A run interrupted by a process crash is recorded as abandoned when its thread is next claimed, or as `Runner.recover` runs in a replacement process ([Tenancy and concurrency](#tenancy-and-concurrency)), but its turn is lost. A message whose process died after posting it and before asking for its turn has no ask to recover: it waits for the thread's next turn, and a retry with the same `message_id` is refused, so the caller asks with `Runner.ask` ([ADR-0045](adr/0045-a-message-id-is-used-once.md), [ADR-0064](adr/0064-asking-for-a-threads-next-turn.md)). pydantic-ai's durable execution integrations (Temporal, DBOS, Prefect) could make such turns resumable.
- **Pushing log updates across processes.** `SqlStorage` subscriptions learn about commits from other processes by polling. PostgreSQL's `LISTEN/NOTIFY` could wake them at once: an optimisation behind the same `subscribe`, with polling kept for SQLite and as a fallback ([ADR-0021](adr/0021-sql-storage.md)).
- **Cross-process runs.** Runs are tasks in the process that started them, so `Runner.stop` and `Runner.watch` reach only local runs. A pub/sub channel would make both work across replicas.
- **Cross-process deduplication.** `InMemoryCommandResults` remembers results in one process, and a retry that arrives while the first attempt is still being carried out runs again. A `CommandResults` over shared storage, with a claim on a command while it runs, would close both gaps ([ADR-0048](adr/0048-surfaces-over-the-runner.md)). Core already refuses a repeated create or message by its id, whichever process it reaches ([ADR-0045](adr/0045-a-message-id-is-used-once.md)), so the gaps matter only for commands whose ids the client leaves out, and for `give_feedback`, which has none.
- **`jsonpatch` maintenance.** It is stable but rarely updated; its surface is small enough to vendor if needed.
- **The session on database and HTTP spans in a real deployment.** A `BaggageSpanProcessor` carries a turn's `session.id` onto every span in it, as a test shows in process ([ADR-0035](adr/0035-a-turn-is-its-own-trace.md)). Whether a deployed Collector and Langfuse keep it end to end is left for stackr's integration tests.
- **Guardrail error shapes.** A guardrail block is recognised as an HTTP 400 whose error mentions a guardrail ([ADR-0043](adr/0043-the-litellm-adapter.md)). If LiteLLM adds a typed error code for blocks, the gateway should use it.
- **Mirroring many workspaces.** A `FeedbackMirror` follows one workspace. Applications with many start one per active workspace; a shared follower across a tenant's workspaces would need a storage-level subscription.
