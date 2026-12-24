# RFC-0018: Long chats: compaction, summaries people can edit, and search over everything said

**Status:** Discussion
**Author:** Alex Nodeland
**Created:** 2026-12-24
**Discussion:** the pull request that adds this file

## Summary

A chat may grow longer than its model can read at once. This proposes that lattice compacts it, on its own or when a person asks, and never deletes anything: the thread keeps every message, and only what the model is sent gets shorter. People can open a summary, see what it covers, change it, redo it or undo it. The agent can read the summaries and search the whole conversation. Tracked by [#1423](https://github.com/alexnodeland/lattice/issues/1423).

## Motivation

Every turn sends the model the thread's whole history. A long chat costs more with each message, and in the end no longer fits, and the turn fails. A small local model, as on a home machine, gets there within a few long answers.

Compaction loses things, so how it is done matters. Two recent studies measured it:

- **[A study of coding agents](https://arxiv.org/html/2609.32961).** With one model, clearing old tool results solved about as many tasks as the full history did, and one summary solved 11 points fewer. Which method did best changed with the model. Compacting later did better than compacting early. Who writes the summary mattered most: with models of 9 and 12 billion parameters writing it, tasks solved fell from 53% to 37% and 28%, but only from 68% to 63% and 67% where old results were cleared first. That last test had 25 tasks.
- **[A study of questions asked later](https://arxiv.org/html/2610.27301),** on reading and memory tasks. What is kept for today's question helps little with a later one. Giving back what had been removed raised correct answers from 68% to 78%, against 71% for giving back unrelated text and 89% for the full text. That text was picked with the answer known. On another task, fetching by matching words reached 69% where the full text gave 89%: the hard part was knowing what to fetch.

So lattice clears before it summarizes, and waits until it must. It lets the agent go back to what was said, with a summary that says what there is to find. Search is a second chance, not a reason to compact early.

## Design

### Nothing is deleted

A compaction is a fact on the workspace's log, `thread_compacted`. `Workspace.history` still answers everything. What changes is `load_history`, which builds what the model is sent:

1. The compaction in effect: its summary and what it carries.
2. The messages after it, as they were said.

```python
class ThreadCompacted(_Event):
    type: Literal["thread_compacted"] = "thread_compacted"
    thread_id: ThreadId
    compaction_id: CompactionId
    clears_to: HistoryPosition            # tool results before this are left out
    summarizes_to: HistoryPosition | None # messages before this are in the summary
    summary: str = ""
    carries: Carried                      # data, below
    causes: tuple[Cause, ...] = ()        # what untrusted content it covers
    note: str = ""                        # what the person asked to keep
    model: str | None = None              # None for a person's own edit
    replaces: CompactionId | None = None  # the version it is an edit or a redo of
    tokens_before: int
    tokens_after: int
```

`thread_compaction_undone` puts back the one before it, or the full history.

### How it compacts

In order, stopping as soon as the chat fits:

1. **Clear old tool results.** Each becomes one line that names the tool and says how to read the result again. The newest stay. No model is asked, and nothing people wrote is touched.
2. **Summarize the older turns.** The newest turns stay word for word.

A summary has fixed parts: the goal, decisions and who made them, limits and things not to do, open questions, and exact values such as names, numbers and links. Each line names the messages it comes from.

- **It is checked before it is used.** A line that names a message that isn't there is dropped. An exact value that doesn't appear in the original, letter for letter, is dropped too.
- **It is made from the original messages,** never from an earlier summary, so mistakes don't pile up. A history too long for the summarizing model is summarized in parts, each from the original.
- **It ends between turns.** A compaction never covers a run that is paused, or a tool call without its result: a resumed run needs its own calls to match the answer it waited for. An open question or approval therefore keeps its whole turn, and carrying its id tells the model about it, no more.
- **What must survive is data, not prose.** `Carried` holds the open proposals, pending approvals, followed artifacts, unanswered questions and sources by id. They are read from the log, so the model can't forget one.
- **What was untrusted stays untrusted.** A compaction carries the causes of what it covers, so a chat that read a web page still asks before it sends anything out ([#903](https://github.com/alexnodeland/lattice/issues/903)).

A long turn may fill the model by itself, with many tool calls. Clearing then happens between its steps, in a hook that changes only the request. pydantic-ai's ready-made one, `ProcessHistory`, replaces the run's messages too, so the cleared text would be what the thread saves. A test holds this.

If the summary fails, the chat stays as it was and the turn goes on with what clearing gave. If that still doesn't fit, the turn isn't sent, and the person is told why and what they can do: compact with a note, choose a model that holds more, or start a new chat.

### When it compacts

| Setting | Default | What it does |
|---|---|---|
| `compact:auto` | On | Whether lattice compacts by itself |
| `compact:at` | 80 | How full the chat may get, as a percentage of what its model holds. A workspace may set it lower, to spend less, and never above the operator's. |
| `compact:keep` | 30 | How much of the model the newest messages may fill, kept word for word. |
| `COMPACT_MODEL` | The chat's own | Which model writes summaries. A chat that uses a local model is never sent to a hosted one for this unless the operator names one here. |

- **`compact:auto` and `search:other-chats` are switches,** as integrations are ([ADR-0027](../adr/0027-integrations-switched-per-workspace-through-one-port.md)): a tenant's admins set them, and a workspace's may turn them off. One chat may also turn `compact:auto` off, kept on the thread as its mode is.
- **`compact:at` and `compact:keep` are settings** ([ADR-0030](../adr/0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md)), percentages that each layer may only lower.
- **What a model holds** comes from the gateway's model list, or from the operator's setting for a model the gateway doesn't know. For a local model that is the size its server was started with, which is often less than the model could hold. lattice doesn't know this today, so it comes first.
- **How full a chat is** is what the last request really used, which each run already records (artifactr ADR-0096), plus an estimate for what is new.
- **Choosing a smaller model** for one message (artifactr ADR-0097) is checked the same way, before the turn starts.
- **On demand:** "Compact now" in the chat's menu, or `/compact` with an optional note, such as `/compact keep the budget figures`. It works with `compact:auto` off.

### What people see

- **A line in the chat** where it was compacted: "Earlier messages are summarized for the agent". The messages stay above it, to scroll to as before.
- **The summary,** opened from that line: what it says, the messages each line comes from, what is carried, which model wrote it and how much room it saved.
- **Edit, redo and undo.** A person can correct the text, ask for a new one with a note, or go back to the full messages if they fit. Every version is kept with who made it, and the agent's next turn uses the newest.
- **How full the chat is,** in the chat's menu, with a notice before the first automatic compaction.
- **Search in this chat,** over every message, summarized or not.

### What the agent can do

Once a chat has been compacted, and not before, so a short chat's model isn't given tools it has no use for:

| Tool | What it does |
|---|---|
| `search_conversation` | Finds messages and tool results in the whole conversation by words, newest first among equals, with who said each and when |
| `read_conversation` | Reads the messages around one that was found |
| `read_summaries` | Reads the summary in effect and the ones before it |

- **Search is by words,** in the database lattice already has: PostgreSQL's full-text search, and SQLite's. It needs no model, so it works on a home machine. Search by meaning can come with memory ([#973](https://github.com/alexnodeland/lattice/issues/973)).
- **Other chats** in the same workspace are searched only where `search:other-chats` is on, by a tool of its own, `search_other_chats`. It is off by default. What it returns always counts as untrusted, since the other chat may have read anything. A chat that was restricted to some people is never found from another chat, so its content can't reach people who may not open it.
- **The agent sees what its person may see.** A tool result about a hidden artifact is left out, as it is on every other surface.
- **Each call goes through the enforcer** ([RFC-0011](0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md)). Searching the same chat needs no mark: the chat already carries what it read.

### Commands

`artifactr.compact_thread`, `artifactr.edit_summary`, `artifactr.undo_compaction`, `artifactr.read_summaries` and `artifactr.search_thread` are in the command catalog, so REST, MCP and portr have them too. Compacting, editing and undoing need `artifactr:compact_thread`, which whoever may write in the chat holds. Reading and searching need what reading the chat's history needs.

### Storage

- `artifactr_history` is unchanged.
- A new table holds each message's text for search, written in the same transaction as the history, under the same row-level security. An upgrade fills it for existing chats in the background, and search says when it isn't finished.

### How we know it works

- **Planted facts:** long recorded chats with facts, limits and exact values said early and asked for late. Correct answers are compared for the full history, clearing only, summaries, and summaries with search, on a small local model and a hosted one. The defaults above are first guesses, and these results set them.
- **Nothing carried is lost:** tests with every kind of open item, across several compactions.
- **Untrusted stays untrusted** across compaction, an edit, an undo and a restart.

## Decisions

Decided by the owner on 2026-12-24:

| Question | Decision |
|---|---|
| How far does the agent's search reach? | This chat. Other chats in the workspace only where a setting allows it, off at first. |
| Can people change a summary? | Yes: edit, redo with a note, or undo, with every version kept. |
| When is it built? | After agents' tools go through the enforcer ([#1422](https://github.com/alexnodeland/lattice/issues/1422)), and before Home Assistant. |

## Drawbacks

- A summary is a second account of what was said, and can be wrong. The checks catch made-up references and values, not a wrong emphasis.
- Compacting changes the start of what the model is sent, so a provider's cached prompt is lost once each time. Compacting late and by a lot keeps that rare.
- The search table repeats every message's text.

## Alternatives

- **The model provider's own compaction.** Anthropic's and OpenAI's APIs both offer it. It works only with that provider, and OpenAI's result is encrypted, so nobody could read or correct it.
- **Dropping the oldest turns.** Simpler, but the agent forgets decisions without saying so.
- **Only search, with no summary.** The agent must know that there is something to look for.
- **Waiting for graphr's memory** ([#973](https://github.com/alexnodeland/lattice/issues/973)). It remembers across chats. It doesn't make one chat fit.

## Unresolved questions

- Whether a rule's agent and a code session need the same. Rules' runs are short, and coding agents compact for themselves.
- Whether one person's edit of a summary in a shared chat should notify the others.
- The defaults, which the planted-facts results set.

## Tracking

- [ ] What each model holds, from the gateway or the operator, and how full a chat is, shown in portalr.
- [ ] `thread_compacted`, clearing old tool results, and compaction on its own and on demand.
- [ ] Summaries: written, checked, carried data, and untrusted causes.
- [ ] portalr: the line, the summary, edit, redo, undo, and `/compact`.
- [ ] The search table, the agent's three tools, and search in the chat for people.
- [ ] `search:other-chats`.
- [ ] The planted-facts evaluation, and the defaults it gives.
