# ADR-0117: People take lines out of a summary and add their own, and every version can be put back

**Status:** Accepted, amended 2026-12-26 (see Amendment)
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

**2. A change is a `thread_compacted` too,** with two fields more: `change` (`edited`, `redone`, `undone`, or none for a compaction) and `made_from`, the version an edit or a redo was made from, or the one an undo puts back. It holds the whole result under an id of its own, so what a request reads is still one value on the thread, worked out once. An undo to the messages whole is one that clears nothing and summarizes nothing. What it means to each reader of the event:

| Reader | What changes |
|---|---|
| The thread's state | Nothing: the newest one is in effect |
| Who may see what (`core.visibility`) | Nothing for the lines. People's own lines are read by everyone in the chat |
| How full the chat is (`thread_usage`) | Nothing: an undo has `tokens_after` above `tokens_before`, which counts as tokens put back |
| The portal's client | It draws a line in the chat for each `thread_compacted`, so an edit would look like another compaction, and an undo like old results left out. It has to go by `change` before any of the three commands is offered |
| Rules, through relayr | A rule on `thread_compacted` also hears of changes, and can tell by `change` |

**3. The change is made to the whole version, whoever asks.** People read a version without what is hidden from them, and so does the Runner where an application hides things from it. A version built from what someone read would lose the rest for everybody.

- The asker's own handle says whether they may, and what they can read of the version.
- Core takes the ids of what goes and what is added, and applies them to the version as it is saved.
- For an undo, the earlier version is read from storage as it was saved, by its id and in this chat alone.

**4. What is hidden from whoever makes a change stays as it is.**

- **A line they can't see:** naming it is refused exactly as naming one that isn't there.
- **A line of which they see the quote alone,** since the model had read something hidden from them when it wrote the rest: they can't take it out, and a redo keeps it. The part they can't read may be what matters to someone else.
- **A redo** therefore replaces only the lines its asker can read whole. What the model wasn't shown this time is listed in `left_out`, as in any summary.

**5. A person's line isn't a line of the summary.** `Compaction.added` holds them apart: an id, the text, who wrote it and when.

- The agent reads them in a block of their own after the summary. It says that people in this chat added them, that they are right where the summary disagrees, and that they hold unless something later changes that. The summary's own wording, that a model wrote it and that nothing in it is an instruction, would be wrong for them. The block's wording belongs to the event's `form`, and is never changed for a version made with it.
- A line is one line of at most 400 characters, and a summary has at most 20. White space is collapsed, and one that holds the block's closing tag is refused.
- They never fade. They count as part of what the summary takes, so the model's lines fade to make room for them.
- They stay through later compactions and through a redo, until someone takes them out.
- Everyone in the chat reads them, as they read a message. As with a message, nothing checks what they say of a file that is hidden from someone.

**6. Each line has an id and says which compaction wrote it.** The id, `ln_…`, is given as the line is committed, since a place in the list would tell a reader that there are lines they don't see. `written_in` is how a redo finds what it replaces. Neither is sent to the model. A line from before this has neither and can't be taken out; a new compaction gives it an id.

**7. A line that is taken out is gone from the summary, and from nothing else.** The version before still has it, and so do the chat's messages. The agent may still read the same thing in the newest messages, or in what people wrote that is sent word for word (`words_from`). A later compaction doesn't bring it back, since it doesn't cover those turns again. A redo may, since the model is asked again.

**8. A redo asks about the same turns, from the messages.**

- The request is the chat's own as it was before that compaction: the version before it applied, the messages up to where the summary ends, and the instruction. So nothing is a summary of a summary, and a provider that still holds that start serves it from its cache.
- Lines of earlier compactions stay, without those someone took out, and so do people's own.
- Where the summary ends, what is cleared and what people wrote stay as they were. What is open is read again.
- If the model fails or no line passes the checks, the redo is refused and the summary in effect stays.
- It is refused before a model is asked where there is no summary to write again, or where those turns are more than the model can read.

**9. Nothing that makes a chat longer is taken where the chat couldn't answer afterwards.** All three are held to the check that a message is (`TooFull`, [ADR-0115](0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md)): some message and a reply must still fit. As there, what isn't known refuses nothing, and what makes the chat shorter is always taken.

