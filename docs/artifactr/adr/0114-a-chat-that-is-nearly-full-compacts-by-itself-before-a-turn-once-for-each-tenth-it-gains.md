# ADR-0114: A chat that is nearly full compacts by itself before a turn, once for each tenth it gains

**Status:** Accepted, amended by [0117](0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md) (its mark starts afresh after an undo)
**Date:** 2026-12-25
**Deciders:** Alex Nodeland

[RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s [amendment](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts) ([#1423](https://github.com/alexnodeland/lattice/issues/1423)) in artifactr, the first half of its second part. [ADR-0113](0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md) said what a chat's limits are, and nothing acted on them. Now two of them do: whether a chat is compacted by itself, and at what percent of its maximum. No message is refused yet, and nothing makes room inside a running turn.

## Context

A chat that outgrows its model fails the turn, and until now the way out was for someone to compact it ([ADR-0110](0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md), [ADR-0112](0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md)). lattice knows how full a chat is ([ADR-0108](0108-what-a-model-holds-and-how-full-a-chat-is.md)), so it can do it as the next turn starts.

What makes that hard is what each compaction costs. It loses the prompt cache once, and a summary asks a model for as much as a whole request. When someone asks for one they see what came of it; one that nobody asked for can go wrong at every turn, and nobody would know why the chat got slow and dear. So most of this record is about when *not* to.

## Decision

**1. The chat's setting asks for it, and it is a step of the turn.** On demand asks `artifactr:compact_thread` of the person. By itself it asks nothing of whoever's turn it is: someone who may post and not compact would have a chat that fills up. The Runner commits it, and is asked `artifactr:record`, as it is for whatever else it records of a turn. So the actor of the event is the Runner.

- A command's action is its type ([ADR-0056](0056-access-asked-in-every-workspace-method.md)), and this is the one exception. The cut decides: one with `automatic` asks `artifactr:record`, one without asks `artifactr:compact_thread`. ADR-0110 didn't record a compaction under `record` because that asks the runner's own action and not whoever asked for it. Here nobody did.
- No surface takes a cut: `compact_thread` has no field for one, and REST, the WebSocket and the catalog refuse a command with a field it doesn't have. So only code in the application's process can say that a compaction was automatic, and only as an actor who may record a turn.
- It is asked before a model is, and again at the commit. An application that refuses its Runner `artifactr:record` still has turns, whose steps the agent records for their author. There this fails before anything is spent, which is logged as an error, and the turn goes on.

**2. What the model reads is what the turn's author may see, and it is the turn's own model.** The request for the summary is made as the agent acting for that author, by the code that serves on demand, so the same rules hold: what is hidden from someone is in nothing they are sent or shown, and what is hidden from the author is named, to whoever may see it, as left out (ADR-0112 and its amendment). The event's actor no longer says for whom a summary was written. `automatic.run_id` names the run, and the run's `run_started` says whom it acts for.

**3. It happens as a turn begins, after `run_started` and before the turn's first request.** A run that is on the log can be stopped, and stopping it stops both. If a stop came earlier, the message would still wait and the turn would start again. A run that goes on after an answer isn't a new turn, and is left alone. So is a run that no `Runner` started.

**4. It is due where the chat is known to be that full.** `compaction_due` is a pure function of the context read: automatic compaction is on, there is a maximum, a request has measured the chat, and what it used, with the new message, is at or above the start. A size measured by another model counts. Its tokenizer counts the same text differently (by how much wasn't measured), and compacting a little early or late does no harm. Where any of it is unknown, nothing happens, and settings that can't be read answer off.

**5. It has to be worth a tenth of the maximum.** One constant, `TENTH`, is behind all three rules:

- **It must leave the chat a tenth of its maximum below the start,** by ADR-0110's estimate. One that frees less has the next turn or two ask for another, and each loses the cache.
- **A summary that was asked for is kept if it frees a tenth,** even where it leaves the chat less than a tenth below the start. It is paid for, and what it frees is as much as the rule is about. One that frees less, because the model wrote too much, isn't kept.
- **A model is asked again only once a tenth of the maximum has grown old since it was last asked,** whatever came of it. "Grown old" is what has passed out of the newest two turns and isn't summarized. The first design asked that the same cut wasn't tried already, but each finished turn moves the cut, so a chat whose summaries always fail would have paid for one at nearly every turn. Where the next message wouldn't fit at all, ADR-0115 has other rules for this and the one above.

What is freed is counted without the artifacts the chat follows, which ADR-0110's figures leave out: each is told again whole after a compaction. A chat that follows a large one would otherwise be compacted at every turn for nothing.

**6. Clearing first, and a model only where that isn't enough.** If leaving out old tool results leaves enough room, no model is asked. Otherwise one is asked if a summary could be enough, which is worked out beforehand with a summary as short as one gets.

*What it costs the cache.* A chat that is cleared now and summarized later loses its cache twice, where a summary at once would have lost it once. The rule above keeps the two at least a tenth of the maximum apart, since the clearing left the chat that far below the start. In return, a chat full of tool results never waits for a model, and loses no words.

**7. That a model is about to be asked is saved before it is.** The mark is a cursor of the Runner's, beside those it keeps already, at the newest chunk of history that had grown old. A process that dies while the model answers leaves the mark, so the next turn doesn't ask again. The thread's claim keeps two processes from asking at once, and the compaction is committed under that claim. The cursor itself isn't: a process that lost its claim between reading the mark and saving it could have one more asked.

**8. It never costs anyone their turn.** A summary that fails, hangs, is empty or is a call to a tool leaves the clearing, if that frees a tenth, or nothing; the event says why, as on demand. The wait is bounded by the model's first-output limit (`Liveness`: two minutes, or five for a local model). If someone compacts the chat meanwhile, theirs is the one that counts. Any other error is logged, and the turn goes on.

**9. People see it.** A live event, `compacting`, is sent as the model is asked and again with `done` as that is over. It says nothing else: not for whom, and not of what, since everyone in the chat may read it. Where only results are cleared there is no wait, and none is sent. What took effect is on the log: `thread_compacted` has `automatic`, with the run, what the chat used, its start and its maximum, so that a later change of a limit doesn't change what an old event says. On demand there is no live event, as a frame belongs to a run and nobody's run is under way.

**10. The prompt cache is lost once for each.** The request for the summary starts with the whole of the chat's last one, the turn's first request is the only one whose start changes, and the next turn starts with the whole of that. A test compares the bodies as sent, as [ADR-0109](0109-each-request-starts-with-the-whole-of-the-last-one.md)'s does.

## Out of scope

- **Refusing a message when the chat is full,** and the least a maximum may be. That is the other half of this part, and nothing here changes for it: `compaction_due` and the estimates are functions it can ask.
- **Room inside a running turn.** A turn whose own tool results fill the chat still fails as before.
- **`compact:keep`,** how much stays whole. The newest two turns do.
- **The portal.** Its client keeps whether a run is compacting; no page shows it yet.

## Options considered

| Option | Why not |
|---|---|
| **Ask the turn's author for `artifactr:compact_thread`** | A chat where only someone who may not compact writes would fill up. |
| **Ask the Runner for `artifactr:compact_thread`, and give it to grantr's `application` role** | This was built first. That role holds none of a person's other commands ([grantr's ADR-0019](../../grantr/adr/0019-runtime-actions-and-the-application-role.md)), so in an application generated with grantr no chat compacted by itself, with one warning in the log. With the action, the application's code rules, which are checked as the same principal, could compact a chat on demand, which nobody asked for. And any other application could turn this off without meaning to. |
| **Do it as the turn ends, not as one begins** | Nobody would wait. But most chats never have another turn, and each would have paid for a summary; and the model of the next turn isn't known yet. |
| **Do it before `run_started`** | It couldn't be stopped, and a crash would leave the message to start it all again. |
| **Always summarize, never clear alone** | One lost cache fewer for a chat that is cleared and later summarized. But each chat full of tool results would wait for a model, and pay for a request, where nothing had to be written. |
| **Wait a number of turns after a failure** | A turn may be ten tokens or ten thousand. A tenth of the maximum is what a try is worth. |

## Consequences

- **Easier:** a long chat goes on without anyone looking after it. Any application that gives `Limits` a `window_of`, or whose settings have a `context-max`, has this from its next release on: `compact:auto` is on by default and starts at 80%. One that gives neither, as docplan, has no maximum, and nothing changes.
- **Harder:** a turn may start with a wait of as long as the model takes to write a page. A client that doesn't know `compacting` shows a turn that hasn't begun to answer.
- **Each new turn reads the chat's context,** which is a page or more of the log and the settings. The history is read again only for a chat that is due.
- **`Limits(window_of=...)` must be given.** The HTTP router's own `window_of` answers its context read alone, and the Runner doesn't have it.
- **A chat above its start may stay there:** where a summary would free too little, or where the tenth hasn't grown old yet. Nothing says so but the context read.
- **To revisit:** the estimate of what a person writes is 90% over for Japanese and Russian (ADR-0108), so such a chat's newest messages count for more until its next request measures them, and what a cut of them frees is put as high.

## Action items

1. [x] `compaction_due`, the Runner's `_make_room`, `automatic` on the event and the thread, the `compacting` live event
2. [x] The client's types, and a run's `compacting`
3. [x] A full chat refuses the message ([ADR-0115](0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md))
4. [ ] Room inside a running turn
5. [x] The portal shows it (portalr [ADR-0107](../../portalr/adr/0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md), [ADR-0117](../../portalr/adr/0117-a-chat-says-where-it-was-compacted-and-opens-what-its-agent-reads-there.md))
