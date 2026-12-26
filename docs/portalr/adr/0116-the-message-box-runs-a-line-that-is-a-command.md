# ADR-0116: The message box runs a line that is a command, and sends every other

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Implements:** `/compact`, `/context` and `/autocompact` of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s [amendment](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts) ([#1423](https://github.com/alexnodeland/lattice/issues/1423))

## Context

A chat's size, its limits and Compact now are in the message box's options ([ADR-0107](0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md)). RFC-0018 also wants them as commands typed in the box, under the names people know from Claude Code. artifactr already takes a note with a compaction, and nothing in the portal could give one.

A message may start with a slash too, such as a path. The box has to tell the two apart, and it must never drop or change what someone meant to say.

## Decision

**1. A line is a command only when it starts with a slash and the whole name of a command.** What follows the name is given to the command. Everything else is a message and is sent as it was written: `/etc/hosts is wrong`, `/compacted`, a slash alone, and a command's name anywhere but first.

**2. A slash first in the box lists the commands over it,** and a letter leaves those it begins. The focus stays in the words.

- The arrows choose one, Enter runs it, and Tab finishes its name so that a note can follow.
- A press finishes the name too where something may follow it, as a phone has no Tab, and the box says what: "Add what to keep in mind, or send it as it is." A press on any other runs it.
- With only a slash written none is chosen, so Enter chooses the first and runs nothing yet.
- Escape closes the list and keeps the words.

**3. Each command does what a control of the chat's options does,** and that control's own place says how it went.

| Command | What it does |
|---|---|
| `/compact [note]` | Compact now, with a note for the summary, which is recorded with the compaction |
| `/context` | Opens the options at the chat's size alone |
| `/autocompact 200k` | Sets the most tokens this chat may use with the model in use. `200000`, `200,000` and `1M` work too |
| `/autocompact auto` | Drops this chat's own maximum and follows the settings |
| `/autocompact` | Opens Change limits |

`/autocompact` changes the maximum for everyone in the chat, as Change limits does. It doesn't turn automatic compaction on: where that is off, the answer says so.

**4. What came of a command is said under the words, until they change.** One that couldn't be done puts its line back in the box, to be put right or tried again, unless something else was written since. A compaction may take minutes, and its line is kept as the box's draft until it is done, as a message on its way is.

**5. A command the reader may not use isn't listed.** Written out in full it isn't sent either, as they meant a command: the box says that they can't use it here.

## Options considered

| Option | Why not |
|---|---|
| **Say that an unknown command is unknown** | A path or a slip would be refused, and the person would have to find a way around it. |
| **Send a command the reader may not use as a message** | Everyone in the chat would read it, and the agent would answer it. |
| **Run a command as soon as it is pressed** | On a phone nothing could then be added to it, and the note is what `/compact` has over the button. |
| **Load the list when a slash is typed** | It is small, and the first one would come late. What `/autocompact` does with its number is loaded when it is used. |
| **Turn automatic compaction on with `/autocompact 200k`** | It may have been turned off on purpose, for everyone. One command would change two settings. |

## Consequences

- A chat can be compacted with a note about what matters.
- `/context` doesn't break down what fills the chat, as Claude Code's does: the server's answer has only the total. To revisit when it says more.
- The kit's message box takes `commands`, so another page's box can have its own. One without them is as it was.
- A message that is only a command's name can't be sent as a message. A word before it is enough.
