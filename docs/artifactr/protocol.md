# Thread protocol v1

> **Status:** v1, implemented by `artifactr.fastapi` and `artifactr.mcp`, with its JSON Schema in `schemas/artifactr.v1.json`. Its structure is settled by [ADR-0005](adr/0005-one-event-log-per-workspace.md), [ADR-0007](adr/0007-caller-owned-live-output.md) and [ADR-0048](adr/0048-surfaces-over-the-runner.md). Field names may still change before the first release; after it, v1 changes only additively (see [Versioning and schema](#versioning-and-schema)).

Clients connect to a workspace over WebSocket. They receive the workspace's durable events with resume, send commands, and receive live frames for runs they are watching. REST exposes the same commands and the same reads.

## Connection

- **Endpoint:** `GET /v1/workspaces/{workspace_id}/stream`, upgraded to WebSocket with subprotocol `artifactr.v1`.
- **Authentication** is resolved by the host application before the socket is accepted. The host supplies `resolve_actor(request) -> (tenant_id, Actor)`; failure closes the socket with `4401`.
- **Frames** are UTF-8 JSON text frames, one message per frame.
- **One reader per socket.** The server reads inbound frames in a single loop and never awaits long work in it. Commands are dispatched as tasks, so a `stop_run` is never stuck behind a slow command.

## Handshake and resume

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: WebSocket upgrade (subprotocol artifactr.v1)
    S-->>C: accept (actor resolved)
    C->>S: hello {protocol, resume_after_seq or from_head, threads}
    S-->>C: welcome {protocol, head_seq, active_runs}
    S-->>C: event frames with seq > resume_after_seq
    S-->>C: replay_complete {up_to_seq}
    Note over C,S: Then: event frames as they commit, live frames for watched runs, command results
```

```json
{"type": "hello", "protocol": "artifactr.v1", "resume_after_seq": 1041, "threads": ["thr_9"]}
```

```json
{
  "type": "welcome",
  "protocol": "artifactr.v1",
  "workspace_id": "ws_1",
  "head_seq": 1057,
  "reset": false,
  "active_runs": [{"run_id": "run_42", "thread_id": "thr_9", "started_at": "2026-10-27T06:36:13Z"}]
}
```

- **The server owns the protocol version.** An unsupported `protocol` closes the socket with `4400`.
- **Resume is by `seq`, never by timestamp.** The server subscribes to the log from `resume_after_seq` before replaying, so no event can fall between replay and live delivery.
- `resume_after_seq` of `0` replays from the beginning of retained history. If the client has seen events this log does not have (its position is past `head_seq`, for example after the server's data was reset), or the position is older than retention, `welcome` carries `reset: true`: the client discards what it holds and rebuilds from the replay. The decision is `artifactr.core.resume`.
- `from_head: true` starts at the head of the log instead, for a client that needs only what happens from now on, such as a terminal starting a new thread. Nothing is replayed: `replay_complete` (`up_to_seq` is `head_seq`) follows `welcome` at once, and `reset` is `false`. `active_runs` are listed and watched as on any connection. The client's position is then `welcome.head_seq`, and it reconnects with `resume_after_seq` from there, so it does not miss what was committed while it was away. A `hello` with `from_head` and a nonzero `resume_after_seq` closes with `4400`.
- `threads` filters thread-scoped events (messages, runs). Workspace-scoped events (artifacts, proposals) are always delivered.
- A `hello` not received within the server's timeout closes the socket with `4408`.

## Server frames

### `event`: durable

Every durable event arrives in the same envelope. The stored envelope and the wire frame have the same shape; the models are `Envelope` and `Event` in `artifactr.core`.

```json
{
  "type": "event",
  "seq": 1042,
  "id": "6f1c0f7e-3b0e-4a8a-9d7b-1a2b3c4d5e6f",
  "ts": "2026-09-28T14:03:11.204Z",
  "workspace_id": "ws_1",
  "thread_id": "thr_9",
  "run_id": "run_42",
  "actor": {"kind": "agent", "thread_id": "thr_9", "run_id": "run_42", "name": "assistant", "on_behalf_of": {"kind": "user", "id": "u_alice", "name": "Alice"}},
  "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
  "event": {
    "type": "artifact_changed",
    "artifact_id": "plan_1",
    "kind": "plan",
    "version": 8,
    "patch": {"kind": "json_patch", "ops": [{"op": "replace", "path": "/tasks/t3/status", "value": "done"}]},
    "summary": "completed Ship v1",
    "proposal_id": null,
    "thread_id": "thr_9",
    "run_id": "run_42"
  }
}
```

`actor.kind` is one of `user` (`id`, `name?`), `agent` (`thread_id`, `run_id?`, `name`, `on_behalf_of?`), `external_agent` (`client_id`, `name?`, `on_behalf_of?`), `system` (`name`) or `evaluator` (`name`, `version`). Every event of one thread's agent is the same participant, whatever its run. An agent's `on_behalf_of` is the `user` or `external_agent` whose message or answer started its run, and an external agent's the `user` whose token it carries; each is `null` when it acts for no one ([ADR-0057](adr/0057-a-turn-acts-for-one-author.md)).

`traceparent` is the W3C trace context of the span that committed the event, or `null` when it was not traced. For a command, that is its `artifactr.commit` span. It has the name, format and meaning of reflexr's `traceparent`, so a client reads both the same way, and what an event causes elsewhere can link back to it ([ADR-0033](adr/0033-trace-links-on-runs-and-revisions.md)).

| `event.type` | Scope | Fields |
|---|---|---|
| `thread_created` | thread | `thread_id`, `title`, `stand_in?`: true where the title only stands in for a name, until anyone renames the chat; a chat with no title stands in too ([ADR-0123](adr/0123-a-new-chat-is-named-by-a-small-model-beside-its-first-turn-and-never-over-a-persons-name.md)) |
| `thread_mode_changed` | thread | `thread_id`, `mode` (`edit`, `suggest`) |
| `thread_renamed` | thread | `thread_id`, `title`: the new name, one line of up to 80 characters, `previous`: the name it had, which is `""` where it had none. Who renamed it is the envelope's actor. A reader that doesn't know the type keeps it as an unknown event, as it does any new one, and reads the chat's name from its `thread_created` as it did before |
| `thread_setting_changed` | thread | `thread_id`, `key` (`compact:auto`, `compact:at`, `compact:how`, `compact:keep`, `context-max`), `model?`: whose maximum, for `context-max`, `value`: what it was set to, or `null` where the thread follows the settings again ([ADR-0113](adr/0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md)) |
| `focus_changed` | thread | `thread_id`, `artifact_ids` |
| `thread_compacted` | thread | `thread_id`, `compaction_id`, `clears_to`: the timestamp of the last tool result left out of what the model is sent, `form` (1), `tokens_before`, `tokens_after`: estimates, `note`; `how?`: the strategy it was compacted by (`newest`, `fade`, `words`, and whatever a later version adds), absent where the newest two turns stayed; and, where older turns were summarized, `summarizes_to`: the pydantic-ai `run_id` of the first message that is not, `words_from?`: the `run_id` from which on, up to there, people's own words are sent as they wrote them, `lines`: every line in effect, each `id`, `written_in?`: the compaction that wrote it, `section`, `text`, `quote`, `origin`, `artifacts`: what its quote is of, `read`: what the model had read, and `faded?`: whether it is no longer sent, `carries`: the open items by id, `left_out?`: the artifacts the summarized turns show that were hidden from whom the summary was written for, of which each reader has those they may see, `dropped`: the lines that weren't kept and why, `reason`: why no line of the model's was kept, `model` and `usage`: what asking for it cost; and, where nobody asked for it, `automatic?`: the `run_id` whose turn it made room for, and the `used_tokens`, `start_tokens` and `maximum_tokens` it went by; and `added?`: what people added to the summary in their own words, each `id`, `text`, `by` and `at`. A change of a summary is a `thread_compacted` too, which holds the whole of what it made: `change?` says which (`edited`, `redone`, `undone`), `made_from?` the version it was made from, or the one an undo put back (none where that is the messages whole), and `told_under?` the compaction whose mark the artifacts the thread follows keep, so that they aren't told again. `undone_at?` is the last undo's own `compaction_id`, on it and on every version after it. An undo to the messages whole has no `summarizes_to`, no `lines`, and `clears_to` at 1970-01-01. So a client that shows each compaction goes by `change`. Who asked is the envelope's actor, which is the Runner's own where nobody did ([ADR-0110](adr/0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md), [ADR-0112](adr/0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md), [ADR-0114](adr/0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md), [ADR-0116](adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md), [ADR-0117](adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)). |
| `message_posted` | thread | `thread_id`, `message_id`, `content`, `run_id?`, `kind` (`message`, `notice`), `model?`: the model its sender asked to answer with ([ADR-0097](adr/0097-a-message-chooses-the-model-of-the-turn-it-starts.md)). The author is the envelope's actor. A `notice` is for people, not the thread's agent, so clients can show it apart from the conversation. |
| `artifact_created` | workspace | `artifact_id`, `kind`, `version`, `data`, `proposal_id?` |
| `artifact_changed` | workspace | `artifact_id`, `kind`, `version`, `patch`, `summary`, `proposal_id?` |
| `artifact_archived` | workspace | `artifact_id`, `kind`, `version`, `proposal_id?` |
| `proposal_created` | workspace | `proposal_id`, `change` (the proposed `create_artifact`, `edit_artifact` or `archive_artifact` command; a proposed edit always carries a `summary`, generated when the proposer gave none), `rationale?` |
| `proposal_resolved` | workspace | `proposal_id`, `decision` (`accept`, `reject`), `proposed_by`, `artifact_id`, `changes?`, `reason?`, `version?` |
| `run_started` | run | `run_id`, `thread_id`, `trigger` (`message`, `resume`, `api`), `trace_id?`: the OpenTelemetry trace of this attempt, when it is traced; `message_ids`: the messages this start carries out, oldest first, as the turn was planned: the message that starts the run, or the reply and the messages a resumed run takes as its prompt. Messages that reach the run later, through its watcher, are not named ([ADR-0065](adr/0065-run-started-names-its-messages.md)); `model?`: the model this attempt asked for, `null` for the agent's own; the model that answered each request is its step's, in `usage` ([ADR-0097](adr/0097-a-message-chooses-the-model-of-the-turn-it-starts.md)) |
| `tool_called` | run | `run_id`, `thread_id`, `tool_call_id`, `tool_name`, `args_summary` |
| `tool_returned` | run | `run_id`, `thread_id`, `tool_call_id`, `tool_name`, `status` (`ok`, `error`, `retry`), `summary` |
| `run_paused` | run | `run_id`, `thread_id`, `requests`: list of `{tool_call_id, tool_name, kind: question \| approval, args, review, approval?, read, withheld}`, `usage?`. `read` is what the agent had read that may have steered it ([ADR-0111](adr/0111-a-paused-approvals-request-carries-what-the-thread-had-read.md)); `withheld` is true where the call is about something hidden from the reader, who gets no `args` or `review` and may only decline it ([ADR-0062](adr/0062-restricted-items-left-out-of-every-read.md)) |
| `deferred_answered` | run | `run_id`, `thread_id`, `tool_call_id`, `tool_name?`: the tool whose call was answered, copied from its request, and null only on answers recorded before it was; `answer?`, `approved?` |
| `run_ended` | run | `run_id`, `thread_id`, `status` (`completed`, `stopped`, `failed`), `usage?`: what the run used, whole for a completed run and so far for one stopped or failed (`requests`, `input_tokens`, `output_tokens`, of the input `cache_read_tokens` and `cache_write_tokens`, of the output `reasoning_tokens`, each 0 where the provider doesn't say; `model?`, the model that answered the last request; and `steps`, each model request whose response ended, `{model?, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, duration_ms?}`, oldest first, whose sums the token fields are; a run stopped or failed mid-request adds a last step without `model` or `duration_ms` for what that request had used; a resumed run's usage, steps and `usage` frames count from its resumption; empty in events from earlier versions ([ADR-0096](adr/0096-a-run-counts-each-model-request-exactly-live-and-at-its-end.md))), `error?`, `reason?`: a failure's typed reason, such as `guardrail_blocked`; `model_stalled` for a model that sent nothing for the turn's wait, or `tool_stalled` for a tool call that didn't return in it (the error names the calls still running) ([ADR-0095](adr/0095-a-run-that-waits-on-nothing-is-failed-and-a-message-that-starts-nothing-is-told.md)); or `abandoned` for a run whose claim lapsed, recorded by the system when its thread is next claimed, or as a replacement process starts; a run `stopped` with the reason `turn_requests` made as many requests to the model as the `turn-requests` setting allows, and carries `limit?`, the number it had; its work is kept, as a completed run's is, and the next turn reads it ([ADR-0119](adr/0119-a-turn-that-reaches-its-limit-of-requests-stops-keeps-its-work-and-says-so.md)) |
| `feedback_given` | thread, or workspace for an artifact | `feedback_type`, `target` (`{kind: artifact, artifact_id, version}`, `{kind: thread, thread_id}`, `{kind: turn, run_id}` or `{kind: message, message_id, thread_id, run_id?}`), `value` (the feedback type's fields, validated), `thread_id?`, `run_id?`. The judge is the envelope's actor. |
| `app_event` | any | `name`, `data`, `thread_id?`, `run_id?` |

Artifact and proposal events are workspace-scoped, and also carry the `thread_id` and `run_id` they originated in, when there is one.

A `patch` is one of:

- `{"kind": "json_patch", "ops": [...]}`: RFC 6902 operations over the artifact's JSON data.
- `{"kind": "text_edits", "field": "text", "edits": [{"old": "...", "new": "..."}]}`: anchored replacements in one text field, where each `old` occurs exactly once when applied. An empty `old` writes into an empty field.

### `live`: ephemeral

Live frames carry a run's token-level output. They have no `seq`, are not stored, and delivery is best-effort: a watcher that falls behind loses its oldest frames. Within one run they arrive in order. The models are `LiveFrame` and `LiveEvent` in `artifactr.core`.

```json
{"type": "live", "run_id": "run_42", "event": {"type": "text_delta", "part": 0, "delta": "Here is the"}}
```

| `event.type` | Fields | Source |
|---|---|---|
| `part_started` | `part`, `part_kind` (`text`, `thinking`, `tool_call`), `tool_name?` | pydantic-ai `PartStartEvent` |
| `text_delta` | `part`, `delta`, `offset?` | `PartDeltaEvent`; the server gathers a part's deltas for about 50 ms and sends them as one, and `offset` is where the delta starts in its part, in UTF-16 code units from the part's `part_started` |
| `thinking_delta` | `part`, `delta`, `offset?` | `PartDeltaEvent`, gathered and offset the same way; dropped first when a connection's outbox is more than half full |
| `tool_args_delta` | `part`, `delta` | `PartDeltaEvent`; not sent to someone from whom an artifact is hidden |
| `part_ended` | `part` | `PartEndEvent` |
| `draft` | `artifact_id?`, `kind`, `data` | an application tool's `ctx.emit(ArtifactDraft(...))`: a full snapshot of an artifact being generated, not yet committed |
| `app_live` | `name`, `data` | other application `CustomEvent`s; `data` holds the event's own fields |
| `usage` | `step`, `usage`, `total`, `exact` | each model request's end: `step` is its index among the run's requests from 0, `usage` what it used, as a step of `run_ended`'s `usage`, and `total` the run's `usage` so far, its `steps` left out; `exact` says the counts are the provider's. A total, not an increment, so a frame sent again counts nothing twice: keep the total with the most `requests`, starting afresh when a paused run resumes, as its `step` and `total` count from 0 again. It is no output: it says nothing of when the model last produced any. `exact` is always true from this version. Never shed; a run's latest is kept beside its buffer, so a late watcher is sent it ([ADR-0096](adr/0096-a-run-counts-each-model-request-exactly-live-and-at-its-end.md)) |
| `compacting` | `done` | the run's chat is being compacted by itself before the turn's first request, which takes as long as a model takes to write a summary; sent again with `done` as that is over, whatever came of it ([ADR-0114](adr/0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md)). Everyone reads the same: it says nothing of what is summarized |

Durable events supersede live frames. When the agent's `message_posted` arrives, it is the authoritative text for that message. When `artifact_changed` arrives, it replaces any `draft` for that artifact. When `run_ended` arrives, its `usage` replaces the last `usage` frame's total.

A connection that watches a run in progress is first sent the run's buffered frames, the most recent 1,024 by default, so a client that reconnects mid-reply is sent deltas it already has. A delta's `offset` makes that harmless. The rule: `offset` is where the delta starts in its part, in UTF-16 code units, as a browser's string indexes count them (an emoji outside the Basic Multilingual Plane is two), counting from 0 at the part's `part_started`; a model response's parts are numbered from 0 again, so a part is the pair of its response and its `part`, and a `part_started` whose `part` is not above the last one seen begins a new response. A client keeps each part's text and writes the delta at its offset, `text[:offset] + delta`, so a delta sent twice lands once, and one gathered differently on the second sending (`"Hello there"` at 0 where it had `"Hello"` at 0 and `" there"` at 5) lands the same. A delta past the end of what the client has, after a frame it was never sent (a `thinking_delta` the connection shed, or a frame the run's buffer no longer held), is appended; so is a delta without an offset, from an earlier server. A part whose first buffered delta starts past 0 began before the buffer: the text before it is lost until the durable `message_posted` arrives.

Clients receive live frames for runs in the threads they subscribed to. `watch_run` attaches to a specific run.

### `command_result`

Every command gets exactly one result.

```json
{"type": "command_result", "command_id": "c_17", "ok": true, "outcome": {"type": "applied", "artifact_id": "plan_1", "version": 9, "seq": 1043}}
```

```json
{
  "type": "command_result",
  "command_id": "c_18",
  "ok": false,
  "rejection": {"type": "version_conflict", "message": "artifact plan_1 is at version 8, but the change was based on 7", "artifact_id": "plan_1", "base": 7, "head": 8}
}
```

`outcome.type` is `applied` (`artifact_id`, `version`), `proposed` (`proposal_id`), `resolved` (`proposal_id`, `decision`, `version?`) or `recorded` (`run_id?`: the run a `post_message` or `answer_deferred` started or resumed, or `null` when it steered the thread's active run, will be taken by the turn that run hands the thread over to as it ends, left a paused run's requests unanswered, or was a notice). `rejection.type` is one of `version_conflict`, `validation_failed`, `patch_failed`, `not_found`, `forbidden`, `not_enabled` (`integration`: the integration switched off in the workspace, [ADR-0081](adr/0081-a-gate-before-access-integrations-switched-off-answer-not-enabled.md)) or `invalid_state`; every rejection has a `message` and its typed details.

### `replay_complete`

```json
{"type": "replay_complete", "up_to_seq": 1057}
```

Sent once, when replay has reached the `head_seq` announced in `welcome`, even if the last replayed events belonged to threads the client does not follow. Every later `event` frame is live.

v0.1 retains the whole log, so a `reset` is followed by a full replay. Snapshots for resuming beyond retention are an [open question](architecture.md#open-questions).

### `error`

```json
{"type": "error", "message": "not a command frame: Input should be a valid dictionary"}
```

A frame the server could not parse, or a command that failed unexpectedly on the server. `command_id?` names the command the error is for, where the frame had one the server could read: a client settles that command alone as one whose outcome it doesn't know (the server may have carried it out), and where there is none, every command it has sent and not had answered. A command sent again under its id is carried out once. Rejections are not errors: they arrive as `command_result` frames with `ok: false`.

## Client frames: commands

After `hello`, a client sends command frames. Each wraps one command with a client-chosen `command_id`, which correlates it with its `command_result` and is also an idempotency key: the server remembers recent results, keyed by tenant, workspace, sender and `command_id`, and answers a repeated id with the original result, outcome or rejection, instead of running the command again. REST, the WebSocket and MCP share that memory ([Deduplication](#deduplication)).

```json
{"type": "command", "command_id": "c_17", "command": {"type": "post_message", "thread_id": "thr_9", "content": "Draft the plan"}}
```

The command is one of the `Command` models in `artifactr.core`, or `stop_run` or `watch_run`. Ids of anything a command creates (`artifact_id`, `thread_id`, `message_id`, `proposal_id`) may be chosen by the client; they are generated when omitted. A frame that is not a valid command frame gets an `error` frame in reply, and the connection stays open.

| `type` | Fields | Effect |
|---|---|---|
| `create_thread` | `thread_id?`, `title?` | `thread_created` |
| `post_message` | `thread_id`, `content`, `message_id?`, `kind?` (`message`, the default, or `notice`), `model?` (a model's name: up to 128 of `A-Za-z0-9._:/@+-`, starting with a letter or digit; never with a notice) | `message_posted`. A `model` applies when this message starts a new turn: a message that joins a running turn is answered by its model. One its sender may not use (`artifactr:use_model`), or the application doesn't offer, is not refused: the turn answers with the default model, and a notice says so. A server older than the field refuses it as `validation_failed`, so upgrade servers before clients ([ADR-0097](adr/0097-a-message-chooses-the-model-of-the-turn-it-starts.md)). A message starts a run if the thread is idle, steers the running run if there is one and the run acts for the message's author (otherwise the next turn takes it, acting for its author), and answers a paused run's pending requests (declining approvals, with the message as the reason) before resuming it. A message sent as a run ends is taken by the next turn, which that run starts as it releases the thread; the thread's messages are carried out once each, in the log's order ([ADR-0055](adr/0055-turns-from-the-log.md)). A message is a message however it was committed: in a paused thread the oldest one not yet taken is the reply, so post what should not answer as a notice. A message that wouldn't fit under the thread's maximum with a reply, where the turn couldn't make room by itself, is refused as `invalid_state` with `reason: thread_full`, and nothing is posted: `used_tokens`, `message_tokens`, `reply_tokens`, `needed_tokens` (the least maximum that would hold it), `maximum_tokens` and `maximum_source`, `ceiling_tokens`, `model`, `compacting` (whether compacting would make it fit), `automatic`, `automatic_source`, and `ways`, what the sender may do about it: `compact`, `raise_maximum`, `turn_on_automatic` ([ADR-0115](adr/0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md)). A notice does none of these, and the thread's agent is told of it only if the application asks ([ADR-0051](adr/0051-notices.md)). A `message_id` already used in the workspace, by a message or a notice, is `invalid_state`. |
| `set_focus` | `thread_id`, `artifact_ids` | `focus_changed` |
| `set_thread_mode` | `thread_id`, `mode` (`edit`, `suggest`) | `thread_mode_changed` |
| `rename_thread` | `thread_id`, `title`: up to 80 characters as written, never empty, kept as one line with its whitespace folded to single spaces | `thread_renamed`. Whoever may post in the thread may rename it, and is asked as for a `post_message`. The same name as it has records nothing, unless the name stands in, when it is recorded and ends that. `only_if_standing_in?` (the application's own naming sets it) applies it only while the name still stands in, and records nothing otherwise. Over MCP and ACP it is `artifactr.rename_thread`, as `artifactr.set_thread_mode` is; the thread's own agent has no tool for it |
| `set_thread_setting` | `thread_id`, `key` (`compact:auto`, `compact:at`, `compact:how`, `compact:keep`, `context-max`), `model?`: the model `context-max` is for, given for it and nothing else, `value`: `true` or `false` for `compact:auto`, `newest`, `fade` or `words` for `compact:how`, a whole number for the others, or `null` to follow the settings again; always given | `thread_setting_changed`, if it changed anything. One of the thread's own limits, for everyone in it. How it is compacted (`compact:how`) and how much of it stays whole (`compact:keep`) are nobody's to bound ([ADR-0116](adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md)). Past what the workspace allows for another, or what the model can read, it is refused as `invalid_state`, with `reason: above_ceiling`, `key`, `model`, the `ceiling` and its `source` (`workspace`, `model`); a maximum lower than the thread could be compacted to is `invalid_state` with `reason: below_least` and the `least` ([ADR-0115](adr/0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md)); a value the setting never has is `validation_failed`, and a model the application doesn't offer `not_found` ([ADR-0113](adr/0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md)). |
| `compact_thread` | `thread_id`, `note?`, `compaction_id?` | `thread_compacted`: tool results older than the thread's newest turns are left out of what its agent is sent from the next request on, and older turns are replaced by a summary of checked lines and what people wrote in them; they stay whole in storage. `compact:how` and `compact:keep` say how many turns stay, and how. `invalid_state` when there is nothing to clear and no summary was kept, or when another compaction took effect meanwhile ([ADR-0110](adr/0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md), [ADR-0112](adr/0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md), [ADR-0116](adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md)). |
| `edit_summary` | `thread_id`, `of`: the version that was read, by its `compaction_id`, `takes_out?`: lines to take out, by id, `adds?`: lines to add, each up to 400 characters, `compaction_id?` | `thread_compacted` with `change: edited`: from the next request on, the thread's agent reads its summary without those lines and with these after it, as people's own. Only a person may send it, whom `artifactr:compact_thread` allows. A line that isn't there, or is hidden from them, is `not_found`. Anything else that doesn't apply is `invalid_state` with a `reason`: `not_in_effect` (another version is), `not_summarized`, `withheld` (they can read the line's quote alone), `too_many_lines` (people may have added 20) and `no_room` (the chat couldn't take another message, and the edit makes it longer) ([ADR-0117](adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)). |
| `undo_compaction` | `thread_id`, `of`: the version that was read, by its `compaction_id`, `to?`: the version to put back, or none for the messages whole, `compaction_id?` | `thread_compacted` with `change: undone`: from the next request on, the thread's agent reads what it read under that version, or every message. Only a person may send it, whom `artifactr:compact_thread` allows. A version the thread never had is `not_found`. Anything else that doesn't apply is `invalid_state` with a `reason`: `not_in_effect` (another version is), `already` (that version is), and, only where it makes the chat longer, `busy` (a turn is running), `no_room` (the chat couldn't take another message) and `would_compact` (the chat compacts by itself, and would again before its next turn) ([ADR-0117](adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)). |
| `create_artifact` | `kind`, `data`, `artifact_id?`, `thread_id?`, `proposal_id?` | `artifact_created`, or `proposal_created` under the type's write policy |
| `edit_artifact` | `artifact_id`, `base_version`, `patch`, `summary?`, `thread_id?`, `proposal_id?` | `artifact_changed`, or `proposal_created` under the type's write policy |
| `archive_artifact` | `artifact_id`, `base_version`, `thread_id?`, `proposal_id?` | `artifact_archived`, or `proposal_created` under the type's write policy |
| `propose_change` | `change` (a `create_artifact`, `edit_artifact` or `archive_artifact` command), `rationale?`, `proposal_id?` | `proposal_created`, whatever the write policy |
| `respond_to_proposal` | `proposal_id`, `decision` (`accept`, `reject`), `changes?`, `reason?` | `proposal_resolved`, plus the artifact event when accepted. Accepted with `changes`, the edit's summary describes what was applied. |
| `answer_deferred` | `run_id`, `tool_call_id`, `answer` or `approved` | `deferred_answered`. Once every pending request is answered, the paused run resumes. An `ask_user` request takes the schema's `ask_user_answer`: answers per question, or a reply ([ADR-0083](adr/0083-ask-user-asks-questions-with-options.md)). |
| `give_feedback` | `feedback_type`, `target`, `value` | `feedback_given`. The type must be registered and declare the target's kind, the value must validate against it, and the target must exist: an artifact at that version or later, a thread, a run, or a message's thread (and run, if given, in that thread). An `evaluator` actor may only give feedback. |
| `stop_run` | `run_id` | Cancels a run of this workspace that is running in the serving process; `run_ended` with status `stopped`. |
| `watch_run` | `run_id` | Attaches this socket to the run's live frames, starting with what the run has produced so far. WebSocket only. |
| `watch_artifact` | `artifact_id` | Joins the artifact's presence: answered `watching`, with `rights` (`view` or `edit`) and the connection's own `peer`, then the latest presence of each of the others there. Checked as a read of the artifact, a hidden one `not_found` as a missing one, and refused `not_enabled` while an integration that governs it is off. WebSocket only ([ADR-0093](adr/0093-presence-who-has-an-artifact-open-passed-on-and-never-stored.md)). |
| `unwatch_artifact` | `artifact_id` | Leaves it: the others are sent `peer_left`. Answered `recorded`. WebSocket only. |

```json
{
  "type": "command",
  "command_id": "c_18",
  "command": {
    "type": "edit_artifact",
    "artifact_id": "plan_1",
    "base_version": 7,
    "patch": {"kind": "json_patch", "ops": [{"op": "add", "path": "/tasks/t9", "value": {"title": "Write changelog"}}]}
  }
}
```

Every command is carried out by `artifactr.agent.Runner.execute`, whichever transport it arrives on, so it behaves identically everywhere.

### Deduplication

Every surface hands a command with its id to `Runner.execute`, which carries it out the first time the id is seen and remembers the result in the runner's `CommandResults`. A command is known by the tenant and workspace it was sent to, the sender (its actor's participant, so a changed display name does not matter) and its `command_id`; a repeated id returns the first result whatever command it comes with. By default the runner remembers the 10,000 most recent results in its process (`InMemoryCommandResults`), so a retry that reaches another process, or arrives after the result was forgotten, runs again, and so does one that arrives while the first is still being carried out.

Beyond the memory, core refuses a command that creates something with an id already used, as `invalid_state`, whichever process it reaches: `create_thread`, `create_artifact`, `propose_change` and `post_message` ([ADR-0045](adr/0045-a-message-id-is-used-once.md)). A client that chooses those ids and repeats them on a retry gets each command carried out once; `invalid_state` with `reason: already_exists` then means an earlier attempt succeeded. For `post_message` it means the message was posted, but not that its turn ran: if the process that posted it died before starting the turn, the turn never runs. An id the client omits is generated anew each time.

## Presence

A connection that watches an artifact sends where its person is on it, and is sent where the others are, never stored ([ADR-0093](adr/0093-presence-who-has-an-artifact-open-passed-on-and-never-stored.md)).

```json
{"type": "presence", "artifact_id": "d_1", "seq": 12, "base_version": 7,
 "pointer": {"x": 310.5, "y": 88, "tool": "pointer", "button": "down"},
 "selection": ["el_4"], "editing": [{"id": "el_4", "type": "rectangle", "...": "..."}]}
```

- `seq` increases per connection; `editing` holds whole elements, relative to `base_version`: at most 100, a selection at most 500, a frame at most 64 Ki characters of JSON.
- The others are sent `peer_presence`, the same fields with `peer`, an opaque id for the sending connection, and `actor`, as the server resolved it, never as the client said; and `peer_left` when a peer unwatches, disconnects, loses its rights, or is silent for ten seconds.
- A connection sends at most 30 presence frames a second. More, or one past 64 KiB, are dropped, with one `error` a second at most. One for an artifact it doesn't watch is dropped. `editing` from a watch with `view` is dropped, with one `error`.
- Presence never enters the outbox that events go through, so it never closes a connection with 4429: each connection keeps one frame per peer and artifact, the latest, and sends it after any events.
- A watcher's rights are read again every 30 seconds (`artifactr_router(watch_recheck=...)`). Once they are gone, or can't be read, it is sent `peer_left` for everyone there and for itself, and an `error`, and its watch ends. Until then, a person whose access ended keeps seeing the others' pointers and what they are drawing: for up to the recheck interval, plus the workspace's `hidden_refresh` for a restriction, about a minute by default, which is longer than a REST read, refused at once.
- One connection watches at most 20 artifacts, and one artifact has at most 50 watchers; past either, `watch_artifact` is `invalid_state`.
- A connection only for presence says `hello` with `"events": false`: it is welcomed, told replay is complete, and sent no events or live frames.

## Close codes

| Code | Meaning | Client action |
|---|---|---|
| `1000` | Normal closure | none |
| `1001` | Server going away | reconnect and resume |
| `4400` | The first frame was not a valid `hello`, asked for an unsupported protocol version, or asked both to start at the head and to resume; or `resolve_actor` refused it with a 400 | fix or upgrade the client |
| `1013` | Who may read could not be read, as the stream opened or for a few checks in a row (the grants store was down) | reconnect and resume |
| `4401` | Unauthenticated, at the start or when the stream asks again: its token has ended or was turned off | get a fresh token, reconnect and resume; if there is none, sign out |
| `4403` | The actor may not open this workspace, or read its log or runs, or a chat the client follows; or `resolve_actor` refused it with `Forbidden` | stop |
| `4408` | `hello` not received in time | reconnect |
| `4429` | The client did not read frames fast enough: its outbox overflowed with events, results or errors, or left a run's live frames no room for 30 seconds | reconnect and resume |

A stream asks again who may read it, about every 30 seconds (`artifactr_router(stream_recheck=...)`, spread so that connections do not ask together; [ADR-0126](adr/0126-a-stream-asks-again-who-may-read-it.md)). It resolves who is asking from the same connection again, opens the workspace as it did at the start, and reads the log's head and each chat the client follows. A right that is gone ends the connection (`4401`, `4403`), with nothing more sent after it was found: what waits in the outbox is dropped. A right that could not be read is tried again after five seconds, and three failed reads in a row end it with `1013`, as a read that fails as the stream opens does. A close reason is at most 123 bytes, cut at a character's edge, so that the code always arrives. `stream_recheck=None` turns the asking off. A chat that is no longer there for the person, as one they may not read is not, is no longer followed, and the stream goes on.

## REST

REST mirrors the commands and exposes reads; `artifactr.fastapi.artifactr_router` serves both. Command bodies are the same `command` frames as over the WebSocket.

| Method and path | Purpose |
|---|---|
| `GET /v1/workspaces?after=&limit=` | A page of the caller's tenant's workspaces that it may open: an array of ids ordered by id, after `after`. A page shorter than `limit` (100 by default) is the last. The document gives `limit` a minimum of 1, and a lower one is 422. |
| `POST /v1/workspaces/{workspace_id}/commands` | Submit one command frame; the response body is its `command_result`. |
| `GET /v1/workspaces/{workspace_id}/artifacts?kind=&include_archived=` | List artifacts. |
| `GET /v1/workspaces/{workspace_id}/artifacts/{artifact_id}` | The current `Versioned` artifact: `id`, `kind`, `version`, `data`, `updated_by`, `archived`. |
| `GET /v1/workspaces/{workspace_id}/artifacts/{artifact_id}/revisions` | Revision history. Each revision has the `trace_id` it was committed in, when it was traced, and `at`, when it was committed: its events' `ts`, stamped by the storage that saves it; `null` on a revision saved before revisions were dated. |
| `GET /v1/workspaces/{workspace_id}/events?after_seq=&before_seq=&thread_id=&limit=&last=` | A page of the log, as envelopes, oldest first: the window `after_seq < seq < before_seq` (to the head without `before_seq`), for the threads `thread_id` names (it may repeat, and filters as `hello`'s `threads` does), and of those the first `limit` or the last `last`. `last` is the tail of the log; `last` with `before_seq` set to the oldest `seq` a client has pages backwards. Both `limit` and `last`, or a negative number or one past 2<sup>63</sup> − 1, is `validation_failed`. |
| `GET /v1/workspaces/{workspace_id}/threads` | Every thread. |
| `GET /v1/workspaces/{workspace_id}/threads/{thread_id}` | A thread's mode, focus and own limits, and the person who started it. |
| `GET /v1/workspaces/{workspace_id}/threads/{thread_id}/context?model=` | How full a thread is for the model its next message asks for (`model`, as `post_message` names it; leave it out for the agent's own): the window the host gives that model, or unknown; what the thread's last counted request used; an estimate of the messages since, with what a compaction, its undo or someone's edit of the summary changed; and their sum and its fraction. `changed_tokens` is the part of that by edits and undos, below 0 where they took out more than they added ([ADR-0117](adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)). `basis` says whether it is `measured`, `not_measured` (no request yet, so no sum), `other_model` ([ADR-0108](adr/0108-what-a-model-holds-and-how-full-a-chat-is.md)) or `uncounted` (requests were answered and their provider counted none, so there is no sum and no fraction, and `estimated_tokens` is of the messages since the last of them only; nothing is compacted or refused by it, [ADR-0120](adr/0120-a-request-its-provider-didnt-count-leaves-a-chats-size-unknown-and-the-chat-says-so.md)). `limits` are those in effect, the same for everyone in the thread ([ADR-0113](adr/0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md)): `compact_auto`, `compact_at` (in percent, and in `tokens`), `compact_how`, `compact_keep` and `context_max`, each with its `value`, its `source` (`chat`, `starter`, `workspace` or, for the maximum, `model`), and the `workspace`'s own value, which bounds it, but for `compact_how` and `compact_keep`, which nothing bounds ([ADR-0116](adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md)); the maximum's `ceiling` is the most anyone in the thread may set, and its `value` is `null` where nobody set one and the window isn't known. `model` is the name the maximum is kept under. `unread` is true while the settings can't be read: `compact_auto` is then off though nobody turned it off. `fraction_of_maximum` is how full the thread is of the maximum in use, beside `fill`'s, of the window. It has the access of reading the thread and the log, and no command. |
| `GET /v1/workspaces/{workspace_id}/proposals?status=` | Proposals, pending by default. |
| `GET /v1/workspaces/{workspace_id}/runs/{run_id}` | A run, with any requests it is paused on. |

Authentication is the host's: `resolve_actor(request)` returns the tenant and actor, or raises `Unauthorized` (401). The `authorize(tenant, workspace, actor, access)` hook of the application's `Workspaces` is asked for every request: for opening the workspace, then for each action the request takes ([ADR-0056](adr/0056-access-asked-in-every-workspace-method.md)). Listing workspaces asks `artifactr:read_workspaces` with no workspace, then `artifactr:open` in each workspace, and leaves out those refused ([ADR-0058](adr/0058-a-tenants-workspaces-listed-by-what-each-actor-may-open.md)). A refusal is 403, whose `detail` is the `forbidden` rejection, as for every other rejection a read raises; over the WebSocket, a command it refuses has a `forbidden` result.

Rejections map to HTTP status codes (`artifactr.fastapi.STATUS_CODES`): `version_conflict`, `invalid_state` and `not_enabled` → 409, `validation_failed` and `patch_failed` → 422, `not_found` → 404, `forbidden` → 403. `watch_run`, `watch_artifact` and `unwatch_artifact` over REST are rejected as `invalid_state`. A NUL character in any string, an id, a name or a command's text, is `validation_failed` on every surface and every storage, before `authorize` hears it ([ADR-0061](adr/0061-a-nul-character-is-refused-at-the-boundary.md)).

## MCP mapping

External agents connect over MCP (`artifactr.mcp.ArtifactrMcp`) with the same authority as any other actor. The host's `resolve(ctx)` returns the client's tenant and `ExternalAgentActor`. The same `authorize` hook as REST's is asked on every tool call, resource read and resource subscription, for each action it takes. Every tool goes through the same workspace rules and `Runner`.

| MCP | artifactr |
|---|---|
| Resource template `artifactr://{tenant_id}/{workspace_id}/artifacts/{artifact_id}` | The artifact's current `Versioned` JSON. Only readable by clients of that tenant, and only if `authorize` allows them `artifactr:read_artifacts`. |
| `subscriptions/listen` and resource-updated notifications | Published for `artifact_created`, `artifact_changed` and `artifact_archived` in every workspace a client has used, through the server's `SubscriptionBus`. A `listen` request that names an artifact of another tenant, or one `authorize` refuses, fails as a read of it would. |
| Tool `list_workspaces` | `GET /v1/workspaces`, one id per line. |
| Tools `list_artifacts`, `read_artifact`, `create_artifact`, `edit_text`, `edit_artifact`, `archive_artifact` | Artifact commands and reads. `list_artifacts` takes REST's `kind` and `include_archived`. The edit tools take an optional `base_version` (required for `edit_artifact`) and `propose` with `rationale`. |
| Tool `list_revisions` | `GET .../artifacts/{artifact_id}/revisions`, as JSON lines. |
| Tools `list_proposals`, `respond_to_proposal` | Review others' proposals. `list_proposals` takes REST's `status`, `pending` by default. |
| Tools `list_threads`, `get_thread` | `GET .../threads` and `GET .../threads/{thread_id}`, as JSON lines and JSON. |
| Tool `post_message` | A message in a thread, handled like any other: it starts, steers or answers the thread's agent. The reply names the run it started. `kind="notice"` posts a notice, which starts no run. `model` names the model to answer with when the message starts a new turn, as the command's `model` does ([ADR-0097](adr/0097-a-message-chooses-the-model-of-the-turn-it-starts.md)); with a notice, or a name outside the command's pattern, the tool is refused. |
| Tool `get_run` | `GET .../runs/{run_id}`, as JSON. |
| Tool `give_feedback` | Feedback of an application's type on an artifact version, a thread, a turn or a message. |
| Tool `read_events` | `GET .../events`, as JSON lines, with its window, `threads` and tail. It returns 50 when given neither `limit` nor `last`. |

Every tool that changes something (`create_artifact`, `edit_text`, `edit_artifact`, `archive_artifact`, `respond_to_proposal`, `post_message`, `give_feedback`) takes an optional `command_id`, the command frame's idempotency key: a retry with the same id returns the first result ([Deduplication](#deduplication)). The MCP request id cannot serve, since a retry is a new request.

Rejections are returned as tool errors carrying the rejection's message. An action `authorize` refuses is a tool error too, carrying the message of REST's 403, such as `artifactr:open is refused in this workspace`.

A resource read of an artifact that does not exist, of another tenant, or one `authorize` refuses fails with the JSON-RPC error `INVALID_PARAMS` (`-32602`), as the MCP SDK reports a missing resource, and a `subscriptions/listen` request that names one fails the same way. The error's `data` holds the `uri` and the `rejection`, the same object as REST's error body, so a client can tell `not_found` from `forbidden`. `INTERNAL_ERROR` means only that the server failed.

```json
{"code": -32602, "message": "artifact plan_9 does not exist", "data": {"uri": "artifactr://acme/ws_1/artifacts/plan_9", "rejection": {"type": "not_found", "message": "artifact plan_9 does not exist", "entity": "artifact", "id": "plan_9"}}}
```

## Versioning and schema

- The protocol identifier is `artifactr.v1`, also accepted as the WebSocket subprotocol. Within v1, changes are additive only: new optional fields and new event types. Clients must ignore unknown fields and keep unknown event types as opaque envelopes, since they still carry a `seq`.
- Breaking changes get a new subprotocol, `artifactr.v2`, served alongside v1 during migration.
- The JSON Schema for every frame is generated from the Pydantic models (`TypeAdapter(...).json_schema()`) into `schemas/artifactr.v1.json` and checked in. CI fails if it drifts. Clients generate their types from it, for example with `json-schema-to-typescript`.
