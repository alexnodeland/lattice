# ADR-0124: Storage keeps each private row to its person, in its reads and in a policy of its own

**Status:** Accepted, amended 2026-12-27 (see Amendment)
**Date:** 2026-12-26
**Deciders:** Alex Nodeland

[Lattice RFC-0020](../../rfcs/0020-home-one-main-chat-a-feed-and-projects.md#how-it-is-kept) gives each person a main chat that only they read, and files that are theirs until shared. [ADR-0122](0122-a-handle-says-whose-private-chats-it-reads-apart-from-whom-it-acts-as.md) gave a handle a reader. This is the second step: storage knows whose private rows a reader may read. Nothing can be made private yet: no command, setting or API makes a private row. The tests do, in the storage.

## Context

A row that leaks is worse than a feature that is late. A chat's rows are many: the thread, its log, its history, what was said in it, its runs, the files and proposals it made. A filter that is missing from one read, in one of three storages, shows all of it to everyone. Two things make that likely if it is left to each read:

- the same question is asked in several places, and a new read may forget to ask it;
- PostgreSQL's row-level security is per statement, and a policy that hides a row also changes what an insert of its id does.

## Decision

**1. Every method of `Storage` that reads or writes takes the reader**, as an argument that can't be left out and can't be given a default: memory, SQLite and PostgreSQL alike. A reflection test fails any method that doesn't. Leases, cursors, the list of workspaces and `head_seq` take it and ignore it: they are keyed by name or are counts, and a caller still has to say whose. `drop_revisions` refuses anyone but everyone's reader, which is the application's own maintenance. `thin_revisions` says everyone itself.

**2. A row has a mark.** `private_to` is the person it is private to, or null. It is on artifacts, revisions, proposals, threads, runs, events, the history, what was said and the message ids (`artifactr_messages`). `origin_private_to` is on artifacts, revisions, proposals and events: the person whose private chat changed a shared row, so that what only that chat knew can be left out later. One pure function, `artifactr.workspace.marks.derive`, works every mark out, so the three storages agree:

- an entity keeps its mark once stored; a new one has the mark `Transaction.save(privately=)` gives it, and nothing gives one outside the tests;
- a run has its thread's mark, a revision its artifact's; an event has its thread's, whatever it names, except one about an item itself, which has the item's (§5a); the history, what was said and the message ids have their thread's;
- a public event from a private chat has that chat's person as its origin.

**3. The reader is resolved once per transaction**, as ADR-0122's table says, by reading the `private_to` of the threads it is within, as a keeper does. The result, what is *seen*, is one of: a person's own, everyone's, or nobody's.

**4. Every read is filtered by it, and a window counts only what the reader reads.** A search, `said`, `history` and `runs` of a thread ask first of the thread's own row whether the reader may read it, and answer at once, as they do for a thread that is missing, so their time says nothing of a thread's existence or length. A person reads the log as two ranges, the shared rows and their own, each for as many as are wanted, in **one statement** (a `UNION ALL` of the two limited ranges, cut again outside): one read of "shared or theirs" walks the log for as long as most of it is somebody else's (§12), and two statements would each have a snapshot of their own on PostgreSQL's default isolation, so that a stream paging by `seq` could be given 102 (private to them) without 101 (shared), which committed between the two, and never be given 101. A test commits between the two ranges of the old form and shows the loss.

Where a read is more than one statement, why that is safe: a narrowed reader's *seen* is worked out first, from the threads' marks (§3), then the read filters by it. A thread's mark changes only when it is shared (private to shared), so a *seen* that is stale is never wider than the truth: it reads a person's own and the shared rows, and what is then shared is read as shared. The early answer of a search, `said`, `history` or `runs` (a thread read first) only decides to answer at once; the rows are filtered by the *seen* in the read itself, so a thread that changes in between answers less, never more. A search's ranking and the lookup of what it found are two statements; the lookup is by `seq` and filtered the same way. `subscribe` reads the head before the page, so the page covers it. A save runs under the workspace's lock, and reads nothing the lock doesn't hold. `limit`, `last` and a page's size count rows the reader may read. A subscription moves its cursor to the head it looked at, so a private tail makes it neither spin nor wait; its page may be empty. Search ranks and finds only the rows the reader reads, so what others read can't be told by a score: on SQLite the ranking joins the full-text table to the row that has the mark.

**5. A save refuses to write over what its reader can't read, and what it tells.** The ids a save writes are looked up first, as a keeper does, whatever the reader. A new entity or message id that is the stored private row of someone else is `AlreadyExists`, as any taken id is. An event, a revision, a proposal or a run that names a thread, an artifact or a proposal that is someone else's private row is `NotFound`, as a missing one is, and so is appending history to such a thread, or to one that isn't stored: history written before its thread would be public, and read by the agent of whoever the thread was later made private to. A save that marks a row private to anyone but its own reader is a `ValueError`; a keeper may make a row private to anyone. Memory, SQLite and PostgreSQL do the same, and the check is made before any statement, so a policy never aborts the transaction. What this tells the writer: that an id they name is taken, which any taken id tells, and nothing of whose it is or what it holds. A writer who knows or guesses an id can learn that a private row has it; ids that people can guess are therefore not to be used for private rows. Whatever the database still refuses (a race the check can't see) is raised with the statement's parameters left out of its text.