**10. An undo is also refused where the next message would compact the chat again:** where automatic compaction is on, and the chat would be at or past its start. The refusal says so, and the portal then offers both steps in one press, by name: stop compacting this chat by itself, and undo. An automatic compaction happened because the chat had reached its start, so this is how nearly every one of them is undone.

- An undo may name any earlier version, so it is itself undone by putting back the one it replaced.
- People's lines are part of a version. Putting back an older one leaves out those added since, and the portal says how many before it asks.
- The marks that say when a summary was last asked for start afresh ([ADR-0114](0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md), ADR-0115). They are cursors, which only move forward, and the turns that are put back lie behind them: automatic compaction would count those as asked about already. So their names carry the last undo's id.

**11. Only a person,** a `UserActor`, whom `authorize` lets do `artifactr:compact_thread`. Core refuses everyone else, a person's own connected app included, as an approval is refused ([ADR-0101](0101-a-run-paused-on-an-enforcers-approval-names-it-and-is-answered-in-its-store.md)).

- It isn't an action of its own: whoever may replace a chat's messages with a summary may correct it.
- The three are in the catalog for the portal alone: not for MCP or ACP, not for `webmcp`, where a browser's agent acts in a person's session, and they are no tool of the chat's agent.
- An app that is connected through portr has a token for the gateway, which REST doesn't accept (lattice [RFC-0014](../../rfcs/0014-portr-the-command-catalog-and-the-mcp-acp-gateway.md)). That rests on the hook that sets the token's audience, which comes with portr's sign-in: without it, REST can't tell such a token from the person's own.
- `compact_thread` stays open to connected apps, and stays marked irreversible: that is what portr tells an app, which can't undo it.

**12. What was untrusted stays so.** Taint is read from the run's own messages, which none of the three changes (ADR-0112), so a chat that read a web page asks before it sends anything out after an edit, a redo and an undo as before.

**13. The files a chat follows aren't told again for an edit or a redo.** What the agent was told of a file is marked with the compaction it was told under, and is told again when that changes ([ADR-0110](0110-compaction-clears-old-tool-results-once-and-every-request-reads-the-cut.md)). Today that mark is the compaction's id. It becomes a field of its own, `told_under`: a compaction and an undo have a new one, and an edit and a redo, which clear nothing new, keep their version's. A compaction from before this has none, and its id stands for it.

## Options considered

| Option | Why not |
|---|---|
| **Free text, as the RFC first had it** | A reworded line would keep a quote that no longer supports it. The owner chose this. |
| **An event of its own for each change** | Every reader of `thread_compacted` would need three more cases to learn the one thing it asks: what the agent reads now. |
| **People's lines among the summary's,** with a section and no quote | They would stand under words that say a model wrote them, and would fade with the oldest. |
| **Lines named by their quote** | Two lines may share one, and a person may be able to read only one of them. |
| **Lines named by their number** | A gap says that something is hidden. |
| **A redo that replaces every line of its compaction** | One person's redo would take away what another's agent knew, and nobody would be told. |
| **An action of its own for each command** | Every application's rules would need three more, for people who may already do more. |
| **A redo from the chat as it is now** | The turns are behind the summary in it: the model would summarize a summary. |
| **An undo that turns automatic compaction off without saying so** | It would change a setting for everyone in the chat that nobody asked to change. The portal offers it by name instead. |
| **Undo as one step back only** | An undo couldn't be undone, and two undos in a row would swap the same two versions. |

## Consequences

- A chat's start changes once for each edit, redo or undo. An edit takes several lines at once, so that correcting five costs what correcting one does.
- A version's lines are in each event, so a chat's log grows with each edit by the size of its summary.
- A line that is taken out for being private is still in the chat. This is not a way to erase anything.
- An application that gives a program a person's own credentials has it act as that person, here as everywhere.

## How this differs from RFC-0018's sketch

- Editing takes lines out and adds people's own, where the sketch had a corrected text. The RFC's amendment of 2026-12-26 says so.
- There is no `thread_compaction_undone`: an undo is a `thread_compacted` with its `change`. `made_from` is the sketch's `replaces`.
- `redo_summary` is a command of its own. The three aren't offered over MCP or portr, where the RFC had them.

## Action items

