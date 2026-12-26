# ADR-0110: Compaction clears old tool results once, and every request reads the cut

**Status:** Accepted, amended by [0117](0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md) (the mark a file is told under, and what the count of a turn that was running has)
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

The first slice of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s compaction ([#1423](https://github.com/alexnodeland/lattice/issues/1423)). It builds one thing: a person asks for a chat to be compacted, and from the next request on the model is sent one short line in place of each old tool result. No automatic trigger, no `compact:*` setting, no summary, no undo and no portal: each is a later pull request.

## Context

A model provider's prompt cache keeps a request's start for as far as it is identical, and llama.cpp reuses the longest common start ([ADR-0109](0109-each-request-starts-with-the-whole-of-the-last-one.md)). A compaction has to change the start of what is sent, so it costs the cache once. What must never happen is that it costs it again: a compaction whose output differs a little between two requests, by a time or a count, or whose cut is worked out afresh each time, would make every request start differently from the last.

The other limit is what people said. A thread keeps every message, and the studies behind RFC-0018 found that clearing old tool results solves about as many tasks as the full history does. Clearing touches nothing that a person or the agent wrote: not a prompt, a reply, a call's arguments or an answer to a question.

## Decision

**A compaction is a fact on the log, and the thread holds the one in effect.**

- **`thread_compacted`** carries `thread_id`, `compaction_id` (`cmp_…`), `clears_to`, `form` (1), `tokens_before`, `tokens_after` and `note`. Who asked is the envelope's actor. `Thread.compaction` is the latest, or `None`, so whoever reads the thread has it with no other read.
- **`clears_to` is the timestamp of the last tool result cleared.** Each result is saved with a timestamp of its own, and an aware datetime names a place inside a turn. A chunk's `seq` can't: a turn is one chunk. A message's index can't either, since pydantic-ai merges neighbouring messages, and a tool call's id can't, since local servers reuse them.
- **The tokens are estimates** from lattice-core's `estimate_tokens` over the messages as sent, without instructions and tools, and without the artifacts a request shows again. They are never a provider's count.

**`cleared(messages, compaction)` is what every request does, and it is pure** (`artifactr.agent.compaction`, beside `shown.py`).

- A `ToolReturnPart` at or before `clears_to`, whose content as sent is longer than the line that replaces it, becomes `[The result of <tool> was left out to make room.]`. The part keeps its tool's name, its call's id, its timestamp and its metadata, so every call is still paired with its result, and `Enforced`'s taint, which goes by the tool's name, still counts it. A test holds that with a tainting tool.
- The line has no counts, no times, and no tool named that might not exist: nothing that could differ between two requests. `form` is part of the cut, and a wording is never edited: a later one is form 2, so that an old chat's start is never rewritten. A form this version doesn't know reads as the first.
- What `ask_user` and `ask_form` returned is people's words, and is never cleared. They are named in one constant, `PEOPLES_WORDS`; `ask_form` is artifactr.ui's, which the agent layer can't import, so a test in `tests/ui` holds the name.
- Calls' arguments, replies, prompts, notes and retries stay as they are.
- A copy is returned. The messages the run holds, `new_messages_json()`, `load_history` and `Workspace.history` stay whole, and a test holds each.

**What it was shown of artifacts goes by its own coordinate, not by the clock.** A piece that says "the lines that changed since version 3" needs its whole, and "As read_artifact returned it to you" needs the very result now cleared. So the mark that [ADR-0109](0109-each-request-starts-with-the-whole-of-the-last-one.md) saves with each piece also names the compaction in effect when the piece was told, none before the first, and none in the marks of a chat from before this change. `cleared` drops every artifact piece whose mark names another compaction than the one in effect. `shown()` then finds those artifacts unshown, and the capability tells each whole, once, at the end, under the new compaction's id. The pieces about the thread's mode and the agent's proposals stay: they say nothing of a result. Where a kept turn holds a whole `read_artifact` result of the artifact as it is, it is the whole, and the piece says so as before.

**One place.** `ArtifactWorkspace.before_model_request` reads the thread once, then applies `cleared`, then `without` (what is hidden from whom the turn acts for), then `shown`, to the request's messages only. A compaction made during a run holds from that run's next request, because each request reads the thread. `returned(...)` runs over the cleared messages, so it can't find a result that was cleared.

**The command, and where the cut is worked out.**

- **`CompactThread(thread_id, note="")`** is a core command with a `compaction_id` it names, as every command names what it creates. It is in the catalog as `artifactr.compact_thread` (REST, MCP and portr have it from there), gated by the new action `artifactr:compact_thread`, which grantr's editors hold: whoever may write in the chat.
- **The cut is worked out by `Runner.compact`,** in the agent layer, from the thread's saved history. Core is sans-IO and doesn't read the history, the workspace layer can't import pydantic-ai, which parses it, and a client must not be able to name the cut. `Runner._carry_out` already splits `send`, `answer` and `stop_run` from a plain commit for the same reason: a command that needs more than state. `Workspace.commit(command, cut=)` takes the result, and core's `commit` refuses a `CompactThread` with none (`invalid_state`).
- **Core checks the cut inside the transaction:** it must reach later than the compaction in effect. A second compaction that raced the first, or that would clear nothing new, is refused whatever the runner read.
- **The runner asks before it reads:** the thread (a hidden or missing one is `not_found`, as elsewhere), then `artifactr:compact_thread`, then the history, since `Workspace.history` of a thread the caller can't read is empty and would turn a refusal into "nothing to clear".
- **A turn** is a run: a saved chunk is a run segment, and one whose first request carries tool results answers what a paused run asked, so it belongs to the turn before it. The results of the newest two turns stay whole, so an open question or approval keeps its whole turn. The cut is the newest timestamp older than the first kept result among those a request would leave out, so it never reaches into a kept turn, even if timestamps ran backward.
- **Refusals** are `invalid_state` with a plain reason: no tool result is older than the newest two turns, or nothing is left to clear since the last compaction.

**A run that is active or paused.** The command is taken. Clearing keeps every call paired with its result, so a paused run's answer still matches, and a pending approval is still the one the call paused for. What a run saved before it ended is the history the cut is worked out from, so a run's own results, which come after it, are never cleared by a compaction made while it runs.

**How full it is afterwards.** The last counted request holds the instructions and the tools, which no estimate of the messages does, so it stays the basis. `thread_usage` takes off what the compaction estimated it took out, `tokens_before` less `tokens_after`, until a request is counted again, and `estimated_tokens` is then below 0. The estimate can be well over in some languages, so the whole is never put below the messages the compaction left. With no request counted, those messages are all that is known, and the chat is `not_measured`, as [ADR-0108](0108-what-a-model-holds-and-how-full-a-chat-is.md) says. A run that began before the compaction and ended after it counts as a request after it. If its last request was in fact sent before, the figure is high, the safe side.

**No migration.** A thread is stored as a JSON body, and `Thread.compaction` has a default, so a stored thread from before reads as having none. The event is in the log's JSON as every event is. The storage contract tests keep an aware `clears_to` and a compaction round trip on SQLite and PostgreSQL.

## Options considered

| Option | Why not |
|---|---|
| **pydantic-ai's `ProcessHistory`** | It replaces the run's messages too, so the cleared text would be what the thread saves, and nothing could be put back. The hook changes the request alone. |
| **Rewriting the saved history** | That deletes what was said, and a later summary or undo would have nothing to read. |
| **Working the cut out in each request** | Costs a read of the history in the hot path, and lets the cut move as results arrive: the start would differ between two requests. |
| **A cut by `seq`, message index, or call id** | A turn is one chunk; neighbouring messages merge; local servers reuse call ids. |
| **The line saying how to read it again, or how many tokens it was** | The first names a tool that may not exist where the thread is read, and RFC-0018's own sketch left it to later; the second makes the line differ between chats for no reason. Counts and times are the first things that would change a request's start. |
| **Core reads the history** | It is sans-IO. The cut as a field a client sends is worse: a client could clear what it should not. |
| **Recording the compaction as a run's fact (`record`)** | That asks `artifactr:record`, the runner's own action, not whoever asked. |
| **Dropping artifact pieces by their timestamp** | Whether a piece needs a result that was cleared isn't a matter of the clock: a piece told after the cut can still say "as read_artifact returned it" of a result before it. The id of the compaction in effect is the coordinate that decides it. |
| **Clearing the active run's own results too** | A run still needs them, and the cut would move with every request. |

## Consequences

- A prompt cache is lost once for each compaction and then kept. The gate in `tests/agent/test_shown.py` compares the bodies as sent over a thread, for a compaction between turns and one during a run, and for two in a row: exactly one request in each starts differently from the last, and every other starts with the whole of the one before it.
- A thread's artifacts are shown whole again at the end of the first request after a compaction, so that request is longer by their size. A thread with many followed artifacts pays for them once.
- `tokens_before` and `tokens_after` count the messages alone, and leave out those, the instructions and the tools. Until the next request is counted, a chat's size is low by the artifacts shown again.
- A tool result shorter than its line stays: the line would be longer.
- A tool's result timestamp is the time it was created, on the process that ran it. Hosts whose clocks disagree could place a result on the wrong side of the cut; the cut never reaches a kept turn's own first result.
- A result that is a cleared line when the agent comes to rely on it can't be re-read except by calling the tool again. RFC-0018's `read_conversation` is a later slice.
- Harder: a form's wording is permanent once chats have it.

## How this differs from RFC-0018's sketch

The RFC remains the plan; the first slice differs in these ways, and the RFC is not edited (its Tracking is ticked when the slices are done).

- `clears_to` is a timestamp, where the sketch has a `HistoryPosition`, and there is no `summarizes_to`, `summary`, `carries`, `causes`, `model` or `replaces` yet.
- The line names the tool and nothing else. The sketch says it should say how to read the result again; no tool is named for that until one exists.
- `load_history` isn't shortened. The sketch had it build what the model is sent, which would give a run's saved history the cleared text.
- The cut is worked out by the runner, once, and recorded, which the sketch left open.

## Amendment (2026-12-24): a summary beside the clearing

[ADR-0112](0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md) adds a summary of the older turns to this command and event. What this record decided about clearing holds. These three points change:

- **A cut may clear nothing.** `Cut.clears_to` is `None` where no result is left to clear but a summary kept lines; the compaction's `clears_to` is then the one in effect, or the epoch, which no result is as old as. The command is refused (`invalid_state`) only when it would neither clear nor summarize anything.
- **Core checks more than "later".** The cut carries the id of the compaction in effect when it was worked out, and core refuses it, "another compaction took effect while this one was being written", if the thread's is another: the runner asks a model for the summary outside any transaction. A cut that clears but doesn't reach later than the one in effect is still refused as before.
- **The tokens** `tokens_before` and `tokens_after` count the messages as a request sends them, the summary message included.
