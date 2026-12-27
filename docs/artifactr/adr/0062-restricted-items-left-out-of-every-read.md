# ADR-0062: Restricted items left out of every read

**Status:** Accepted, amended 2026-12-24 and 2026-12-26 (see Amendments)
**Date:** 2026-10-12
**Deciders:** Alex Nodeland

Amends [ADR-0056](0056-access-asked-in-every-workspace-method.md): a hidden item is missing, where a refused one was forbidden.

## Context

Lattice RFC-0001 lets an application restrict a thread or artifact to some of a workspace's members, and gives artifactr a second hook, `hidden`, that returns what one actor may not see. Its phase 5 asks that every read path leave those items out: listings, single reads, the log, the WebSocket's replay and live frames, MCP, and the agent's tools in a turn for another user. ADR-0056 already sends every surface through a `Workspace` method, so the question is where in those methods to filter, and what a hidden item looks like to whoever can't see it.

## Decision

- **`Workspaces(hidden=, hidden_refresh=)` holds the hook,** beside `authorize`. It answers with `artifactr.core.Visibility`, or any object with its `threads` and `artifacts` sets (the `Hides` protocol), so an access library's own answer fits without importing artifactr. Without a hook, nothing is hidden.
- **A hidden item is missing.** A method whose access names a hidden thread or artifact raises `NotFound` before `authorize` is asked, as for one that doesn't exist, so ids can't be probed by telling 403 from 404. That covers single reads, commands and claims. `run` and `proposal`, whose access names no item, are missing when their thread or artifact is hidden; answering a proposal, answering a paused run, and feedback on a turn or one of its messages are asked again of the artifact or thread they act on, and are refused, or missing as the proposal or run itself, naming no id the caller didn't give. A focus may name no hidden artifact, and keeps the hidden ones it had, which its setter can't have chosen to drop. A hidden thread's runs and history are empty, as a missing thread's are. `tests/workspace/test_hidden.py` calls each of these with a hidden id and a made-up one, and checks they answer alike.
- **Listings leave hidden items out:** artifacts, threads, proposals and runs. A thread's focus leaves out hidden artifacts.
- **The log drops what is about a hidden item.** An artifact or proposal event committed from a hidden thread is kept, without its thread and run, so a visible artifact's history stays whole. Nothing kept names a hidden thread: a hidden thread's agent, as an envelope's actor, a proposal's author or an artifact's last editor, is named with an empty thread and no run; an envelope kept from a hidden thread has no `traceparent`, and a revision its agent made no `trace_id`.
- **A page of the log is full whatever was hidden:** `read` with `limit` or `last` reads on from storage until the page is full or the window ends, so a short page still means the end. The `Storage` port doesn't change.
- **A handle asks `hidden` at most once every `hidden_refresh`,** 30 seconds by default, so a request asks it once and an open subscription asks again as it goes. A run the WebSocket forwards live stops once its thread is hidden. The WebSocket replays the log a page at a time up to the head, then follows it, so its replay ends at the head even when the last envelopes before it are hidden.
- **An MCP subscription reads each artifact it names,** so one hidden, or that doesn't exist, is refused as a read of it is.
- **The agent reads as its turn's actor,** whose `on_behalf_of` the application's hook looks through, so a turn for one user can't surface what that user may not see.

## Options considered

| Option | For | Against |
|---|---|---|
| **Filter in the `Workspace` methods (chosen)** | Every surface goes through them already; one place to test | Each read asks the hook once more |
| Filter in each surface | Each surface sees exactly what it sends | Four places to keep in step, and the agent's tools would be a fifth |
| Filter in storage, with the hidden sets as a parameter | Pages filled in one query | A change to the `Storage` port and both adapters, for sets that are small |
| A hidden item is forbidden | Nothing to add to the check | 403 for a hidden item and 404 for a missing one tell them apart |

## Consequences

