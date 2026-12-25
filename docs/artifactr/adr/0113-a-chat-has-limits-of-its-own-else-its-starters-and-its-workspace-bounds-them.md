# ADR-0113: A chat has limits of its own, else its starter's, and its workspace bounds them

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** Alex Nodeland

[RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s [amendment](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts) ([#1423](https://github.com/alexnodeland/lattice/issues/1423)) in artifactr. Three pull requests carry it out, and this record covers them all, so that the second and the third have a frame:

| Part | What it is | State |
|---|---|---|
| 1 | A chat's own limits, one function that says which are in effect, and the context read that answers them | Built with this record |
| 2 | Compaction by itself before a turn, and refusing a message when the chat is full | Decided here, not built |
| 3 | Making room inside a running turn | Framed here, not built |

After part 1, nothing compacts by itself and no message is refused.

## Context

Three settings say how long a chat may get: `compact:auto`, whether lattice compacts it by itself; `compact:at`, at what percent of its maximum; and `context-max`, the most tokens it may use, for each model. Their layers down to a person are built: the kinds and the registry in lattice-core ([lattice ADR-0051](../../adr/0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md)), and the store in grantr ([grantr ADR-0044](../../grantr/adr/0044-a-persons-own-settings-stored-per-tenant-read-and-set-only-by-the-person.md)). Nothing read them.

A chat isn't a person, though. Several people and an agent may write in one, and the model is sent one conversation, so there can be only one set of limits for it. The RFC decided whose: those of whoever started it, which anyone who may write in it can change for that chat. The settings' layers can't hold that. A chat's value may be above its starter's, and a layer only narrows.

## Decision

### Part 1: which limits are in effect

**1. A chat's own values are on the thread, with who started it.**

`Thread.settings` is a `ThreadSettings`: `compact_auto`, `compact_at` and `context_max`, a number for each model that has one, each unset until someone sets it. `Thread.started_by` is the person who started the chat, or `None`. A thread's row holds its body as JSON, so the schema doesn't change.

**Only a person who started it themselves is its starter.** A chat that a rule, the application or an agent started has none, and follows its workspace. An external agent, such as an MCP client, is an agent here too, even one that carries a person's token (`on_behalf_of`): an agent's own runs and code sessions reach the catalog in that same shape, and artifactr can't tell one from the other.

**2. One command changes one value.** `set_thread_setting` takes `thread_id`, `key`, `model` (for `context-max`, and only there) and `value`, where `null` follows the settings again. `value` must be given, so leaving it out unsets nothing. One at a time, because two people who change different ones must not undo each other's. It records `thread_setting_changed` with what the value was set to, and only if something changed. A person's own setting never says that much, in grantr's audit log or anywhere else; a chat's is everyone's in it.

Its action is `artifactr:set_thread_setting`. An editor holds it, as it holds `artifactr:compact_thread`. It is in the catalog as a tool, as compacting is, so an MCP client or a code session whose person may do it can.

**3. The workspace bounds it, and not the starter.** Someone who may write in the chat may set a value above its starter's, up to what the workspace allows, and may turn automatic compaction on where only the starter had turned it off. No one goes past the workspace, or past what the model can read.

- **It is refused as it is set.** The refusal is `AboveCeiling`: `invalid_state`, with `reason: above_ceiling`, the `key` and `model`, the `ceiling`, and its `source`, `workspace` or `model`. So a page can say why without reading its words.
- **It is clamped as it is read, too,** since a workspace may narrow later. One function, `ceiling_of`, is behind both.
- **The ceiling is the workspace's own,** asked for with no person. It never says what the starter set.

**4. One pure function says what is in effect.** `limits_in_effect(chat, model=, starter=, workspace=, window=)` is in `artifactr.core`, over plain values. For each limit it is the chat's own value, else the starter's, else the workspace's, and never past the ceiling. Each says its `source`: `chat`, `starter`, `workspace`, or, for the maximum, `model`.

- **`starter` is said only where theirs differs** from the workspace's. The port doesn't say which layer answered, and where the two are equal there is nothing to tell.
- **Unknown stays unknown.** With no maximum set and a window nobody knows, there is no maximum: `null`, with no source. It is never 0 and never a guess. A maximum that is set also serves a model whose window isn't known.
- **The start in tokens is said beside its percent:** the fewest that reach it. It is said when automatic compaction is off, too.

**5. One object gathers what it needs.** `Limits` is given to `Workspaces(limits=...)`: the settings' port, the application's `context-max`, what each model can read (ADR-0108's `window_of`), and the host's name for the agent's own model. The last is there because a message that names no model is answered by the agent's own, and `context-max` keeps its maximum under a name. `Workspaces` holds the object, so that the command, the context read and, in part 2, the runner can't disagree.

- **The port may be missing, or not know a key.** `PersonSettings.values` raises for the whole call when it doesn't know one key. Each key is then asked for alone, and one the port doesn't know has lattice-core's default. An application that gives no settings has every default, and no maximum but the model's. docplan is one, and a test holds it so.
- **The application's `context-max` is an argument of its own,** because the port answers values and can't say which models or which numbers the setting takes. Without it no maximum can be set for a chat; what the port answers for the workspace and the starter still holds.

**6. The context read says it.** `GET .../threads/{id}/context` gains `limits` and `fraction_of_maximum`. `limits` has each value in effect, its source, the workspace's own value, and for the maximum the ceiling. `fill` keeps its meaning, of what the model can read; `fraction_of_maximum` is of the maximum in use. Both are additions.

The answer is the same for everyone in the chat, since it follows the starter and never the reader. So the starter's value can be seen by others where it is the one in effect, which the owner decided. Nothing else of the starter's settings shows: where the chat has a value of its own, or the workspace's clamps it, theirs is nowhere in the answer.

**7. Chats that exist are filled once.** Migration 0007 reads the actor of each thread's `thread_created` and writes `started_by`, by the same rule as a new thread. A chat whose event isn't in the log keeps none, and follows its workspace. It is the first data migration since row-level security ([ADR-0066](0066-row-level-security-under-the-scoping.md)). The tables' owner, which the migrations run as, isn't held by the policies. A role that is would see no rows, change nothing and record the migration as done; so it turns `row_security` off, which makes PostgreSQL refuse such a role instead. That holds to the end of `migrate`'s one transaction, for any migration after it too.

**8. None of it changes what a model is sent.** The agent isn't told of a chat's limits, and `thread_setting_changed` isn't among the notes it reads. A test has the same chat twice through a real client, once with a limit changed between turns, during one and while one waits, and compares the requests byte for byte.

### Part 2: compacting by itself, and a full chat

**9. It runs as the turn's agent, acting for the turn's author, once the turn's model is resolved.** Not as the runner or the application, for two reasons. The request for a summary has to start as the chat's last one did, or the prompt cache is lost once more than it need be ([ADR-0112](0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md)); and the model must not read what is hidden from the person it acts for ([#1677](https://github.com/alexnodeland/lattice/pull/1677)). It is before the turn's first request, so that request is the one whose start changes.

**10. It starts where the chat's size reaches the start in effect,** as this record's function says both, and only if it is worth it. **Worth it** is all of:

- the cut would move: a turn has aged past the newest two since the compaction in effect;
- by ADR-0110's estimate it leaves the chat at least a tenth of the maximum below the start. A compaction loses the prompt cache once. One that frees less has the next turn or two ask for another, and each loses it again;
- the same cut hasn't been tried already. One that came to nothing (the summary failed, or no line of it was kept, and there was nothing to clear) is not tried again until the cut moves. Part 2 keeps the last cut tried on the thread, since another process may take the next turn.

The first two are worked out from the saved history. No model is asked, so a chat that stays above its start costs nothing for each turn.

**11. What a size is good for depends on who measured it.**

| The size | Starts a compaction | Refuses a message |
|---|---|---|
| Measured by the model that will answer, plus the estimate of what was said since | Yes | Yes |
| Measured by another model | Yes | No |
| Not measured yet | No | No |
| Any, with no maximum known | No | No |

Another model's tokenizer counts the same text differently, by tens of percent for some text. To compact a little early or late by it does no harm. To refuse a message by it could stop a chat that fits, and nothing would ever correct it, since no request would be made to measure it. The turn is let through, and its first request gives the model's own figure. If that request is itself too long, the provider's refusal ends the turn, with the same reason as a full chat.

**12. A full chat refuses the message before it is committed.** It is full where its size is at its maximum, and automatic compaction is off or has nothing left that is worth it. The refusal is typed: `invalid_state`, with a `reason` of its own, the tokens used, the maximum, whose it is, and the model, so that the page can keep the message in its box and offer what helps. A notice is never refused, and neither is a message that joins a running turn: a smaller maximum is judged before a turn starts.

Where a turn is found full only after its message is in the log (two messages at once, or a maximum lowered meanwhile), the runner takes the log past it with a notice that says why, as `_refused` does for a model it may not use. Without that the same turn would be planned again forever.

**13. A compaction's event records the maximum and the start it went by,** and that it was automatic. A later change of either doesn't change what an old one says.

### Part 3: inside a running turn

**14. Only the model's own window stops a running turn, never a smaller maximum.** When a turn's next request would pass what the model can read, the results of its own earlier calls are cleared as ADR-0110 clears older turns', if automatic compaction is on. If it is off, or that isn't enough, the turn ends, what it did is kept, and it says that the chat is full. How much of a running turn stays is part 3's to decide.

## Out of scope

- **`compact:keep`,** how much stays whole. The newest two turns do, as now.
- **The least a maximum may be.** The RFC says a maximum has a floor: what the instructions, the tools and the newest turn take. Refusing a smaller one needs a measured chat, and matters once a full chat refuses a message, so it is part 2's. Until then a maximum may be as low as the application's `context-max` allows, which is 1 unless it says otherwise.
- **The portal.** Its client has the new types and reads a thread again after `thread_setting_changed`. Nothing shows or sets a chat's limits yet.

## Options considered

### Option A: The chat's values on the thread, bounded by the workspace (chosen)

| Dimension | Assessment |
|---|---|
| Who sees what | The same limits for everyone in the chat |
| Where it lives | With the chat, in its log and its row; the settings' store knows nothing of chats |
| Cost | Two reads of the settings for each question: the workspace's, and the starter's |

### Option B: A chat as a layer of the settings, below the person

Rejected. A layer only narrows, so no one could raise a chat above what its starter chose, which the owner decided they may. grantr would also have to hold a row for each chat, and know who may write in it.

### Option C: The reader's own settings

Rejected. Two people in one chat would see different figures for it, and what the model is sent would depend on who wrote last.

### Option D: Copy the starter's values onto the chat as it starts

Rejected. The RFC has a chat follow its starter's settings as they are now, and a copy would keep the old ones.

### Option E: Count an external agent's person as the starter

Not chosen, and open to change. A chat a person starts through their own MCP client then follows their workspace and not them. Counting them would also count every chat an agent's run starts while it acts for a person, which the RFC says follows the workspace. To tell the two apart, the actor would have to say which it is.

## Consequences

- An application passes `Workspaces(limits=Limits(...))` to have any of it but the defaults. The template does, with `context-max` over the models it offers.
- `window_of` on `artifactr_router` still works, for how full a chat is. Given there alone, it isn't known as a limit is set, so a maximum above the model's window is then only clamped as it is read. Give it to `Limits`.
- The context read asks the settings twice for a chat a person started, in one call each. A port that doesn't know `context-max` costs four calls each time, one that fails and one for each key, which matters more once every turn asks. Declaring `context-max` avoids it. With no port the calls are to a table in memory.
- While processes of an older version still run, one that saves a thread drops the two new fields, as it doesn't know them. That chat then follows its workspace, and the limits set for it are lost. Deploying the servers together avoids it.
- Where the settings can't be read, `compact:auto` answers off (lattice ADR-0051), so turning it on for a chat is refused as if the workspace had it off, until they can be.
- A chat's maximum is kept by the model's name. A model that is renamed, or no longer offered, leaves its number unused; it can still be unset.

## Action items

1. [x] Part 1.
2. [ ] Part 2: compaction before a turn, a full chat's refusal, and the least a maximum may be.
3. [ ] Part 3: making room inside a running turn.