**5a. What a chat says is the chat's.** The events of a thread and of a run in it take the **thread's** mark whatever they name: a tool's result about a shared file is the chat's, and what was said copies it. Only an event about an item itself takes the item's, with the origin where the item is shared. `artifactr.workspace.marks.EVENT_RULE` has a row for every type, and a test fails when a type has none:

| Event | Takes the mark of |
|---|---|
| `thread_created`, `thread_mode_changed`, `thread_renamed`, `thread_setting_changed`, `thread_compacted`, `focus_changed`, `message_posted` | its thread |
| `run_started`, `tool_called`, `tool_returned`, `run_paused`, `deferred_answered`, `run_ended` | its thread, though `tool_called` and `tool_returned` name an artifact |
| `feedback_given`, `app_event` | its thread (public where it has none) |
| `artifact_created`, `artifact_changed`, `artifact_archived` | its artifact; where that is shared, the event is too, with the thread's person as its origin |
| `proposal_created`, `proposal_resolved` | its proposal's, or else its artifact's, with the origin. That a private proposal is accepted doesn't make `artifact_changed` private: the file is shared, and others hear that it changed |
| a type not yet known | its thread |

The history, what was said, the runs and the message ids a chat uses are the thread's, and a revision is its artifact's.

**6. On PostgreSQL a restrictive policy on each such table says the same.** `private_to IS NULL`, or the transaction's reader, or a keeper. A transaction sets `lattice.reader` and `lattice.keeper` for itself with `set_config(..., true)`, so a pooled connection carries neither into the next. The revisions can be deleted by a keeper alone. The policy is a second line, where row-level security is on: it holds with a statement's own filter taken out, for the tables it is on; it can't know a row's mark if the row has none, and a storage without it relies on the filters alone. The tests run each policy alone, as the application's role, and take each out in turn.

**7. What a reader can learn from `head_seq`, and from numbers.** `head_seq` is not filtered: it says how far the log is, never what is in it. A reader learns that something happened, and when, from it and from the gaps in their own `seq` numbers. Nothing of what was said, by whom, or in which chat.

**8. Two transactions that make the same id at once, one of them private.** A workspace's transactions are serialized (a lock on its row on PostgreSQL, one writer on SQLite, a lock in memory), so the second looks up the owner after the first has committed, and finds a row. If the first made it private to someone else, the second gets `AlreadyExists`, the same as for any taken id; if the second is the first's own person, it gets it too. Neither can win silently, and neither learns whose it is. A test on PostgreSQL runs the two at once.

**9. A policy changes what a conflict does.** Tried on PostgreSQL 17: an insert onto a key a policy hides, with `ON CONFLICT DO NOTHING`, inserts nothing and says nothing; without it, it is a unique violation; an update or a delete of a hidden row changes none; `ON CONFLICT DO UPDATE` and a `SELECT ... FOR UPDATE` of one are errors or find nothing. So a save looks up who owns an id before it writes, and refuses; it never relies on `ON CONFLICT DO NOTHING` to mean the row is its own, and nothing locks a row of these tables with `FOR UPDATE`.

**10. The migration is 0009.** It adds the columns, two indexes on the log, null for every row there is, so a database with rows is unchanged for everyone; and the policies on PostgreSQL. Its downgrade counts, with row-level security off for its own transaction, the rows that are private or have an origin, and refuses while there is one: they would show to everyone without it.

**11. What a shared item's event still carries of a private chat.** A change that a private chat makes to something shared is public, with the person as its origin, and carries what the chat put in it. Leaving that out for everyone else is part 3's, and until then nothing can make a private chat. It is: the envelope's `thread_id`, `run_id` and actor (an agent's holds the thread, the run and on whose behalf it acts); `artifact_changed`'s summary and patch; the artifact's `updated_by`; a revision's actor, patch and `proposal_id`; a proposal's rationale, reason, changes and body. And a shared chat that focuses a private file: `focus_changed` is its thread's, and so public, and would name the file. Part 2's rule is that a public row may not name a private item.

**12. Two indexes on the log.** On `artifactr_events`: a partial one on `(tenant_id, workspace_id, seq) WHERE private_to IS NULL`, and one on `(tenant_id, workspace_id, private_to, seq)`. On PostgreSQL 17, 300,000 events, the last 50 for someone with no rows, as the server ran them: log one (9 in 10 private to 20 people) 48 ms without the indexes; log two (the first tenth shared, the rest private) 192 ms for the private range and 2.3 s for the shared. With them, and as the one statement the read is, `EXPLAIN` shows both indexes used (the partial one for the shared range, the person one index-only for their own, then the key for the rows found), and it runs in 0.5 ms (a person with no rows, log one), 1.6 ms (one with rows) and 2.2 to 3.2 ms (log two). Through the storage, median of 15 on a loaded machine, in log two: nobody 453 ms and 7.5 ms, a person with no rows 938 ms and 9.7 ms, a person with rows 317 ms and 10 ms (what is left is the fixed cost of a call). Writing five events costs 0.67 to 0.80 ms with the indexes and 0.71 to 1.09 ms without: within the noise of that machine. `said` and `history` gain nothing: their rows are found by the thread, whose rows are all one person's or all shared, so the filter has nothing to walk past. A narrowed reader reads as a person, or as nobody, and a keeper's read is unfiltered.