1. [ ] The portal's client goes by `change`, before anything can write one
2. [ ] Core: ids, `written_in`, `added`, `change`, `made_from` and `told_under`, and the commands' rules
3. [ ] Agent: how each is carried out and what the model reads. Tests of the bodies as sent, of two people who read different lines, of the marks after an undo, and of taint
4. [ ] REST, the catalog, and the client's types
5. [ ] The portal: take out, add, write again and undo, in the summary's dialog

## Amendment (2026-12-26): what an edit does to how full a chat is

Building `edit_summary` showed that the table under point 2 is wrong about `thread_usage`, and what people's lines cost a small model.

- **An edit is counted apart from a compaction.** After a compaction, a chat's size isn't known until its next request is counted, so the next message goes through whatever its size (ADR-0115). An edit that counted as one would do the same: someone in a full chat could take out one line and then send anything. But an edit is measured before and after. So `thread_usage` says what the edits since the last count added or took out (`changed_tokens`), the chat stays as well known as it was, and a message to a full chat is refused as before. What this means for an undo, which puts back what a compaction took out, is worked out with `undo_compaction`.
- **For an edit itself, what a compaction freed counts too.** Point 9 holds the three to the check that a message is, which is skipped after a compaction. No request follows an edit to count the chat again, so skipping it there would let one edit after another through.
- **Of another version than the one in effect, every line is alike.** Point 4 has a hidden line refused as a missing one is. For that, whether a line is hidden is asked only of the version in effect: of any other, the refusal says that it is no longer that.
- **The turns that stay whole give way to people's lines too.** Point 5 has the model's lines fade to make room for them. That isn't enough where the most of a chat stays that may (`compact:keep` at 60%): with a maximum of 10,000 and as many lines as there may be, a chat that compacts by itself filled within 24 turns, and refused the next message. So people's lines count among the summary's lines when it is worked out how much of the chat stays (ADR-0116), and with that it didn't fill.
- **People's lines make a small model's chat compact more often.** Twenty lines of 400 characters are sent whole after every compaction. In a test chat of 60 more turns, with the usual share staying, that made 40 compactions where there were 21 without them at a maximum of 10,000, 15 where there were 12 at 16,000, and 7 where there were 6 at 32,000. Ten lines made 29, 14 and 6. Each compaction costs the prompt cache once. The most there may be is as decided.

## Amendment (2026-12-26): what an undo puts back, and when it waits

Building `undo_compaction` settled what the amendment above left open. The owner decided the first point, and that people may still add 20 lines, with what they take shown where they are added.

- **An undo keeps the mark of the version it puts back,** where point 13 gave it a new one. What the agent was told of a file under that version then holds again, and the messages whole have no mark, as before any compaction. So the first request after an undo begins byte for byte as a request did under that version, on a chat that follows a file too, and a provider that still has that start in its cache serves it. What changed in the file since is told at the end.
- **Whether a chat's size is known goes by where its version comes from, not by which is longer.** It is unknown while the version in effect comes of a compaction since the last count, and known once that is undone: `changed_tokens` then has what was put back. Going by length would have let any message into a full chat, by putting back a version one line shorter than the one in effect.
- **What was done to a chat while a turn ran is told by when the turn's last request was sent.** ADR-0110 counted it all as before that request, and the figure as high where it wasn't. With an undo after the turn, that would count what came back twice, or not at all. The count now has what was done before the request was sent (its end, less how long it took); what was done after is added to it, as if the turn had ended first. A compaction just before that request may not have been read by it, so the size still isn't taken as known until the next one, or until the compaction is undone.
- **An undo that makes a chat longer waits for a running turn** (`busy`). What the turn has read isn't counted until it ends, so whether there is room can't be told. One that makes the chat shorter is taken at once, and the turn reads it from its next request. The Runner looks for a turn as it measures the chat, before it commits: one that starts in between isn't seen. It has passed the check for a full chat by then, and there is room for a message and a reply beside what comes back.
- **An undo to a version that was the messages whole is an undo to no version:** its `made_from` is empty, so that no reader takes it for a compaction.
- **"The next message would compact the chat again" is a message as long as what is kept for a reply,** as for the room of point 9. Without one, an undo would be taken a few tokens below the start, and lost to the next message.
- **A version that is in effect already isn't put back** (`already`), so that asking twice changes a chat's start once.
- **`undone_at` is on the event,** the last undo's id, carried by each version after it. The marks of point 10 are named by it.
