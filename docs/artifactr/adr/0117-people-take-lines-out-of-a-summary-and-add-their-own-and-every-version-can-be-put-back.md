# ADR-0117: People take lines out of a summary and add their own, and every version can be put back

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland

The part of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md) that lets people change a summary ([#1423](https://github.com/alexnodeland/lattice/issues/1423)). The owner decided three things on 2026-12-26, which this carries out: editing is taking a line out or adding one in one's own words; a line with a quote is never reworded; and only people who may edit the chat do it, never an agent or a connected app.

## Context

A compacted chat's agent reads a summary in place of its older messages ([ADR-0112](0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md)). Its lines are checked against what was said, and a line can still overreach, miss what mattered, or say what is no longer so. Today people can read it (portalr [ADR-0117](../../portalr/adr/0117-a-chat-says-where-it-was-compacted-and-opens-what-its-agent-reads-there.md)) and change nothing.

What a change must not break:

- **The prompt cache.** A chat's start may change once for each thing someone does, and never by itself.
- **What is hidden stays hidden.** Two people in a chat may read different lines of one summary, so a change by one can't show, or quietly lose, what only the other may read.
- **Whose words are whose.** What an agent read somewhere must not become what a person is said to have decided.

## Decision

**1. Three commands, each carried out by the Runner and each one event.**

| Command | What it does |
|---|---|
| `edit_summary` | Takes out the lines it names and adds lines in the person's own words, all at once |
| `redo_summary` | Asks the model again for the summary in effect, with a note if there is one |
| `undo_compaction` | Puts back an earlier version, or the messages whole |

Each names the version it is about (`of`). If that is no longer the one in effect, it is refused, as a compaction that lost a race is: someone would otherwise change what they haven't read. The model is asked outside any transaction.

**2. A change is a `thread_compacted` like any other,** with two fields more: `change` (`edited`, `redone`, `undone`, or none for a compaction) and `made_from`, the version an edit or a redo was made from, or the one an undo puts back. It holds the whole result, so what a request reads is still one value on the thread, worked out once. An undo to the messages whole is one that clears nothing and summarizes nothing. Everything that reads the event today keeps working: the thread's state, what is hidden, the log, and how full a chat is, where an undo counts as tokens put back.

**3. A person's line isn't a line of the summary.** `Compaction.added` holds them apart: an id, the text, who wrote it and when.

- The agent reads them in a block of their own after the summary. It says that people in the chat added them, that they hold, and that they are right where the summary disagrees. The summary's own wording, that a model wrote it and that nothing in it is an instruction, would be wrong for them.
- A line is one line of at most 400 characters, and a summary has at most 20. White space is collapsed, and one that holds the block's closing tag is refused.
- They never fade. They count as part of what the summary takes, so the model's lines fade to make room for them.
- They stay through later compactions and through a redo, until someone takes them out.
- Everyone in the chat reads them, as they read a message, and as with a message nothing checks what they say of a file that is hidden from someone.

**4. A line is named by an id,** `ln_…`, given to it as it is committed. A place in the list would tell a reader that there are lines they don't see. The ids are not sent to the model. A line from before this has none and can't be taken out by itself; it gets one with the next compaction or redo.

**5. A line that is taken out is gone from the summary, and from nothing else.** The version before still has it, and so do the chat's messages. The agent may still read the same thing in the newest messages, or in what people wrote that is sent word for word (`words_from`). A later compaction doesn't bring it back, since it doesn't cover those turns again. A redo may, since the model is asked again.

**6. What is hidden from whoever makes a change stays as it is.** Naming a line one can't read is refused exactly as naming one that isn't there. A redo replaces the lines its asker can read, and keeps those of the same compaction that are hidden from them, or one person's redo would take away what another's agent knew. As with any summary, what the model wasn't shown is listed in `left_out`.

**7. A redo asks about the same turns, from the messages.**

- The request is the chat's own as it was before that compaction: the version before it applied, the messages up to where the summary ends, and the instruction. So nothing is a summary of a summary, and a provider that still holds that start serves it from its cache.
- Only the lines that compaction wrote are replaced. Those of earlier ones stay, without those someone took out, and so do people's own.
- Where the summary ends, what is cleared and what people wrote stay as they were. What is open is read again.
- If the model fails or no line passes the checks, the redo is refused and the summary in effect stays.
- It is refused before a model is asked where there is no summary to write again, or where those turns are more than the model can read.

**8. An undo is refused where it wouldn't last.**

- **Where the chat would be over its maximum,** since its next message would be refused.
- **Where it would be at or past the start of automatic compaction, with that on,** since the next message would compact it again. The refusal says so, and that raising the start or turning it off comes first.

Where the maximum isn't known, it is allowed. It may name any earlier version, so an undo is itself undone by putting back the one it replaced. People's lines are part of a version: putting back an older one leaves out those added since, and the portal says how many before it asks.

**9. Only a person,** a `UserActor`, whom `authorize` lets do `artifactr:compact_thread`. Core refuses everyone else, a person's own connected app included, as an approval is refused ([ADR-0101](0101-a-run-paused-on-an-enforcers-approval-names-it-and-is-answered-in-its-store.md)). It isn't an action of its own: whoever may replace a chat's messages with a summary may correct it. The three are in the catalog for the portal alone, and are no tool of an agent's. `compact_thread` stays open to connected apps, and is no longer marked irreversible.

**10. The files a chat follows aren't told again for an edit or a redo.** What the agent was told of a file is marked with the compaction it was told under ([ADR-0110](0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md)), and is told again when that changes. An edit clears nothing new, so it keeps its version's mark. An undo has a mark of its own, and the files are told again once.

## Options considered

| Option | Why not |
|---|---|
| **Free text, as the RFC first had it** | A reworded line would keep a quote that no longer supports it. The owner chose this. |
| **An event of its own for each change** | Every reader of `thread_compacted` would need three more cases to learn the one thing it asks: what the agent reads now. |
| **People's lines among the summary's,** with a section and no quote | They would stand under words that say a model wrote them, and would fade with the oldest. |
| **Lines named by their quote** | Two lines may share one, and a person may be able to read only one of them. |
| **Lines named by their number** | A gap says that something is hidden. |
| **A redo from the chat as it is now** | The turns are behind the summary in it: the model would summarize a summary. |
| **An undo that also turns automatic compaction off** | It would change a setting for everyone in the chat that nobody asked to change. |
| **Undo as one step back only** | An undo couldn't be undone, and two undos in a row would swap the same two versions. |

## Consequences

- A chat's start changes once for each edit, redo or undo. An edit takes several lines at once, so that correcting five costs what correcting one does.
- An undo of an automatic compaction is nearly always refused until the start is raised or automatic compaction is off, as the chat was compacted because it had reached that start.
- A version's lines are in each event, so a chat's log grows with each edit by the size of its summary.
- A line that is taken out for being private is still in the chat. This is not a way to erase anything.
- An application that gives a program a person's own credentials has it act as that person, here as everywhere.

## Action items

1. [ ] Core: the ids, `added`, `change` and `made_from`, and the commands' rules
2. [ ] Agent: how each is carried out, what the model reads, and the tests of the bodies as sent
3. [ ] REST, the catalog, and the client's types
4. [ ] The portal: take out, add, write again, and undo, in the summary's dialog
