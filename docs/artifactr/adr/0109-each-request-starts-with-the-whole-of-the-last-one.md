# ADR-0109: Each request starts with the whole of the last one

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

Supersedes the "Fresh rendering" of [ADR-0008](0008-agent-perception-and-steering.md); the rest of it stands.

## Context

A model reads a request from its start: the tools, the instructions, then the thread. Providers and local model servers keep what they have read, and reuse it for as far as the next request is identical. Anthropic reuses up to a mark, which the gateway puts on the system message and on the last message ([stackr ADR-0054](../../stackr/adr/0054-prompt-cache-breakpoints-at-the-gateway.md)); llama.cpp reuses the longest common start, and for some models can't go back to a point in the middle, so a change near the start reuses nothing.

ADR-0008 rendered the artifacts a thread follows into the instructions, afresh for every request. That kept the agent from working on a stale copy, and put the part that changes most before everything that never does. Each edit, the agent's own included, made the model read the whole thread again, between two steps of one turn too. The cost grows with the thread, and is largest where lattice wants to be good: a long chat on a small machine at home.

## Decision

- **Every request starts with the whole of the one before it:** the same tools, the same instructions, the same messages in the same places. What is new is added at the end, and saved there.
- **The instructions never change.** They say how to work with shared artifacts and which kinds can be created.
- **What changes is told in messages.** Before each request the capability reads the artifacts the thread follows, its mode and the agent's own open proposals from storage, compares them with what the request's messages already show, and adds a `<workspace-state>` message for each that differs. An artifact is shown whole the first time and then as the lines that changed, or whole where that is shorter. One that `read_artifact` just returned is only named. An artifact no longer followed is said to be so, once.
- **What the agent has been shown is read from the messages, and from nothing else.** Each such message carries a mark beside its text (pydantic-ai's `TextContent.metadata`), saved and never sent: the artifact, its version, and the text the agent then has of it. A message's own metadata wouldn't do: pydantic-ai drops it when it joins neighbouring messages. So a run that failed and saved nothing, or a compaction that takes a message away, needs no bookkeeping: what the messages don't show is shown again.
- **A turn isn't sent what is hidden from whom it acts for.** A thread's messages are everyone's in it, and [ADR-0062](0062-restricted-items-left-out-of-every-read.md) hides an artifact from some of them. What an earlier turn, for another person, was shown of it is left out of the request alone. That turn's requests start differently and are read again: what a person may see comes before what a cache keeps.
- **A test holds it.** `tests/agent/test_shown.py` compares the bodies as they are sent, over a thread with a tool call, a refused call and its retry, a person's edits between turns and during one, a change of mode, a pause and its answer, and an artifact no longer followed.

## Options considered

The same chats were recorded with each option and replayed to a local model, Qwen3.5 4B in llama.cpp, on 2026-12-24. One plan of about 900 tokens is followed, over six messages. In the first chat only the agent edits it, four times in ten requests; in the second a person edits it three times as well, and the agent three times, in nine requests. "Reused" is the share of all the requests' tokens the server already had.

| Option | Requests that start with the whole of the last | Reused, agent edits | Reused, a person edits too |
|---|---|---|---|
| Rendered into the instructions (ADR-0008) | 7 of 17 | 45% | 22% |
| Rendered at the end of each request, not saved | none | 58% | not measured |
| **Told once, then as it changes, and saved (chosen)** | 17 of 17 | 86% | 85% |

- **At the end of each request, not saved.** The simplest change, and the state is always whole and last. But the last message is then never seen again, and that is where the gateway's mark is: with Anthropic nothing after the system message would be read back, which is worse than before for a thread nobody edits. A mark one message earlier would mend that; the whole state would still be read again in every request.
- **Whole again after each change.** No lines to compare, and a small model reads a whole document better than a list of changes. The second chat's last request was 27,500 characters, against 18,300 as lines and 14,600 before.
- **A note that it changed, to read again with the tool.** The least text, and a step more for every edit; ADR-0008's notes already say who changed what.
- **The text of a version from the artifact's history,** in place of keeping it in the mark. Storage returns every revision with its data, and a diagram or a mini app has many large ones.

## Consequences

- Easier: a turn on a long thread costs what is new in it. Compaction ([RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)) has one rule to keep: change the start rarely, and by a lot.
- Easier: the agent sees each change where it happened in the conversation, beside the note that says who made it.
- Harder: a thread holds what it was shown. The second chat's last request is a quarter longer than before. One turn in which the agent made 24 edits ended at 27,300 characters, against 13,400 before; over its 26 requests a cache had 27,300 characters to read, against 221,700. A thread with many edits grows by their lines until it is compacted. Its saved history also holds, beside each change, the text the next is compared with: up to `max_render_chars`.
- Harder: after several changes the agent has the whole and a list of changes, not the whole as it is now. The instructions say to read an artifact before changing it, and `edit_text` refuses a passage that isn't there.
- Harder: whoever adds a capability with instructions that change between requests undoes this for its application. The guide says so; no check of lattice's sees an application's own.
- To revisit: how well small models follow changes told as lines, with an evaluation, once compaction's are written.
