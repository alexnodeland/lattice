# ADR-0117: A chat says where it was compacted, and opens what its agent reads there

**Status:** Accepted, amended by [ADR-0118](0118-a-person-changes-what-the-agent-reads-where-they-read-it-and-an-undo-says-what-goes-with-it.md)
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Implements:** the line and the summary of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#what-people-see) ([#1423](https://github.com/alexnodeland/lattice/issues/1423)), without changing one

## Context

After a compaction the agent reads a summary, or fewer tool results, where people still see every message. Until now nothing in the chat said so. Someone whose agent had lost a detail couldn't tell why, or see what it had been left with.

The log has all of it: `thread_compacted` holds the summary's lines, each with the quote it rests on, and how it was made ([artifactr ADR-0112](../../artifactr/adr/0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md), [ADR-0116](../../artifactr/adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md)). artifactr takes out of it what a reader may not see, each time it is read. A page that stays open keeps the events it was sent, so what it holds may be older than what the reader may see now.

## Decision

**1. Each compaction is a quiet line in the chat, where it happened.** It says "Older messages are summarized for the agent", or "Older tool results are left out for the agent" where there is no summary. The RFC wrote "Earlier messages". The newest turns stay whole, though, and they are just above the line, so "earlier" would say something untrue of them.

**2. The line opens what the agent has read since,** in a dialog, which is a sheet on a phone:

- The summary's lines, by what they are about: what people want, what was decided, what not to do, what isn't answered yet, exact values, and how the agent's other replies began.
- Under each, the words it rests on and whose they are: a person, the agent or a tool.
- Whether the agent also still reads what people wrote in the newest of those messages, word for word.
- Folded, the lines the agent no longer reads, where age has dropped them.
- Folded, how it was made: when and by whom, about how many tokens the messages took before and after, the way, the model, the note, and what was open.

A compaction with no summary shows how it was made at once. One that a later compaction has replaced says so.

**3. It is read as it is opened, every time,** and never kept. The page's own state has only where each compaction is and whether it summarized. A file hidden from the reader since then takes its lines out of what they see, though their page has been open all along.

**4. All of it is drawn as plain text.** A model wrote the lines, and anyone may be quoted in them. Neither is Markdown here, and nothing in them is a link.

**5. What the reader can't be shown isn't hinted at line by line.** If no line is left, the dialog says that there are no lines. If the model added no line, or no summary could be made, it says that too, without the reason: the reason may hold a provider's error ([ADR-0032](0032-runs-in-admin.md)).

**6. It is only read here.** Correcting, redoing and undoing a summary come with a decision of their own, and there is no control for them until then.

## Options considered

| Option | Why not |
|---|---|
| **Show the summary in the chat itself** | It would stand among the messages as if someone had said it, and take their room each time. |
| **Fold the messages above the line** | They are what people scroll back to, and nothing has happened to them. |
| **Draw what the page was already sent** | It is quicker, and it may show a line from a file that has been hidden since. |
| **Link each line to its message** | The RFC asks for the messages each line comes from. The log has the quote and not which message it is of, so the quote is shown. To revisit when a line names its message. |
| **List the lines that were refused, with why** | They matter to whoever works on the summaries, and the log has them. |

## Consequences

- A person can check what the agent was left with against what was said.
- Opening it is one read of the log. What draws it is loaded then, in a part of its own (`summary` in the [size budgets](0040-scenarios-against-a-generated-application-and-size-budgets.md)); the line is in the chat's page.
- A chat that is compacted often has a line for each time.
- A very short chat may be larger after a compaction than before, as the summary takes more than it replaces. The dialog gives both sizes as they are.
