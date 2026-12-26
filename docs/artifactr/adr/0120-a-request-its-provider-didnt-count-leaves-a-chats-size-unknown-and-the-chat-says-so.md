# ADR-0120: A request its provider didn't count leaves a chat's size unknown, and the chat says so

**Status:** Accepted
**Date:** 2026-12-26
**Deciders:** Alex Nodeland

What a chat does when its model answers and doesn't say how many tokens the request used ([#1710](https://github.com/alexnodeland/lattice/issues/1710)). It builds on [ADR-0108](0108-what-a-model-holds-and-how-full-a-chat-is.md) (how full a chat is: measured, and never guessed), [ADR-0113](0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md) and [ADR-0114](0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md) (what the limits do with the size), and [ADR-0115](0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md) (a full chat refuses a message).

## Context

Some servers leave `usage` out of a streamed answer, though lattice's requests ask for it. This is about an application that talks to such a server directly, or through a gateway that passes on what it gets. LiteLLM, which stackr runs, doesn't: where a server sends no count it puts in one of its own, which artifactr can't tell from a real one ([#1880](https://github.com/alexnodeland/lattice/issues/1880)). artifactr recorded such a request with 0 input tokens and took that for a count. The chat then said it was 0% full however long it was, never compacted by itself, and nothing said why. Treating 0 as "not measured" alone would not do: the portal would say "Nothing has been sent to a model yet" in a chat of many turns, and the read, which looks back through the log for the last count, would go through the whole log: 16 pages instead of 1 for a chat of 1,000 turns.

## Decision

**1. A request with no input tokens wasn't counted.** No prompt is empty, so a request that was answered and has 0 input tokens had its usage left out. A request that was stopped or failed mid-stream has no duration and is no request, as before.

**2. The latest run that made requests decides.** If any of its requests was counted, the last of them measures the chat, as before. If none was, the chat is `uncounted`: `ThreadUsage.uncounted`, and in the context read `fill.basis` is `uncounted`, with no `measured_tokens`, `used_tokens` or `fraction`. An older run's count is not used: the chat has grown since by an amount nobody knows. What was said, freed and left since starts again at that run's end, as at a count, and the read stops at that run's start, so it costs a page or two. A later counted request makes the size known again. With a provider that counts some of a run's requests and not others, the last counted one measures, though later requests of the run were not counted.

**3. No estimate stands in for the count.** `estimated_tokens` stays in the read, of the messages since the last run ended only, and is said to be of a part of the chat. Nothing decides by it: the chat is not compacted by itself, no message is refused as too much, no setting is refused as below what the chat needs. Compacting when a person asks still works, since it needs no size.

**4. The portal says so in words.** "The model that answered last didn't say how many tokens it used, so how full this chat is isn't known, and it isn't compacted by itself." in place of a figure, a bar, a ring and the line over the box. It says so of the model that answered last, not of the one chosen for the next message, which may count. Compact now stays offered. The line where a chat was compacted still says about how much it saved, an estimate on both sides.

**5. The guides say how to get a count,** for the gateway and for each local server they name.

## Options considered

### Option A: Treat 0 as not measured

The read looks through the whole log, and the chat says nothing has been sent. Rejected.

### Option B: Use the estimate of the whole chat

ADR-0108 measured the estimate up to 90% over for some languages, and it has neither the instructions nor the tools of a request: so it would compact too soon or refuse a message that fits, and say 0 or 100% by luck. Rejected.

### Option C: Unknown, in words of its own (chosen)

The size isn't known, and the chat says that.

## Trade-off analysis

A chat that never compacts by itself may fill up and fail a turn, as before ADR-0114. That is what the sentence says, and the guides say which servers count. An unknown size is honest; an estimate that compacts at the wrong time costs the prompt cache and the person's trust.

## Consequences

- `Basis` in lattice-core gains `uncounted`, and `context_fill` takes `uncounted`: artifactr's floor on lattice-core rises to the release that has it.
- The context read's `basis` has a fourth value; the client's types are regenerated.
- `compaction_due`, `full_for`, `takes_more` and `would_compact` give no decision for an uncounted chat, each held by a test.

- **It holds until there is a right count for such a server, which is what the owner wants in the end** ([#1880](https://github.com/alexnodeland/lattice/issues/1880)). Through LiteLLM the size is the gateway's own count, made with a default tokenizer over the messages, without the tools. It was close for English, about twice the model's for Japanese, and 16 where the model counted 583 for a short message with a long tool description.

## Action items

1. [x] lattice-core's basis, artifactr's `thread_usage`, and the read stopping at the run.
2. [x] The portal's words.
3. [x] The guides.
4. [ ] A right count for a server that sends none (#1880).