- Easier: a surface added later inherits the filter, and `tests/workspace/test_hidden.py` lists every `Workspace` method with what it hides, as the permission matrix lists what each asks.
- Harder: an open stream learns of a new restriction up to `hidden_refresh` later; commands are refused at once, since each asks.
- Harder: a client subscribed over MCP to an artifact before it was restricted is still told when it changes, though reading it is `NotFound`; a new subscription asks, as a read does.
- Harder: gaps in the log's `seq`, and `head_seq`, tell a reader that something it can't see happened, though never what.
- Harder: creating an artifact or thread with a restricted id answers `NotFound`, where an id in use answers a conflict; ids are random, so this tells nothing that can be aimed.

## Amendment (2026-12-24)

A thread's messages are everyone's in it, and what an earlier turn's tools returned is among them. So a turn for Bob was sent what Alice's turn had read of an artifact hidden from Bob, though his own read of it is `NotFound`, and the agent could repeat it to him. What names a hidden artifact is now left out wherever a thread shows it, by one rule, `artifactr.core.visibility.names`: a text names an artifact when it holds its id.

- **A turn isn't sent what names something hidden from whom it acts for.** The call and its result are both left out, so nothing says there was something to leave out. So are the notes of what changed that name it, and a call that proposed it, whose result names the proposal alone. From there on, so is what a model thought in an earlier run, with its provider's ids for that response. The run's own calls stay, since they were carried out as its person. A call that an earlier run paused on, and this one has the answer to, stays without its arguments. It is found before a compaction clears old results ([ADR-0110](0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md)), since a result alone may name what its call is about.
- **The thread's own copy stays whole,** so the next turn for Alice has all of it.
- **In the log,** a call's arguments, a result, and a call that waits for approval lose their text where it names a hidden artifact. `artifact_id` still drops the whole call where the call says it ([ADR-0084](0084-what-a-run-records-of-its-calls-and-who-reads-it.md)).
- **No one approves a call about an artifact hidden from them.** It is `Forbidden`; they may decline it.
- **Live,** a watcher from whom any artifact is hidden isn't sent a call's arguments as they are written, since the id may not be written yet, or a draft of a hidden artifact.

What people and the agent write in a thread isn't filtered, live or later: everyone in it reads that, and an agent that read a hidden artifact for Alice may tell her about it there. Two limits remain. A call that made an artifact names no id in its arguments, so they stay in the log if the artifact is hidden later. And an id counts within a longer word, so a short id an application chose can leave out more than it must, never less.

For a prompt cache ([ADR-0109](0109-each-request-starts-with-the-whole-of-the-last-one.md)), what is left out is the same bytes throughout a run, and a thread with nothing hidden in it is sent as before. For a person from whom something in the thread is hidden, a cache of what was sent for someone else ends at the first thing left out. Between that person's own turns, only the turn before is read afresh, and only with a model that thinks: its thoughts, and its provider's ids, are sent while its turn runs and not after it. All that is older starts as it did (`tests/agent/test_withheld.py`).

## Amendment (2026-12-24): a withheld request says so

A request to approve that lost what it says looked like a call with no arguments, so the portal's card offered an Approve that was then refused. Now `DeferredRequest.withheld` is true where a reader was sent less than the request says. It is set as the request is read and never stored. The portal's card then says that the call is about something the reader has no access to, and offers Deny alone. What the agent had read before it asked ([ADR-0111](0111-a-paused-approvals-request-carries-what-the-thread-had-read.md)) is names and times, and stays.

## Amendment (2026-12-26): a lookup of the chat is left out by its tool

- **The agent's lookups of its own chat** (`search_conversation`, `read_conversation`, `read_summaries`) may be of what is hidden without naming it, so they are left out by their tool and not by what they say, for anyone with any artifact hidden ([ADR-0121](0121-what-was-said-in-a-chat-is-kept-as-rows-searched-by-its-words-and-the-agent-looks-it-up-once-compacted.md)). A run's own lookups stay within a run segment. After a pause the run has a new pydantic-ai id and the rule is a new turn's: someone with nothing hidden keeps everything across it, and someone with something hidden has their agent's lookups left out after it, and it looks again.
- **The prompt cache differs from what the paragraph above says, for a lookup.** For a person from whom something is hidden, the turn after a lookup differs from the lookup on, with a model that doesn't think as well as with one that does: an earlier run's lookup and its result are left out of what is sent, where a call that named nothing hidden stayed. Everything before the lookup is the same bytes.
