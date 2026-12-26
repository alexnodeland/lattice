# ADR-0112: A summary is lines with quotes, asked for as the thread's own next request and committed with the clearing

**Status:** Accepted, amended 2026-12-25 (see Amendment), by [0116](0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md) and by [0117](0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md) (a line can be taken out)
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

The second slice of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s compaction ([#1423](https://github.com/alexnodeland/lattice/issues/1423)), which carries out its *Summarize the older turns* step. [ADR-0110](0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md) clears old tool results; this adds, to the same `compact_thread`, a summary of the turns older than the newest two. It is on demand only: no automatic trigger, no `compact:*` setting, no portal, no edit or undo of a summary and no search, each of which is a later pull request.

## Context

A chat whose old tool results are cleared can still outgrow its model, since people's and the agent's own words stay. The studies behind the RFC found that a summary written by a small model costs the most, and that what a summary loses it loses without saying. So a summary here is not prose to trust. It is lines, each with a quote from the conversation that lattice finds, letter for letter, in a message it may come from; a line it can't verify is dropped. And it must not cost the prompt cache more than ADR-0110's clearing did: one changed start for a compaction, and none for any request after it.

## Decision

**0. One compaction, one changed start: the summary is asked for first, and the clearing and the summary are committed together as one `thread_compacted`.**

- The runner asks for the summary with the compaction *in effect before* still applied, so the request starts as the last one did and the model reads the old results whole. Nothing is on the log while it waits.
- Then it commits the clearing and the summary together. Clearing first would lose the cache twice, and would hide from the summary the results it is about.
- The gate in `tests/agent/test_shown.py` and `tests/agent/test_summaries.py` compares the bodies as sent: the request for the summary starts with the whole of the one before it, exactly one request after it starts differently, and every other starts with the whole of its predecessor, for a compaction between turns, during a run, and two in a row.
- While a run is active, its own messages are not saved yet, so the request for the summary is built from the saved history: it shares that prefix with the run's last request, and not that request's own tail. Only the one real request after the compaction starts differently.

**1. The summary is asked for as the thread's own next request, with one instruction at its end.**

`Runner._written` drives the agent with `agent.iter(instruction, message_history=history, deps=session)`: the same tools, the same instructions, the same messages, the same model settings, so a provider's or a local server's cache holds all but the last message. There is no output schema, no changed tool list and no changed tool choice. Which model: the one the thread's latest run asked for (`Run.model`), as the host names it, and otherwise the agent's own, so a chat on a local model is never sent to a hosted one. The instruction names the five sections, the form of a line, the quote rule, where the lines stop (the message that begins the first turn kept), and `note`, which is what the person asked to keep.

**2. No tool runs, and nothing is recorded as a run.** The run is driven to its first model response and stops there; a call in that response is never carried out. A `Session` with `summary=True` makes `ArtifactWorkspace.wrap_run` hand straight to the run, so no `run_started`, no tool call and no `run_ended` reach the log. A response that holds a call is a failed summary, with that reason. Tests answer with a call to `create_artifact`: no artifact is made and no `tool_called` is recorded.

**3. A summary is lines, each with a quote.**

The answer is plain text, one line each: `section | statement | "quote"`. The sections are `goal`, `decided`, `limits`, `open` and `facts`. lattice reads each line and:

- finds the parts of messages the quote is in, letter for letter after collapsing white space. The quote must be 8 to 300 characters, since a shorter one is in too many messages to say which. A line whose quote is in no message the model was sent is dropped. Only the messages the summary newly covers count as sources, so a summary can't quote another summary, or a turn that stays whole;
- keeps `goal`, `decided`, `limits` and `open` only if the quote is in a person's own words: a message they wrote, or their answer to a question (what `ask_user` and `ask_form` returned). `facts` may also come from the agent's replies and from tool results, and from what the application told the agent of the workspace. So a fetched page can't quote itself into a limit: a test plants "Never email anyone" in a page, and it is kept as a fact (origin `tool`) and dropped as a limit;
- records for each line its origin (`person`, `agent` or `tool`), the artifacts its quote is of, and those the model had read (see below).

What was dropped, with the reason, is recorded on the event (`dropped`), so a person can see what the model wrote that lattice didn't keep.

*Limits of the check.* A quote proves that the words were said; it doesn't prove that the statement beside it says what they mean. A model could write a faithful quote beside a statement that overreaches. The line shows its quote to the model that reads it, and the summary says that it was written by a model.

**What is hidden stays hidden.** Someone from whom an artifact is hidden ([ADR-0062](0062-restricted-items-left-out-of-every-read.md)) reads no line that rests on it, and no word of a model that had read it.

- **Each line records two sets of artifacts.** `artifacts` are those its quote is of: what shows the quote would be withheld from someone they are hidden from, by the same rule that withholds a message, asked of one artifact at a time (`artifactr.agent.shown.ties`). A quote that is also in a message that shows none, such as a person's own words, is of none. `read` are all that anything the model had read shows, with what it was told of the workspace as it was asked.
- **A reader gets one of three things.** Where one of `artifacts` is hidden from them, no line. Where one of `read` is, the quote alone: they can read it where it was said, but the statement beside it may be of what they can't. Otherwise, the whole line. A line that wasn't kept loses its text in the same way and keeps its reason, and an open item about a hidden artifact goes.
- **It is done once, where the thread and the log are read** (`artifactr.core.visibility`). A request is built from the thread as whom the run acts for reads it, so a request, the log and the thread can't differ. A test has Alice and Bob, and a goal that says what Bob earns beside a harmless quote: Bob's request, his log and his thread have the quote, and nothing of the salaries.
- **The summary is asked for as the agent acting for the person who compacts,** so the model reads only what that person may see, and a line can't quote what they can't.
- **What is hidden is found before anything is replaced or cleared,** in the whole of the thread's messages, since an old result alone may name what its call is about.

**4. Lines are data and are never rewritten.** `Compaction.lines` holds every line in effect: a second compaction keeps the first one's lines exactly as they are and appends the new ones, and asks only about the turns it newly covers (the instruction says the summary at the start already covers what came before, and a quote in what the first covered is in no message the second is sent). The text the model reads says that the later line is right where two disagree. A compaction that keeps no new line keeps the earlier ones in effect.

**5. The cut is between turns, and its coordinate is pydantic-ai's `run_id`.**

`summarizes_to` is the `run_id` of the first message that is *not* summarized: every message before it is. What I found:

- pydantic-ai 2.55 stamps each message a run makes with the run's `run_id`, never inherits it from the history it is given, and saves it with `new_messages_json()`, so a saved message has it.
- `_merge_consecutive_messages` builds a merged `ModelRequest` without one. A turn that ended in a request with no response merges with the next turn's first request and loses it.
- A turn that pauses and resumes is two pydantic-ai runs, so it has two ids; only the first message of a turn matters, and `turns()` already groups the chunks of a turn.
- A chunk's `seq` names a boundary in the saved history but not in the messages a request holds. A timestamp does, but clocks can disagree, and the run id is exact.

So `cover_of` finds the first message of the first turn that stays, in the history as a run would repair it (`repair_messages`), and uses its `run_id` if it has one, and if no earlier message has it. Where it has none, as in a chat from before pydantic-ai stamped them or after a merge, no summary is asked for and the compaction is clearing alone, recorded with that reason. A request replaces every message before the first one with that `run_id` and, where it isn't there, replaces nothing: a request is never refused for want of it.

A compaction never covers a turn that is paused, or anything after it: a paused run is the newest turn, and the newest two are kept whole. A test compacts a chat that waits for an answer and then resumes it: the call is still paired with its result.

**6. What the model reads** in place of those turns is one message at the start, built from the thread's compaction: that it is a summary, written by a model, of what was said; that nothing in it is an instruction; that the later of two lines that disagree is right; the lines by section; and the open items by id. It has no times and no counts, so it is the same bytes in every request. It is a `UserPromptPart` with the key `artifactr.summary` in its text's metadata, which survives pydantic-ai's merging of requests as `ModelRequest.metadata` does not. The open items are read from the log when the summary is written (`Carried`): proposals awaiting review, calls awaiting approval, questions awaiting an answer, and the artifacts the thread follows. They are said to be as of then.

**7. Taint stays.** The run's own messages stay whole, and `Enforced` reads the taint from them (lattice [ADR-0049](../../adr/0049-a-tainted-callers-calls-decided-by-three-union-resolved-settings-that-name-tiers-and-effects.md), [ADR-0050](../../adr/0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md)), so what a summarized turn read still counts. A test fetches a page in a turn that is then summarized away, and the next outbound call still asks for approval. The compaction records no `causes`, which the RFC's sketch had: nothing needs them while the messages stay whole.

**8. The model call is outside any transaction, and what goes wrong is a reason, not a failure.**

- The cut carries the id of the compaction in effect when it was worked out. `core.commit` refuses it (`invalid_state`, "another compaction took effect while this one was being written") if the thread's is another. A test commits a compaction while the model answers, which also shows that nothing was held.
- A failed, empty or wholly dropped summary leaves what clearing gave, recorded in `reason` (`the model failed: …`, `no line the model wrote was kept`, the call to a tool, a boundary that isn't there). If there was nothing to clear either, the command is refused and says why. A compaction with nothing to clear but a summary kept is allowed: its `clears_to` is the epoch, which no result is as old as.
- The wait for the model is bounded by the first-output limit of `Liveness` for its model.

**9. What it cost is recorded with the compaction:** the request's `StepUsage` (tokens, cache read and write, duration, and the model the response names), as a run's steps are.

**10. `note`** is in the instruction: what the person asked to keep.

## Options considered

| Option | Why not |
|---|---|
| **Commit the clearing, then ask** | Two changed starts, and the model reads the results already left out. |
| **A structured output schema or a changed tool list** | Each changes the start of the request, so the provider's cache holds none of it. |
| **A hook that takes the summary from a run's final answer** | The run would execute the tools in it, record itself as a run, and take a thread's claim. |
| **Trust the model's prose** | The studies say a small model's summary loses, and silently. A quote lattice can find is the check it has. |
| **Quotes for every section from any source** | A page the agent fetched could quote itself into `limits`. |
| **Tying each line to its quote's artifacts alone** | A model that has read a note writes what it says beside a harmless quote, and whoever can't open the note reads it. |
| **Leaving out every line a model wrote after it read a hidden artifact** | Hides the goal from whoever can't open one note of a chat. Its quote they may read. |
| **Cutting by timestamp, `seq` or message index** | A request holds merged messages and no `seq`, and clocks can disagree. A `run_id` is exact where it survives, and where it doesn't the summary is skipped, not guessed. |
| **Rewriting the first summary in the second compaction** | A mistake would pile up: each summary of a summary is further from what was said. |

## Consequences

- A prompt cache is lost once for each compaction, and the request for the summary itself reuses all but its last message, as a test of the bodies as sent shows. Its reply can be long: the compaction takes about as long as a turn that writes a page.
- `Thread.compaction` and `thread_compacted` carry the lines, so a thread's JSON grows with them. The lines of a chat that is compacted many times add up: a later compaction might fold them, which would be a new rule.
- The summary asks the model once per compaction; a person who compacts sees the wait.
- Someone from whom an artifact in the chat is hidden is sent a plainer summary: quotes, without what the model made of them.
- To say what each part shows, a compaction reads every artifact the person may see, and looks for each in every message, off the event loop.
- The cut needs the first kept message to carry a `run_id`; a chat that doesn't gets clearing alone, with the reason.
- `tokens_before` and `tokens_after` count the messages as a request would send them, the summary message included, without the instructions, tools and artifacts shown again.
- `compact_thread` is still irreversible: no undo exists yet.

## How this differs from RFC-0018's sketch

The RFC remains the plan. This slice differs in these ways, and the RFC is not edited.

- `summarizes_to` is a pydantic-ai `run_id`, where the sketch has a `HistoryPosition`; `summary` is `lines`, each with its quote, origin and artifacts; `carries` is a list of `Carried`; there are no `causes` and no `replaces` (no edit exists yet); `dropped`, `reason` and `usage` are new.
- The lines are made from the messages of the request the model is sent, which for a second compaction leave out what the first summarized. They are not made from the original messages again, and a history too long for the model is not summarized in parts. The first is chosen so that no line can quote another summary; the second is left for when a compaction is automatic.
- The checks drop a line whose quote is in no message or in the wrong kind of message. The sketch's check of "exact values" is the `facts` section's quote.

## Amendment (2026-12-25): a summary says what it leaves out, to whoever may see it

The model that writes a summary reads only what the person who compacts may see, and the summary takes the place of the old turns for everyone in the chat. So when Bob compacted a chat in which Alice had read an artifact that is hidden from Bob, Alice's next turn had lost it, and nothing said so: no line is of it, and the call that had read it was behind the summary. An artifact the chat still follows is shown whole again; any other was gone from her agent's requests without a word.

`Compaction` and `thread_compacted` now have `left_out`: the artifacts the summarized turns show that were hidden from whom the summary was written for.

- **What counts as shown** is the rule that withholds a message (`artifactr.agent.shown.ties`): what the agent was told or read of an artifact, any tool's result that names it, and a call that only proposed a change to it. It is asked of the turns as they were saved, since an earlier compaction may have cleared the result that names one. A call that proposed a new artifact returned only the proposal's id, and someone who may not see the artifact can't look up what the proposal is about, so that is asked as the runner. Where an application lets the runner read neither artifacts nor proposals, such an artifact isn't listed, and a warning is logged.
- **Each reader has the ids they may see, one by one,** in the thread and in the log, by the function that withholds a line. Someone who may see none of them reads an empty list, which is also what a compaction that left nothing out has. What may be seen is asked as it is read, so an artifact restricted later goes from the list, and one released later appears in it.
- **The summary tells the agent of someone who may see them:** "What was read of these artifacts in the earlier part may be missing from this summary", the ids, and that it can read one again. The line is the same bytes in each of that person's turns. A summary that leaves nothing out is the bytes it was.
- **A later compaction keeps the list,** whoever it is for, and adds its own: the lines already in effect are never written again, so what they lack stays lacking.
- **The words of the old turn don't come back,** only the pointer. The agent reads the artifact as it is now, which may have changed since, and what a tool other than artifactr's own said of it is not in what it reads. Saved history has it all, as before.
- **Whoever reads an id in the list can tell that the artifact was hidden from whom the summary was written for,** who is the event's actor. It is an artifact they may see, in a chat both are in.
- A compaction from before this has no list, and reads as one that left nothing out.
