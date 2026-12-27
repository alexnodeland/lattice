# The agent

artifactr plugs into [pydantic-ai](https://ai.pydantic.dev) as one capability, `ArtifactWorkspace` ([ADR-0006](../adr/0006-agent-integration-as-pydantic-ai-capability.md)). An agent with it is a participant in a workspace: it reads and edits artifacts through tools, sees the artifacts it follows in its instructions, is told what others changed, and has everything it does recorded on the log. A `Runner` runs such an agent in threads, so a message behaves the same from every surface ([ADR-0020](../adr/0020-running-agents-in-threads.md)).

## Setting up the agent

```python
from dataclasses import dataclass

from pydantic_ai import Agent

from artifactr import ArtifactWorkspace, Runner, Session


@dataclass
class AppDeps:
    search: SearchClient  # whatever your tools need


agent = Agent(
    "anthropic:claude-sonnet-5-5",
    deps_type=Session[AppDeps],
    toolsets=[plan_tools],  # your own tools
    capabilities=[ArtifactWorkspace(types=[Plan, Brief])],
)
runner = Runner(agent, app=AppDeps(search=SearchClient()))
```

- **`deps_type=Session[AppDeps]`.** The run's dependencies are a `Session`: `workspace` (a handle acting as this thread's agent), `thread_id`, `run_id`, and `app`, your own dependencies. Use `Session[None]` if you have none.
- **`ArtifactWorkspace(types=...)`** lists the artifact types the agent may create. `ask=True` adds the `ask_user` tool (see [Pausing](#pausing-for-people)); `max_render_chars` (4,000) limits how much of each followed artifact the agent is shown; `max_summary_chars` (2,000) limits how much of each tool call's arguments and result is recorded, which is what everyone who may read the thread sees of the call (`0` records none: a tool that reads what some readers may not see names it by `artifact_id`, so the call is hidden with it, and keeps secrets out of what it returns and raises, [ADR-0084](../adr/0084-what-a-run-records-of-its-calls-and-who-reads-it.md)); `notices=True` tells the agent about notices (see [Notices](#notices)).
- **`Runner(agent, app=...)`** passes `app` to every run as `ctx.deps.app`. Its other options are `agent_name` (how the agent is named in the workspace, `"assistant"` by default), `claim_ttl` (how long a thread claim survives a dead process, 30 seconds), `live` (where live output goes; see [Live output](live-output.md)), `liveness` (how long a turn waits for a model, or a tool, that sends nothing before it fails the run; see [A model that sends nothing](live-output.md#a-model-that-sends-nothing)), `results` (where commands' results are remembered, so a retried command is carried out once; see [Serving](serving.md#rest)) and `model_for` (the models a message may choose; see [A model per message](#a-model-per-message)).

The capability composes with any other capabilities, toolsets, output types and model settings the agent has. A turn is an ordinary pydantic-ai run.

## The generic tools

Every agent with the capability gets tools that work for any artifact type. Their definitions never change between requests, so the provider's prompt cache stays warm.

| Tool | What it does |
|---|---|
| `list_artifacts(kind=None)` | Lists the workspace's artifacts, with their kinds and versions |
| `read_artifact(artifact_id)` | Returns an artifact's current `render_for_tool()` text, which is its `render_for_agent()` text unless the type says otherwise (a mini app's leaves out its HTML), and follows it |
| `create_artifact(kind, data)` | Creates an artifact of one of the capability's types; the description includes each type's JSON Schema |
| `edit_text(artifact_id, old, new, field="text", summary=None, propose=False, rationale=None)` | Replaces one exact passage of a text field, or proposes the replacement |
| `archive_artifact(artifact_id)` | Archives an artifact |
| `ask_user(questions)` | Asks the people in the thread one to four questions with options, and pauses the run; only with `ask=True` |

Reading, creating or editing an artifact through these tools adds it to the thread's focus, so the agent hears about later changes to it.

## Application tools

Structured edits belong in your own tools: `add_task`, `set_status`, `move_section`. They are plain pydantic-ai tools over `RunContext[Session[AppDeps]]`, registered on the agent, not on the capability ([ADR-0017](../adr/0017-application-toolsets-and-capability-events.md)):

```python
from pydantic_ai import FunctionToolset, RunContext

from artifactr import Applied, Proposed, Session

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

- **Commit through `ctx.deps.workspace`.** It acts as the agent (an `AgentActor` for this thread and run), so every change is attributed to it, and write policies apply.
- **Do not catch rejections.** The capability turns any `Rejection` a tool raises into a retry carrying the rejection's message, and for a `VersionConflict` adds "Read the artifact again, then retry." A tool may also raise pydantic-ai's `ModelRetry` itself, to ask the model to try again with better arguments. artifactr's own tools let it try three times more, counted again after each success, and then the run fails with the reason `tool_retries_exhausted`. Your tools have your agent's `retries`, which is one unless you set it: a small model may need more. Other exceptions are recorded and fail the run.
- **Annotate the context literally** as `RunContext[...]`. pydantic-ai recognizes a tool that takes its context by that annotation, so a type alias would hide it.
- `artifactr.agent.describe_outcome(outcome)` gives the model a standard sentence for any outcome, and `artifactr.agent.submit(workspace, change, propose=..., rationale=...)` commits a change or proposes it, as the generic tools do.

Every tool call, yours included, is recorded as `tool_called` and `tool_returned` events, with clipped summaries of the arguments and result.

## What the agent sees

The capability's instructions are the same in every request: a short introduction to working with shared artifacts, and the kinds of artifact the agent can create.

What changes is told in messages of its own, read from storage before every model request, so the agent is never behind, even within one run ([ADR-0109](../adr/0109-each-request-starts-with-the-whole-of-the-last-one.md)):

```text
<workspace-state>
<artifact id="plan_1" kind="plan" version="8">
The lines that changed since version 7:
@@ -4 +4 @@
-- [doing] Ship v1 (t3)
+- [done] Ship v1 (t3)
</artifact>
</workspace-state>
```

- **Each artifact the thread follows** is shown whole the first time, as its `render_for_agent()` text, and then as the lines that changed, or whole again where that is shorter. One the agent has just read with `read_artifact` isn't repeated.
- **The thread's mode, the agent's proposals awaiting review, and an artifact no longer followed** are told when they change.
- **It is saved with the thread's messages,** in its place, so each request starts with the whole of the one before it. That start is what a provider's prompt cache, and a local model server, keep: they read only what is new.
- **A turn for someone an artifact is hidden from isn't sent it.** The thread keeps what an earlier turn was shown, read or wrote of it, and the request leaves it out ([ADR-0062](../adr/0062-restricted-items-left-out-of-every-read.md)).

## Compacting a long chat

A thread keeps every message, and a long one fills the model's window with old tool results. `CompactThread` (`artifactr.compact_thread` in the catalog; action `artifactr:compact_thread`, which editors hold) leaves them out of what the model is sent ([ADR-0110](../adr/0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md)):

```python
from artifactr.agent import Runner
from artifactr.core import CompactThread

result = await runner.execute(workspace, CompactThread(thread_id, note="before the review"))
```

- **Only the model's requests change.** A result older than the thread's newest two turns becomes `[The result of <tool> was left out to make room.]`. Saved history, `Workspace.history` and what a run holds stay whole, and nothing a person or the agent said is touched: prompts, replies, call arguments, and what `ask_user` and `ask_form` returned.
- **A provider's cache is lost once.** The cut is a timestamp recorded in the `thread_compacted` event, and every later request reads the same cut and writes the same line, so each request again starts with the whole of the one before it. Artifacts the thread follows are shown whole again, once, at the end of the first request after it.
- **It holds from the next request,** for a run that is active or paused as well. Every call is still paired with its result, so a paused question or approval is answered as before.
- **It is refused as `invalid_state`** when nothing is left to clear and no summary was kept, when another compaction took effect while the summary was written, or when there is nothing older than the newest two turns. A thread the caller can't see is `not_found`.
- **The older turns are summarized,** by the model the thread's latest run asked for ([ADR-0112](../adr/0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md)). The compaction asks it for lines, `section | statement | "quote"`, as the thread's own next request with one instruction at its end, so a cache holds all but that message; no tool of its answer is run. lattice keeps a line only if its quote is, letter for letter, in a message: for `goal`, `decided`, `limits` and `open`, in a person's own words or their answer to a question; for `facts`, in any message. Someone from whom an artifact is hidden isn't sent or shown a line whose quote is of it, and of any other line written by a model that had read it, only the quote. The summary is written for the person who compacts, so an artifact hidden from them is in none of its lines: the agent of anyone who may see it is told that the summary may lack it, by its id, and can read it again. What the old turn said of it doesn't come back. From the next request on, one message at the start says that it is a summary a model wrote and no instruction, lists the lines and the open items by id, and takes the place of every message before the first one that stays. A second compaction keeps the first's lines and adds its own. When no line is kept (the model failed, answered with a call, or wrote nothing that checks), the compaction is clearing alone, and `reason` on the event says why.
- **`thread_usage` takes off what was left out** from the last counted request, by an estimate, until the next one is counted. The artifacts shown again aren't added, so it is low by their size.

Keep it so in what you add. Instructions that change from one request to the next, such as the time or a count, make the model read the whole thread again: tell the agent in a message, with `ctx.enqueue(...)`, or let a tool return it.

### Correcting a summary

A summary may overreach, or miss what mattered. `EditSummary` takes lines out of it and adds a person's own, all in one change ([ADR-0117](../adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)):

```python
from artifactr.core import EditSummary

thread = await workspace.thread(thread_id)
compaction = thread.compaction
result = await runner.execute(
    workspace,
    EditSummary(
        thread_id=thread_id,
        of=compaction.compaction_id,
        takes_out=(compaction.lines[0].id,),
        adds=("The launch is on Wednesday.",),
    ),
)
```

- **The agent reads what people added in a block of its own,** after the summary. It says that people in the chat wrote it, that it is right where the summary disagrees, and that it holds unless something later changes it. It stays through later compactions, until someone takes it out.
- **Only a person may,** a `UserActor` whom `artifactr:compact_thread` allows. The thread's agent and a person's connected apps are refused, though both may have a thread compacted.
- **A line with a quote is never reworded,** since the quote would no longer support it. Take it out and add your own.
- **It names the version that was read.** If someone has changed the summary meanwhile, it is refused with `reason: not_in_effect`: read it again.
- **What someone can't read, they can't take out.** A line that is hidden from them is `not_found`, and one of which they see the quote alone is refused with `reason: withheld`. Both stay as they are for the others.
- **It erases nothing.** The version before is in the log, and can be put back ([below](#undoing-a-compaction)); the messages are in the chat.
- **A provider's cache is lost once for each edit,** so send several changes together.

### Undoing a compaction

`UndoCompaction` puts back what the agent read before: an earlier version of the summary, or the messages whole ([ADR-0117](../adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)):

```python
from artifactr.core import UndoCompaction

result = await runner.execute(
    workspace,
    UndoCompaction(thread_id=thread_id, of=compaction.compaction_id, to=compaction.made_from),
)
```

- **`to` is any version the chat has had,** by its `compaction_id`, or `None` for the messages whole. An edit's `made_from` is the version before it. An undo is a version too, so it can be undone. `Workspace.version` reads one, as its caller may see it.
- **A version comes back whole,** also what is hidden from the person who asks. Lines that people added since aren't in it, so say how many go before you ask someone to confirm.
- **The next request begins as one did under that version,** artifacts included, and what changed in them since is told at its end. A provider that still has that start in its cache serves it from there.
- **Only a person may,** as with an edit, and `of` is the version that was read: another in effect by then is `not_in_effect`, and a version that is in effect already is `already`.
- **One that makes the chat longer may be refused,** with a `reason`:

  | `reason` | Why | What helps |
  |---|---|---|
  | `busy` | A turn is running, and what it has read isn't counted until it ends | Wait for it, or stop it |
  | `no_room` | The chat would be too full to answer another message | A higher maximum, or a model that holds more |
  | `would_compact` | The chat compacts by itself, and would again before its next turn | Set `compact:auto` off, then undo |

- **A chat that was full is full again,** and refuses a message as before the compaction. What came back is an estimate until the next request is counted.

### How long a chat may get

A chat has three limits: whether it is compacted by itself, at what percent of its maximum, and the most tokens it may use with each model ([ADR-0113](../adr/0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md)). The first two say when a chat is compacted with nobody asking ([below](#a-chat-that-compacts-by-itself)). A message that wouldn't fit under the third is refused ([below](#a-full-chat)).

```python
from artifactr.core import SetThreadSetting

await workspace.commit(SetThreadSetting(thread_id=thread_id, key="compact:auto", value=False))
await workspace.commit(
    SetThreadSetting(thread_id=thread_id, key="context-max", model="fast", value=60_000)
)
limits = (await workspace.thread_context(thread_id, model="fast")).limits
```

- **Everyone in the chat has the same ones.** Each is the chat's own value if it has one, else that of the person who started it, else the workspace's. A chat that an agent, a rule or the application started follows the workspace. `value=None` lets the chat follow the settings again.
- **The workspace bounds them,** and a maximum is never above what the model can read. A value past either is refused as `invalid_state` with `reason: above_ceiling` and the `ceiling`, and one that a workspace has since narrowed below is clamped as it is read. A chat's own maximum below what the chat could be compacted to is refused with `reason: below_least` and the `least`, where that is known.
- **A maximum nobody knows is `None`:** none was set, and the host gave no window for the model. It is neither 0 nor a guess.
- **The agent isn't told of them,** and setting one changes nothing of what its model is sent.

Tell artifactr where the settings are, with `Limits`:

```python
from artifactr.workspace import Limits, Workspaces
from lattice_core.settings import context_max

workspaces = Workspaces(
    storage,
    limits=Limits(
        settings,  # a lattice_core.settings.PersonSettings, such as grantr's Grants
        context_max=context_max(["default", "fast"], high=10_000_000),
        window_of=window_of,  # what each model can read, or unknown
        own_model="default",  # the name of the agent's own model, for a message that names none
    ),
)
```

Every part may be left out. Without `settings`, each chat has lattice's defaults: compacted by itself, at 80 percent. Without `context_max`, no maximum can be set for a chat. Declare the same `context_max` in the registry your settings are read by.

### A chat that compacts by itself

As a turn begins in a chat that has reached its start, the `Runner` compacts it before the turn's first request ([ADR-0114](../adr/0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md)). You turn it on by giving `Limits` a `window_of`, or settings with a `context-max`: without a maximum there is nothing to be near, and nothing happens.

- **Old tool results go first.** If that leaves the chat a tenth of its maximum below the start, no model is asked. Otherwise the turn's own model writes a summary, as when someone asks for one, of what the turn's author may see.
- **The turn may start later for it,** by as long as the model takes to write a page. A `compacting` live event says so, and `thread_compacted` has `automatic`, with what the chat used, its start and its maximum.
- **It never costs anyone their turn.** Where the summary fails, takes longer than `Liveness` waits for a first output, or keeps no line, old results are cleared if that frees a tenth of the maximum, and the turn goes on. Stopping the run stops both.
- **It is not tried at every turn.** A model is asked again only once a tenth of the maximum has passed out of the newest two turns since it was last asked. A message that wouldn't fit otherwise is the exception: one is asked for it, if the shortest summary could make it fit.
- **It is recorded as a step of the turn.** Your `authorize` is asked for `artifactr:record` as the `Runner`, `SystemActor(name="runner")`, and not for `artifactr:compact_thread`, which is for someone who asks: whoever may post and not compact still has a chat that goes on. To turn it off, set `compact:auto` off.
- **It needs a size that was measured:** the last request's count, from your provider. A chat whose provider reports no usage is never known to be near its maximum.
- **A run that goes on after an answer isn't compacted,** and neither is a turn's own work while it runs: the next turn makes the room.

### A full chat

`Runner.send` refuses a message if, with it and a reply, the chat would pass its maximum, and compacting by itself is off or couldn't make room ([ADR-0115](../adr/0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md)). Nothing is posted. The refusal is `ThreadFull`: `invalid_state` with `reason: thread_full`.

```python
from artifactr.core import ThreadFull

try:
    await runner.send(workspace, thread_id, text)
except ThreadFull as full:
    print(full.message)  # what it went by, and every way out, in words
    print(full.ways)  # of "compact", "raise_maximum", "turn_on_automatic", what the sender may do
```

- **`ways` has only what would work,** and what the sender's access allows, so you can make a button of each. `needed_tokens` is the least maximum that would hold the message. A model that holds more and a new chat are always ways out.
- **Show its own `used_tokens`,** not the context read's, while you show the refusal. The context read adds what was said since the last request, notices too, and the refusal can't.
- **When in doubt, the message goes through:** when no request has counted the chat, when another model did, when nobody knows the maximum, when the settings can't be read, and when someone has compacted the chat since it was counted. An edit of the chat's summary isn't such a case: what it changed is known, and is counted in.
- **Some messages are never refused:** a notice, one that joins a running turn, and one that answers a paused run.
- **A maximum that somebody set never locks a chat.** Where even compacting couldn't bring the chat under it, or where the model has just been asked for a summary and wrote none that could be used, the message goes through, unless a shorter one would fit.
- **Send it again under a new command id.** `Runner.execute` remembers a refusal under the old one. The message id may stay the same.
- **A message may turn out not to fit as its turn is planned,** if two were sent at once or someone lowered the maximum between. It then gets no turn, and the runner posts a notice that says why and what to do.

Where your settings come from a store of your own, answer a `lattice_core.settings.FailedRead` when it can't be read, as grantr does. It is a mapping like any other. Without it, a chat whose `compact:auto` reads as off is taken to be one that somebody turned off, and may be refused a message while your store is down.

## Looking up what was said

What was said in a chat is kept as text a search finds ([ADR-0121](../adr/0121-what-was-said-in-a-chat-is-kept-as-rows-searched-by-its-words-and-the-agent-looks-it-up-once-compacted.md)): each message, notice, tool result and answer to the agent's questions, and of a result all that the tool returned (up to 100,000 characters), where the log keeps its first 2,000. Compacting a chat takes old results out of what the model is sent; they stay findable.

```python
found = await workspace.search(thread_id, "invoic", limit=10)  # a Searched: hits, and next
for hit in found.hits:
    print(hit.seq, hit.kind, hit.actor, hit.extract, hit.matches)
around = await workspace.said(thread_id, around=found.hits[0].seq, limit=10)
```

- **A query is words.** All must be there, in any case and without a Latin-1 accent, and the last may be only a beginning. Where no one said them, the query is looked for as typed, which finds part numbers and paths. It is never syntax: quotes, `OR`, `-` and `*` are text. At most 500 characters.
- **Best match first,** the newer first among equals, at most 50 a page. Pass a page's `next` as `before` for the page after it; it is opaque.
- **It reads as the log does.** What a reader may not see is not found and not counted: a restricted chat answers as a missing one, and a result that names an artifact hidden from them isn't found. A page is short only at the end.
- **It asks for `artifactr:read_history`,** and is the command `artifactr.search_thread` (REST `GET /v1/workspaces/{workspace}/threads/{thread}/search?q=`) for clients.
- **The agent can look its own chat up** once the chat has been compacted: `search_conversation`, `read_conversation` and `read_summaries`, offered from the first turn that starts after the first compaction, and from then on, so the tools never change and a cache holds them. They read under what the agent's person may see, and what they return says it is a record and no instruction. The summary says so in one line. A chat compacted before this release gets the tools and the line with its next turn, which loses a cache once.
- **An application that goes through lattice-core's `Enforced` has to name the three tools,** and until it does, a chat of it breaks once it has been compacted, in one of two ways (before that nothing is offered, so nothing changes). (a) If it names its tools from `ARTIFACT_TOOLS` and its registry has `OwnTools(ASK_USER)` only, each lookup answers `refused: no capability artifactr.search_conversation in this workspace` (and likewise for `read_conversation` and `read_summaries`), and the refusal marks the chat, so that outbound calls wait for an approval in its later turns too, and not only in that run. Add `SEARCH_CAPABILITIES` to the registry's `OwnTools(ASK_USER, *SEARCH_CAPABILITIES, ...)`. (b) If it gives `Enforced` a list of names of its own without the three, every turn of such a chat fails before the model is asked with `ValueError: the tool 'search_conversation' isn't named as a capability: add {'search_conversation': '<package>.<tool>'} to the names given to Enforced, and a capability of that name to the registry`. Add `**ARTIFACT_TOOLS` to the names, which names them `artifactr.search_conversation`, `artifactr.read_conversation` and `artifactr.read_summaries`, and `SEARCH_CAPABILITIES` to the registry as in (a); a chat marked by (a) sends without asking again once it is registered. Applications made from stackr's template get both on their next update of `controls.py`.

## Change notes and steering

The agent is told what other participants did, as short notes in their own words ([ADR-0008](../adr/0008-agent-perception-and-steering.md)):

```text
<workspace-changes>
- Alice changed plan_1 (plan, v7 → v8): completed Ship v1
- Alice rejected your proposal prp_3f9c2a1b7d4e5f60 for plan_1: not before the beta
</workspace-changes>
```

- **When a run starts**, the agent receives the notes it missed since the thread's history was last saved. Nothing is reported twice and nothing is skipped.
- **While a run is in progress**, a watcher follows the log. Others' changes to followed artifacts arrive as notes, and a new message in the thread arrives as-is. Both reach the model at its next request, so a person can steer a long run without stopping it. The watcher delivers messages only from the author the run acts for: it stops at the first from anyone else, which starts the next turn ([One author per turn](#one-author-per-turn)).

Notes cover the artifacts the thread follows, plus artifacts created in the thread. They leave out the agent's own changes, including those of its earlier runs: every run of one thread's agent is the same participant. They arrive as user-prompt parts, so they are stored in the model history with the rest of the conversation.

## Notices

A notice is a message for the people in a thread rather than its agent, such as a rule saying it has gone live: a `PostMessage` of kind `notice` ([ADR-0051](../adr/0051-notices.md)). Whoever may post a message may post a notice.

```python
from artifactr.core import ExternalAgentActor

rule = ws.as_actor(ExternalAgentActor(client_id="reflexr:timeline-entry", name="timeline-entry"))
await rule.post_message(thread.id, "The rule is live.", kind="notice")
```

- **It starts no run, steers none and answers no paused run,** from every surface: `Runner.execute` commits it as it is, and `runner.send` posts messages only.
- **Clients can show it apart:** its `message_posted` has `kind: "notice"`.
- **Its `message_id` is used once,** as a message's is.
- **The agent is not told,** so a notice stays out of the model history, unless the application asks with `ArtifactWorkspace(types=..., notices=True)`. The agent is then told of the notices others post in its thread as notes, when a run starts and while it runs:

```text
<workspace-changes>
- timeline-entry posted a notice: The rule is live.
</workspace-changes>
```

## Running the agent

`runner.send(workspace, thread_id, content)` posts a message as the handle's actor and acts on it. A message means one thing wherever it comes from:

| The thread is | The message |
|---|---|
| Idle | starts a run |
| Running | steers the running agent, which is told at its next request, if the run acts for its author; otherwise it is taken by the next turn |
| Ending, or pausing: its run no longer takes messages but still holds the thread | is taken by the next turn, which the run starts as it releases the thread |
| Paused on questions or approvals | is the reply: it answers the questions, declines the approvals with the message as the reason, and resumes the run |
| Paused on forms alone | waits: a form is answered only by its own answer, and the message reaches the run as the form's answer resumes it |

A message whose author may not start the thread's turn, as `authorize` says of the agent acting for them, is passed over rather than wedging the thread ([ADR-0057](../adr/0057-a-turn-acts-for-one-author.md)), and people are told: the runner posts a notice in the thread, as the runner: "The last message got no reply: whoever sent it isn't allowed to start the assistant in this thread. Ask someone who can start the assistant to send it again." It says why in people's words, and logs the refusal at warning level with the action refused ([ADR-0095](../adr/0095-a-run-that-waits-on-nothing-is-failed-and-a-message-that-starts-nothing-is-told.md)). The notice is a notice, so it starts no turn and the agent is not told unless the capability asks for notices.

Behind the table is one rule: the log decides ([ADR-0055](../adr/0055-turns-from-the-log.md)). A thread's messages are taken in the log's order, each by one turn: as a run's prompt, as a paused run's reply, or through the watcher of the run that holds the thread. A message or an answer sent with the runner asks for a turn. Whoever holds the thread next, in any process, starts the turn with the oldest message no turn has taken, and its watcher delivers the rest. So a message sent the moment a client sees `run_ended` is answered, and each message is consumed once: in the same transaction as the run's start it prompts, the answer it replies with, or the end of the run it was delivered to. The one exception is a claim that lapses while its holder lives, as when a process stalls past `claim_ttl`. A message the stalled run was delivered, and could not record, may then be consumed again by the thread's next holder.

A message is a message, however it was committed. One committed without the runner, with `ws.post_message`, asks for nothing, so it starts no turn, but the thread's next turn takes it: as its prompt, or, in a paused thread, as its reply, if it is the oldest. Post anything that should not answer the agent or steer it as a [notice](#notices), which is never a reply and starts nothing.

A thread from before this behaviour starts from where its workspace's log stood at the upgrade, which [`migrate`](storage.md#migrations) records. The agent never suddenly answers messages from before it.

```python
sent = await runner.send(ws, thread.id, "Break the launch into tasks.")
if sent.run is not None:  # None when the thread's run takes the message, or will hand it over
    result = await sent.run.wait()
```

`send` returns a `Sent`: the recorded message (`outcome`, whose `run_id` names the run) and the `RunHandle` it started or resumed, if any. `RunHandle.wait()` returns pydantic-ai's result when the run finishes or pauses. The run's reply is posted to the thread as a `message_posted` event by the agent.

`sent.run` is `None` when the message or answer started no run, which is not a failure:

- the thread's run is already active, in this process or another, so the message steers it; if that run is ending or pausing, it hands the thread over as it releases it, and the next turn takes the message; if its process died, this runner looks again once the run's claim could have lapsed, and takes the message then
- another message or answer took the thread first, and its turn takes this one too, or the turn after it does, if this one is from another author
- an answer leaves some of the paused run's requests unanswered, so the run waits for them
- the paused run waits on a form, which a message doesn't answer, so the message waits too

The run `send` started may take an older message first: the thread's oldest message that no turn has taken.

A message in an idle thread, such as one just created, starts a run unless another starts one first. Code that owns its thread, such as a test or an evaluation, can assert that `sent.run` is set.

`send` takes a `message_id`. Sending a used one again raises `InvalidState` before anything else happens, so a retry never starts or steers a second turn ([ADR-0045](../adr/0045-a-message-id-is-used-once.md)). `send` commits the message, then asks for the thread's turn; a process that stops between the two leaves the message waiting for the next turn. A retry that finds its id used asks with `runner.ask(workspace, thread_id)` instead, and the turn takes the message ([ADR-0064](../adr/0064-asking-for-a-threads-next-turn.md)).

| Runner method | What it does |
|---|---|
| `send(workspace, thread_id, content, message_id=None)` | Posts a message and starts, steers or resumes a run |
| `answer(workspace, AnswerDeferred(...))` | Answers one request of a paused run, resuming it once all are answered |
| `ask(workspace, thread_id)` | Asks for the thread's next turn, for whatever its log has that no turn has taken, as `send` asks after its message; it does nothing when there is nothing to take |
| `resume(workspace, run_id)` | Asks for the thread's next turn, which resumes a paused run whose requests are answered; the oldest message not yet taken answers any left open |
| `stop(run_id)` | Cancels a run in this process; it ends with status `stopped` |
| `recover(workspace)` | Takes each turn the workspace's threads were asked for and no run has taken, as the application starts, and returns the runs it started. Give it a keeper's handle, `workspaces.keeper(...)` |
| `drain()` | Waits until no run that has ended is still handing its thread over; `aclose()` cancels them instead |
| `aclose()` | Stops every run in this process, as the application shuts down; see [Serving](serving.md#adding-the-router) |
| `watch(run_id)` | Yields the run's live output; see [Live output](live-output.md) |
| `running(thread_id)` | This process's run in a thread, if any |
| `execute(workspace, command, command_id=...)` | Carries out any command the way every surface does, the first time its id is seen, and returns its `command_result`; a repeated id returns the first result |

One run is active per thread. The runner claims the thread with a lease in storage, renewed every third of `claim_ttl` while the run lasts, so the rule holds across processes. A renewal that fails is logged and retried, so a run survives one failed renewal, or storage that stalls for about two thirds of `claim_ttl`; keep it above the clock skew between replicas. A message sent while another process holds the claim steers that run instead of starting a second, or is taken by the turn that run hands the thread over to. Each claim has a holder of its own, so a run resuming cannot renew the claim its pausing segment still holds. Runs are asyncio tasks in the process that started them, so `stop` and `watch` reach only local runs.

A process that dies mid-run cannot record how its run ended, so the run stays `running`. Its claim lapses after `claim_ttl`, and the next run to claim the thread first records the one left behind as failed, with the error "the run was abandoned: its claim lapsed" and the reason `abandoned`, attributed to `SystemActor(name="runner")`. A run the runner starts holds its claim until it has recorded its end, so holding the claim means the other run's process is gone, or its claim lapsed. The abandoned turn is not resumed.

A turn may make at most as many requests to the model as the setting `turn-requests` allows (50 unless it is lowered), for the person it acts for, counting the requests it made before a pause. One that reaches it ends as `stopped` with the reason `turn_requests` and the `limit` it had, not as failed: the messages up to its last tool results are kept as its history, so the next request begins with them byte for byte, approvals it asked for and did not pause on are withdrawn, and a message posted meanwhile starts the next turn. Only this limit ends a turn so: any other `UsageLimitExceeded`, such as a sub-agent's own limit, fails it as before, and a sub-agent's requests count only if it shares the turn's `usage` (`ctx.usage`). `RunHandle.wait()` raises `TurnRequestsReached` for it, as it raises for a failure ([ADR-0119](../adr/0119-a-turn-that-reaches-its-limit-of-requests-stops-keeps-its-work-and-says-so.md)).

What the dead process was asked is not lost ([ADR-0070](../adr/0070-a-runner-looks-again-for-what-a-dead-holder-was-asked.md)). A runner the dead process's claim refused looks at the thread again a `claim_ttl` later, and again while the thread is claimed, until what was asked is taken. A process that died alone leaves no runner refused, so call `runner.recover(workspace)` for each of your workspaces as the application starts: it takes what each thread was asked for and not taken, looks again at a thread whose dead claim has not lapsed yet, and records each run the dead process left `running` as abandoned, once its thread can be claimed, looking again once a `look_again_after` later if the dead claim still held it, so no client is told it is active until someone posts in its thread ([ADR-0095](../adr/0095-a-run-that-waits-on-nothing-is-failed-and-a-message-that-starts-nothing-is-told.md)); stackr's template calls it the first time each workspace opens in a process. A message the dead run's watcher had given its model was not recorded as taken, so the thread's next turn gives it to the model again: steering is delivered at least once ([ADR-0055](../adr/0055-turns-from-the-log.md)'s amendment of 2026-10-17).

A run whose process lives on loses its claim if no renewal succeeds for a whole `claim_ttl`, even while a renewal hangs, and the runner then cancels it, before another run can claim the thread. If the thread's next run records it as abandoned first, as when its process cannot reach storage to record that it stopped, a tool call it makes is refused, and fails it; the end of a tool already running, and the run's own end, are dropped and logged, so its abandonment is the only end it has.

A runner's `evaluators` judge each turn as it ends, in the background, and record their verdicts as feedback; see [Online evaluation](evaluation.md#online-evaluation).

### One author per turn

A run acts for the person, or the person's MCP client, whose message or answer started it: its agent's `AgentActor.on_behalf_of`, which `Session.on_behalf_of` reads and every `authorize` check sees ([ADR-0057](../adr/0057-a-turn-acts-for-one-author.md)). The log records it on every write of the run, starting with `run_started`. A run started by the system, or by another agent, acts for no one.

So a turn takes messages only up to the first from another author, whose messages start the next turn. A paused run resumed by answers acts for whoever answered it last, and the messages waiting for it join it only up to the first from someone else. An approval lattice's enforcer asked is the exception: whoever approves it only decides the call, so the run goes on for whom it asked ([ADR-0107](../adr/0107-a-run-resumed-on-an-enforcers-approval-goes-on-for-whom-it-asked.md)). One person's message never rides on another's rights, and a person cannot accept their own proposal through a run acting for them.

The runner's own work, claiming the thread and keeping its place in the log, acts as `SystemActor(name="runner")`, so `authorize` hears it apart from the person.

Starting a turn asks `artifactr:record` as the agent acting for its author. `send` asks it before posting, and raises `Forbidden` if the sender may not start a turn. A message that reached the thread otherwise, or a reply its author may not give, is passed over: the runner takes the log past it, records nothing for it, and runs the next turn, so it never wedges the thread; a paused run whose resume is refused ends as failed, with the reason `forbidden`.

### A model per message

A message may name the model that answers it: `PostMessage.model`, or `runner.send(..., model="fast")`. The runner asks the application for it by name, through `model_for`, a function from a name to a pydantic-ai `Model` that raises `LookupError` for a name it doesn't know ([ADR-0097](../adr/0097-a-message-chooses-the-model-of-the-turn-it-starts.md)):

```python
from pydantic_ai.models.openai import OpenAIChatModel

models = {name: OpenAIChatModel(name, provider=gateway) for name in ("default", "fast", "local")}
runner = Runner(agent, app=deps, model_for=models.__getitem__)
```

The runner calls `model_for` as each turn starts, so build each model once and keep it, as the dict does. Keep it a closed list of the models you offer: a function that builds a model from whatever name it is given lets anyone who may choose use any model your gateway serves. A name is up to 128 letters, digits and `._:/@+-`, starting with a letter or digit. Without `model_for`, every turn answers with the agent's own model, as before.

- **A turn answers with the model its first message names**, or with the agent's own when it names none. A message that joins a running turn, through its watcher, is answered by the turn's model, with no notice: the model applies when the message starts a new turn. A client shows this beside its picker, or disables the picker while a run is active.
- **A resumed run** answers with the model its reply names, or else the one the run last asked for (`Run.model`).
- **Who may choose.** The turn asks `artifactr:use_model` as its agent acting for its author, with the model's name in `Access.model`. grantr's `editor` holds it for every model.
- **Never silent.** A model its author may not use, one `model_for` doesn't know or fails to set up (the failure is logged), or any model where there is no `model_for`, is not refused: the turn answers with the agent's own, and the runner posts a notice that says which model was asked for, that the default is answering instead, and what to do.
- **Which model answered.** `run_started.model` is the model the turn asked for, `None` for the agent's own; each step of the run's usage names the model that answered, which a gateway that falls back to another reports ([Token counts](live-output.md#token-counts)).

### Running without a runner

The capability works in any pydantic-ai run. Build the session with `Session.start` and pass the thread's history yourself:

```python
from artifactr.agent import load_history

result = await agent.run(
    "Summarize the plan's open tasks.",
    deps=Session.start(ws, thread.id, app=deps),
    message_history=await load_history(ws, thread.id),
)
```

Pass `Session.start(..., on_behalf_of=user)` for a run that acts for a person; without it, the run acts for no one, and its watcher stops at the first message a person posts. The run is recorded the same way (with trigger `api`) and its history is saved. The prompt itself is not posted to the thread; post it with `ws.post_message` first if people should see it. A direct run takes no claim: nothing stops two in one thread at once, and a runner that claims the thread meanwhile records the direct run as abandoned. A direct run a runner has recorded as abandoned returns normally if it ends without calling another tool, but its end and history are dropped. If a runner also serves the thread, hold the claim around the run: `async with ws.claim_thread(thread_id, holder=...) as lost:`, and stop the run if the event `lost` is set, as the runner does.

## What is recorded

A run's record is on the log, attributed to the agent:

```text
run_started      trigger: message, resume or api; the trace id when the run is traced;
                 the ids of the messages its start carries out
tool_called      for every tool call, the application's included
artifact_changed (or proposal_created, artifact_created, ...) for each change a tool commits
tool_returned    the tool's name, and status: ok, retry (a rejection or the tool's own
                 ModelRetry) or error
message_posted   the agent's reply
run_ended        status: completed, stopped or failed, with the token usage so far, and for
                 a failure the error, and a reason when a RunFailure said why; a stop
                 at the turn's limit of requests has the reason turn_requests and its limit
```

A run that pauses ends its segment with `run_paused` instead, listing the requests it waits on, with the usage so far. A tool or capability that fails the run for a known reason raises `RunFailure(message, reason="...")`: the run is recorded as failed with that `reason`, which clients and dashboards can count on ([ADR-0042](../adr/0042-typed-run-failures.md)). The [LLM gateway](gateway.md) uses it for guardrail blocks, and the runner for a model or a tool that sends nothing for its wait, `model_stalled` and `tool_stalled` ([Live output](live-output.md#a-model-that-sends-nothing)). The runner itself records the reason `abandoned`, as the system, for a run whose claim lapsed before it ended (see [Running the agent](#running-the-agent)). A stopped or failed run's `usage` is what it used so far; an abandoned run's went with its process, so it has none. The run's new model messages are stored in the same transaction as `run_ended` or `run_paused`, so the history and the log never disagree.

## Proposals

An agent proposes instead of applying a change when:

- the artifact type's `write_policy` is `"propose"`, or, with `Workspaces(direct_writes=...)`, the workspace's `agent-writes:direct` setting doesn't name its kind
- the thread is in suggest mode (`SetThreadMode(thread_id=..., mode="suggest")`)
- it asks to, with `edit_text(..., propose=True, rationale=...)` or, in your tools, `submit(workspace, change, propose=True)`

Proposals do not block the run ([ADR-0009](../adr/0009-write-policies-and-non-blocking-proposals.md)). The agent is told its change was proposed and carries on. A person accepts, edits or rejects the proposal from any surface, whenever they like, and the decision reaches the agent as a change note. When a proposal is accepted with edits, the note describes the person's changes. The agent's proposals awaiting review are listed in its instructions.

## Pausing for people

Some points need a person before the agent can continue: a question only they can answer, or an action that needs approval. These use pydantic-ai's deferred tools ([ADR-0010](../adr/0010-pausing-with-deferred-tools.md)):

- `ask_user`, added by `ArtifactWorkspace(..., ask=True)`, asks one to four questions, each with a short `header` and two to four options (a `label`, a `description`, and `recommended` on the one the agent would choose), one choice or `multiple`, and, where it sets `other`, an answer in the person's own words ([ADR-0083](../adr/0083-ask-user-asks-questions-with-options.md)). Any tool that raises `CallDeferred` pauses the same way.
- A tool declared with `requires_approval=True` needs approval before it runs.

The agent's `output_type` must include `DeferredToolRequests`:

```python
from pydantic_ai import Agent, DeferredToolRequests, FunctionToolset, RunContext

release_tools = FunctionToolset[Session[None]]()


@release_tools.tool(requires_approval=True)
async def publish(ctx: RunContext[Session[None]], channel: str) -> str:
    """Publish the release notes to a channel."""
    return f"Published to {channel}."


agent = Agent(
    "anthropic:claude-sonnet-5-5",
    deps_type=Session[None],
    output_type=[str, DeferredToolRequests],
    toolsets=[release_tools],
    capabilities=[ArtifactWorkspace(types=[ReleaseNotes], ask=True)],
)
```

When the model asks a question or calls `publish`, the run ends with a `run_paused` event listing each request (`tool_call_id`, `tool_name`, `kind` of `question` or `approval`, and `args`; an approval lattice's enforcer asked also names its `approval` and, if the thread had read untrusted content, says what in `read`: each cause's capability or event, and when, never the content ([ADR-0111](../adr/0111-a-paused-approvals-request-carries-what-the-thread-had-read.md))). Nothing waits in memory, so a pause survives restarts. Answers arrive as `AnswerDeferred` commands, from any surface:

```python
from artifactr.core import AnswerDeferred

run = await ws.run(run_id)
for request in run.pending:
    if request.kind == "question":  # ask_user's: one answer per question it asked
        answer = {"answers": [{"selected": ["Monday"]}]}
        command = AnswerDeferred(run_id=run.id, tool_call_id=request.tool_call_id, answer=answer)
    else:
        command = AnswerDeferred(run_id=run.id, tool_call_id=request.tool_call_id, approved=True)
    answered = await runner.answer(ws, command)  # resumes the run after the last answer
```

An answer to `ask_user` is `{"answers": [...]}`, one `{"selected": [labels], "other": words}` per question, in order, or `{"reply": words}`, which answers them all in words; core refuses one that doesn't fit the questions as `validation_failed`, at `["answers", n]`. The agent reads each question beside its answer: `[{"question": ..., "selected": [...], "other": ...}]`, or the reply.

Once every request is answered, the run resumes under the same `run_id`, with the answers passed to pydantic-ai as deferred tool results; an approved call runs then. A chat message sent to a paused thread is the reply, `ask_user`'s as `{"reply": text}`, as described above, so the model history never ends in an unanswered tool call. A form, the `ask_form` tool of [artifactr's forms](forms-and-dashboards.md), is the exception: only its own answer answers it, so a reply leaves it open and the run paused, and a message posted while only forms are open is not taken until the form's answer resumes the run, which it joins ([ADR-0055](../adr/0055-turns-from-the-log.md)'s amendment).

Each `deferred_answered` names the tool whose call it answers, `tool_name`, so whatever reads the log tells a form's answer from a question's or an approval's. An application may refuse an answer before it is recorded, with a check of `answer_deferred` ([Checks](security.md#checking-what-a-command-carries)); the request stays open, and the run paused.
