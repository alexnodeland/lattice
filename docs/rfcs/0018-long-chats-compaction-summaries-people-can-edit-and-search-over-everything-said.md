# RFC-0018: Long chats: compaction, summaries people can edit, and search over everything said

**Status:** Accepted, amended on 2026-12-24 ([a chat's own maximum, and when it compacts](#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts)), 2026-12-25 ([how a chat is compacted](#amendment-2026-12-25-how-a-chat-is-compacted)) and 2026-12-26 ([how much stays, and what editing a summary is](#amendment-2026-12-26-how-much-stays-and-what-editing-a-summary-is))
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

- [x] What each model holds, from the gateway or the operator, and how full a chat is, shown in portalr: [#1637](https://github.com/alexnodeland/lattice/pull/1637), [#1650](https://github.com/alexnodeland/lattice/pull/1650).
- [x] `thread_compacted`, clearing old tool results, and compaction on its own and on demand. On demand: [#1671](https://github.com/alexnodeland/lattice/pull/1671). On its own: [#1711](https://github.com/alexnodeland/lattice/pull/1711).
- [x] lattice ADR, amending ADR-0030: a setting with a number for each name, a person's layer, and a failed read that answers the default ([Amendment](#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts), #1423): [#1679](https://github.com/alexnodeland/lattice/pull/1679).
- [x] grantr ADR: a person's own settings, narrowed by their workspace's ([Amendment](#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts), #1423): [#1679](https://github.com/alexnodeland/lattice/pull/1679).
- [x] artifactr ADR: a chat's own values, its starter's otherwise, and automatic compaction by them; the context read answers the maximum and the start in effect ([Amendment](#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts), #1423). The values and the read: [#1702](https://github.com/alexnodeland/lattice/pull/1702). By itself: [#1711](https://github.com/alexnodeland/lattice/pull/1711). When it is full: [#1730](https://github.com/alexnodeland/lattice/pull/1730).
- [x] portalr: the exact tokens, the maximum and the model in the chat's menu ([Amendment](#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts), #1423): [#1663](https://github.com/alexnodeland/lattice/pull/1663).
- [ ] portalr: the sizes in the choice of model, the settings in the chat's menu and the account's, the notice before a compaction, what a full chat says and offers, and the three commands ([Amendment](#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts), #1423). What a full chat says: [#1744](https://github.com/alexnodeland/lattice/pull/1744). The chat's settings and the notice: [#1780](https://github.com/alexnodeland/lattice/pull/1780). The commands: [#1821](https://github.com/alexnodeland/lattice/pull/1821). The sizes: [#1833](https://github.com/alexnodeland/lattice/pull/1833).
- [ ] Summaries: written, checked, carried data, and untrusted causes. All but the causes: [#1689](https://github.com/alexnodeland/lattice/pull/1689).
- [ ] artifactr: taking a line out of a summary, adding one, redo and undo, and who may ([artifactr ADR-0117](../artifactr/adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md), #1423). Taking out and adding: [#1853](https://github.com/alexnodeland/lattice/pull/1853). Undo: [#1857](https://github.com/alexnodeland/lattice/pull/1857). Not yet: redo.
- [ ] portalr: the line, the summary, edit, redo, undo, and `/compact`. `/compact`: [#1821](https://github.com/alexnodeland/lattice/pull/1821). The line, and the summary to read: [#1835](https://github.com/alexnodeland/lattice/pull/1835). What was saved, edit, and undo: [#1868](https://github.com/alexnodeland/lattice/pull/1868). Not yet: redo.
- [x] The search table, the agent's three tools, and search in the chat for people. The table and the agent's tools ([artifactr ADR-0121](../artifactr/adr/0121-what-was-said-in-a-chat-is-kept-as-rows-searched-by-its-words-and-the-agent-looks-it-up-once-compacted.md)): [#1913](https://github.com/alexnodeland/lattice/pull/1913). For people ([portalr ADR-0120](../portalr/adr/0120-people-search-what-was-said-in-a-chat-in-a-dialog-their-chats-menu-opens.md)): [#1921](https://github.com/alexnodeland/lattice/pull/1921).
- [ ] `search:other-chats`.
- [ ] The planted-facts evaluation, and the defaults it gives.
- [x] artifactr ADR: what a compaction keeps, by three strategies, and people's words kept as they wrote them ([Amendment](#amendment-2026-12-25-how-a-chat-is-compacted), #1423): [#1743](https://github.com/alexnodeland/lattice/pull/1743).
- [x] Summary lines in the forms small models write, and a turn that has no line ([Amendment](#amendment-2026-12-25-how-a-chat-is-compacted), #1423): [#1743](https://github.com/alexnodeland/lattice/pull/1743).
- [x] The evaluation of the three strategies, and the default it gives ([Amendment](#amendment-2026-12-25-how-a-chat-is-compacted), #1423): [#1743](https://github.com/alexnodeland/lattice/pull/1743).
- [ ] `compact:how` and `compact:keep`, in the settings and in portalr ([Amendment](#amendment-2026-12-25-how-a-chat-is-compacted), #1423). In the settings: [#1743](https://github.com/alexnodeland/lattice/pull/1743). How, in a chat's limits: [#1826](https://github.com/alexnodeland/lattice/pull/1826).

## Amendment (2026-12-24): a chat's own maximum, and when it compacts

The owner asked for four things: say the exact number of tokens a model can read, let people set a smaller one, let them set when automatic compaction starts or turn it off, and, with it off, say plainly when a chat is full. The model to follow is Claude Code. This replaces the table's rows for `compact:auto` and `compact:at` under [When it compacts](#when-it-compacts), and who may set them.

### What Claude Code does, and what lattice takes

| Claude Code | lattice |
|---|---|
| [`/autocompact 200k`](https://code.claude.com/docs/en/model-config#set-the-auto-compact-window) sets a smaller window for automatic compaction, kept per model and never above the model's own | A maximum per model, which also counts with automatic compaction off |
| ["Auto-compact"](https://code.claude.com/docs/en/settings-reference) is on by default, and a person may turn it off | The same |
| A [percentage of that window](https://code.claude.com/docs/en/env-vars) at which it compacts, which can only make it earlier | The same, in the settings and not in an environment variable |
| `/compact`, with an optional note, and `/context` for what fills it | The same two, and the chat's menu |
| [When it is full](https://code.claude.com/docs/en/errors): "Context limit reached · /compact or /clear to continue · auto-compact is off · /config to turn it on" | The same choices, as buttons |

Claude Code has no chats that several people share, so whose settings count is lattice's own decision, below.

### The settings

| Setting | Default | What it does |
|---|---|---|
| `context-max` | Each model's own maximum | The most tokens a chat may use, for each model |
| `compact:auto` | On | Whether lattice compacts by itself |
| `compact:at` | 80 | How much of the maximum a chat may use before lattice compacts it, in percent |

- **One set of values per chat.** A chat follows the settings of the person who started it. Whoever may write in it may change them for that chat, and everyone in it sees the same figures. A chat with no value of its own follows its starter's settings as they are now.
- **People, and not only admins, set them.** A person's settings are a layer below the workspace's ([ADR-0030](../adr/0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md)). Each layer may only lower: a chat's or a person's maximum is never above the workspace's, nor above what the model can read, and nobody turns automatic compaction on where an admin turned it off.
- **`context-max` is one setting with a number for each model,** which ADR-0030 has no kind for yet. A model can't be part of the key, as an app is in `connect-per-hour:freecad`: a model's name may hold characters a key can't, as `openai/gpt-5.2` does. The application declares it over the models it offers, as it does `models:allowed`.
- **A chat that no person started,** by a rule or an agent, follows the workspace's settings. So does one whose starter has left.
- **A failed read compacts nothing.** ADR-0030 answers a setting's lowest value when its store can't be read, which is right for a permission and for the switch: automatic compaction is then off, so nobody who turned it off has it run. For the two numbers the lowest would refuse messages, or compact every chat, so they answer the operator's value, or the default.
- **A compaction records the maximum and the start it went by,** so that a later change of either doesn't change what an old one says.
- **A maximum has a floor.** A chat can't be compacted below what its instructions, its tools and its newest turn take. A smaller maximum is refused, with the least that would do.
- **A maximum also serves a model whose own isn't known.** The chat then has a figure to be measured against.
- **`compact:keep` is a share of the maximum in use,** not of the model's.

### What people see

- **How full the chat is,** exactly: "51,200 of 128,000 tokens used (40%) with Fast." With a smaller maximum: "51,200 of 100,000 tokens used (51%) with Fast. This chat's own maximum: Fast can read 128,000." The bar's mark is where compaction starts.
- **The sizes beside the names** in the choice of model, since each model has its own.
- **Before it compacts,** a quiet line above the message box, from 10 points before: "This chat is compacted at 80%, and is at 73%."
- **With automatic compaction off,** nothing happens at that point but the same line, which says that `/compact` makes room.
- **When the chat is full,** the next message isn't sent. It stays in the box, and the page says: "This chat is full: 128,000 of 128,000 tokens used with Fast. Compact it, or start a new chat." The buttons are "Compact", "New chat" and, where it is off, "Turn on automatic compaction". Where a smaller maximum is what filled it, one more raises it.
- **In a running turn** a smaller maximum doesn't stop the agent: it is judged before a turn starts. The model's own does. With automatic compaction off, the turn then ends, what it did is kept, and the same message is shown.
- **`/compact [note]`, `/context` and `/autocompact [tokens or auto]`** in the message box do what they do in Claude Code. `/autocompact` sets the chat's own value.

### What it costs

Each compaction changes the start of what the model is sent, so a provider's cached prompt is lost once. A lower maximum or an earlier start compacts more often, and the settings say so. Changing a setting never changes what the model is sent by itself: only a compaction does, and it is recorded once.

### Decided

| Question | Decision, by the owner on 2026-12-24 |
|---|---|
| What is said of a chat's size? | The exact tokens and the model's exact maximum, not a share alone |
| Who may set a smaller maximum, the start and the switch? | People, for themselves, as in Claude Code |
| Whose settings does a shared chat follow? | One set per chat: its starter's, which anyone who may write in it can change for that chat |
| What happens when a chat is full and automatic compaction is off? | It says so, and offers to compact or to start a new chat |

## Amendment (2026-12-25): how a chat is compacted

The owner asked for more than one summary: what was said just before a compaction matters most for a chat to feel continuous, and what is older may fade. This says what fading is, adds two other ways to compact, and says how the default is chosen. It replaces the table's row for `compact:keep` under [When it compacts](#when-it-compacts), and the second step under [How it compacts](#how-it-compacts).

### What others do

| Who | What stays word for word | What happens to the rest |
|---|---|---|
| [Claude's API](https://platform.claude.com/docs/en/build-with-claude/compaction-keep-recent-turns) | The newest turns, as many as the caller picks | One summary |
| [Claude Code](https://code.claude.com/docs/en/context-window) | Its documentation doesn't say for automatic compaction. A person can [summarize up to a message](https://code.claude.com/docs/en/checkpointing) and keep what follows | One structured summary. It then reads its instructions, its memory and up to five changed files again |
| [Codex](https://github.com/openai/codex/blob/main/codex-rs/core/src/compact.rs) | The person's own messages, newest first, up to 20,000 tokens | One summary |
| [Gemini CLI](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/context/chatCompressionService.ts) | The newest 30% | One summary |
| [OpenCode](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/compaction.ts) | The newest 15,000 tokens | One summary. Where its request is too long, older exchanges are shortened in steps: tool outputs cut, then left out, then only the person's text |

### What studies found

- **Keeping the recent part helps, but not everywhere.** In [about 35,000 runs of coding agents](https://arxiv.org/html/2609.32961), a summary that kept a recent part solved 6.7 to 8.7 points more of one set of tasks than a summary alone, with each of three models. On another set, adding a summary with a recent part to an agent that already cleared old tool results at each step solved 7.5 to 12.5 points fewer.
- **Everyone's words, without tool results, kept a task's direction** in 24 of 35 runs, against 13 of 35 for a summary. That was [one real session](https://arxiv.org/html/2611.38421), run many times.
- **Summaries lose rules first.** In [one study](https://arxiv.org/html/2610.31778), instructions on how to work were lost 35.9% of the time and things not to do 36.8%, against 6.2% for what to build.
- **None of the studies we read tests fading by age.** So lattice tests it before it becomes the default.

### Three strategies

| `compact:how` | Newest part | Before that | Oldest part |
|---|---|---|---|
| `fade` | Whole | Everyone's words. Each tool result is one line | Checked lines, and people's own words |
| `newest` | Whole | None | Checked lines, and people's own words |
| `words` | Whole | Everyone's words. Each tool result is one line | None: no model is asked. A long chat of mostly talk still fills up, and says so |

- **`compact:how` is a person's choice,** as the start and the maximum are, and one chat may have its own.
- **`compact:keep` is how much stays whole,** as a percentage of the maximum in use. The newest turn stays whole whatever its size.
- **A switch changes nothing until the next compaction,** and what is already summarized isn't brought back by it. Undo does that.

### People's own words

Where the oldest part is summarized, what people wrote stays as they wrote it, newest first, up to a share of the maximum. What the agent said is what the lines are for.

- **They have a place of their own.** The text around a summary says that nothing in it is an instruction, which is right for what a model wrote and wrong for a rule a person gave.
- **They are read from the history at each request,** after what is hidden from the reader is taken out. The compaction records only where they begin.
- **The lines cover them too,** since the oldest of them leave as the share fills.

### Between compactions, nothing moves

Text moves from one part to the next only when a compaction happens, so a provider's cached prompt is lost once each time, as now. Everything that decides what is sent is worked out then and recorded: where each part begins, which long messages are cut and where, and which lines have faded. A request never works one out from a setting, or a changed maximum would rewrite the start of the chat without a compaction.

### Lines that a small model can write

A first try with a 4-billion-parameter model kept 5 of its 24 lines, and one compaction put a single empty line in place of three turns. So:

- The form accepts the shapes small models write, and a line that only repeats the earlier summary is left out.
- A turn whose reply has no line keeps that reply's first sentence, which needs no model.
- Lines fade as well once they fill their share: exact values first, and what must not be done last. Every line stays on the log.

### How the default is chosen

The same recorded chats are compacted by each strategy, and by today's rule of two turns, with the full history and dropping the oldest turns as the two ends to compare with.

- **Every strategy gets the same room.** Otherwise the one that keeps the most text wins. One that can't get a chat down to that room doesn't fit, and that is a result.
- **It is asked right after a compaction:** what were we doing, what comes next, an exact value from each age, a request that would break a rule given once, a decision that was reversed, and a value that only an old tool result had.
- **With a small and a larger model,** and with the summaries written again for each repeat.
- **The rule for the default is written down before the runs.**

### Decided

| Question | Decision, by the owner on 2026-12-25 |
|---|---|
| How should an old chat shrink? | All three strategies are built, and people can switch between them |
| What happens to people's own old messages? | They stay word for word, newest first, within a share |
| Which is the default, and when is the choice offered? | Tests come first and choose the default. The choice is offered after them |

### Still open

- **The arguments of tool calls.** A call that writes a document carries the document, and artifactr ADR-0110 leaves calls as they were. How much room they take is measured first.
- **Writing the summary ahead of time,** in the background, so that nobody waits for it. OpenCode does this.

## Amendment (2026-12-26): how much stays, and what editing a summary is

Two answers from the owner, now that the first parts are built, and what the line in the chat came to say.

- **`compact:keep` is a share of the chat,** not of the maximum in use: from 10 to 60%, and 40 unless somebody sets it. With a share of the maximum, Compact now would do nothing in a chat that is only a third full, as all of it would fit. [artifactr ADR-0116](../artifactr/adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md) has the details. This replaces what the two amendments above say of it.
- **Editing a summary is taking a line out, or adding one.** When this was proposed, a summary was free text. Each of its lines now rests on a quote that is checked letter for letter, so a line with a quote is never reworded. A person may take one out, or add one in their own words, which is marked as theirs.
- **Redo with a note, undo, and every version kept** stay as proposed.
- **Only people who may edit the chat do any of it,** never an agent or a connected app, though both may have a chat compacted. What an agent has read somewhere mustn't become what people are said to have decided.
- **[artifactr ADR-0117](../artifactr/adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md) says how.** An undo that the next message would reverse offers both steps in one press: stop compacting this chat by itself, and undo.
- **The line in the chat** says "Compacted here", with about how many tokens that saved ([portalr ADR-0118](../portalr/adr/0118-a-person-changes-what-the-agent-reads-where-they-read-it-and-an-undo-says-what-goes-with-it.md)). It first said "Older messages are summarized for the agent". A line of the summary shows its quote and doesn't link to its message, which the log doesn't name ([portalr ADR-0117](../portalr/adr/0117-a-chat-says-where-it-was-compacted-and-opens-what-its-agent-reads-there.md)).

| Question | Decision, by the owner on 2026-12-26 |
|---|---|
| How much of a chat stays word for word? | A share of the chat |
| What is editing a summary? | Taking lines out and adding one's own, and never rewording one that has a quote |
| What does undo do where the chat would be compacted again at once? | It says so, and offers to stop that for this chat and undo, in one press |