## Options considered

### Option A: Filter in each read, and nothing more

Cheapest, and one forgotten filter leaks. Rejected: a policy is the second line.

### Option B: Policies only

The policy hides the row; the storage code has no filter. Rejected: SQLite and memory have no policies, and a window or a rank would still count rows it then hides.

### Option C: Filters and a policy, with one function for the marks (chosen)

Two indexes on the log (§12) make the end of the log cheap for a reader of nobody's and for a person's, whatever share of it is private.

Costs a lookup of the ids a save writes, and a predicate on each read. On PostgreSQL 17 with 300 threads of 40 messages each, the thread list, a chat's log and a search cost the same within noise (the numbers are in the pull request).

## Trade-off analysis

Methods that take a reader and ignore it (leases, cursors) invite a reader who isn't looked at. The alternative, a method with no reader, can't be told from one that forgot it; the reflection test can. Taking `ON CONFLICT DO NOTHING` out of a save costs one lookup of the ids it writes, and makes a hidden row a refusal and never a silent no-op.

## Consequences

- **Breaking:** an application's own `Storage` takes `reader: Reader` in each read and write, and `Transaction.save` takes `privately`. The release notes say: *"`Storage`'s methods all take a required keyword-only `reader: Reader` (leases, cursors, `workspaces` and `head_seq` take it and ignore it), `Storage.transaction` too, and `Transaction.save` takes `privately`. `drop_revisions` refuses a reader that is not everyone's. The SQL tables get `private_to` and `origin_private_to` columns (migration 0009), null for every row. An application with its own `Storage` adds the argument and the columns, and uses `artifactr.workspace.marks`; its tests can run `tests/workspace/test_private_rows.py`."*
- Private rows need what comes next to exist at all: `_transact` deciding what is private, the Runner's reading a thread before it takes its log, no online evaluator given a private chat, and a handle for `LogFeedbackSource` and a connected app's token that keeps the actor and reads nobody's rows; and the policy on the blobs, which is another migration chain.
- Rolling back past 0009 is refused while a private row exists.
- Where row-level security is off (SQLite, memory, or a PostgreSQL without the option), the reads' filters hold alone.

## Action items

1. [x] The columns, filters, policies, the write rule, streams and search, on memory, SQLite and PostgreSQL; the migration, with a downgrade that refuses.
2. [ ] A public row may not name a private item: a shared chat that focuses a private file, or whose tool names one, is refused (part 2).
3. [ ] `collect` and `sweep_tombstones` refuse a handle whose reader is not everyone's once a row can be private (design correction 5): before anything can be made private. Neither can tell, so they refuse every such handle; today the template and docplan open a keeper for both.
4. [ ] `_transact` decides what is private, behind a setting of its own.
5. [ ] The Runner reads a thread before it moves a cursor; no evaluator is given a private chat.
6. [ ] The policy on the blobs, in the files' migrations.

## Amendment (2026-12-27): the rows of a page are read by their keys, in a second statement

The read of §4 was one statement, `WHERE seq IN (SELECT ... UNION ALL ...)`. Its plan is steady only while PostgreSQL plans it with the page's numbers. A prepared statement is planned that way for its first five uses and then, if it looks no dearer, with a generic plan, which knows neither where the page starts nor how long it is. For that plan the planner chose a nested loop that runs the two limited ranges again for each row of the workspace's log: 1,200 events, a page of 100, a person's handle: 3 ms on the plans of the first uses and 20 to 25 ms after (`EXPLAIN (ANALYZE, BUFFERS)`: *Nested Loop Semi Join*, *Rows Removed by Join Filter: 94950*, the ranges *loops=1000*). With 50,000 events and a page at the log's end the generic plan was a fast one (0.3 ms planned, 4.5 ms through the storage on main, 0.08 ms and 4.1 ms now), so what is shown is a plan that is wrong at some sizes, not one that grows with the log. A keeper's read was never that shape.

The read is now two statements of one session. The first is the `UNION ALL` of the two limited ranges, cut to the page, and it alone decides which rows are the page, in one snapshot as §4 requires. The second reads those rows by their keys, in chunks of 500. It cannot miss a row: the first found only what is committed. It asks again who may read each, since it sees what is committed after the first: a row made private to someone else in between is not given. A test asks PostgreSQL for the generic plan of every statement a person's and a keeper's read runs, and fails on a *Semi Join* or a sequential scan of the log. Measured on the same log, medians: page of 100 after 900 events, 3.0 ms before §4's change, 20 to 25 ms with it, 3.9 ms now; replay of 1,200 events 19, 110 to 130 and 33 ms.
