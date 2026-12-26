# ADR-0101: A full chat says so above the words it didn't take, with the ways out that work

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Implements:** the portal's part of [artifactr ADR-0115](../../artifactr/adr/0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md), for [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s [amendment](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts) ([#1423](https://github.com/alexnodeland/lattice/issues/1423))

## Context

artifactr refuses a message that a chat has no room for before it is posted. The refusal carries the figures it went by, and which ways out would work for the person who sent it: compacting, raising the chat's maximum, or turning on automatic compaction. The portal gave the words back to the box and said only "That wasn't done: the server refused it."

A turn that compacts the chat before it answers sends a frame that says so. The strip above the box said "Waiting on the model" all the same, and after 20 seconds how long nothing had come.

## Decision

**1. A card above the message box says why, and offers what works.** For example: "This chat is full: 122,000 of 128,000 tokens used with Fast, and your message and a reply take about 9,500 more. It wasn't sent."

- **The figures are the refusal's.** The context read may say less (ADR-0115, point 12), so nothing here reads it.
- **A button for each of the refusal's `ways`,** in its order, the first one filled: "Compact", "Raise the maximum to 200,000", "Turn on automatic compaction". The maximum goes as far as it may, or, where nothing says how far that is, as far as the message needs. None is offered that the server didn't name.
- **"New chat" is always there,** and takes the words along to the Threads page's own box, after any already written there.
- **What no button does is said in words:** that a shorter message would fit, that someone else may make room, or that another model may read more, where there is a choice of models.

**2. Nothing is sent again by itself.** Once room is made, the card says so and the focus goes back to the words. The person may have changed them, and compacting may take a minute. A message that is sent then has a new command id, since the old one's refusal is remembered.

**3. Each way out ends in its own words.** Automatic compaction makes room as the next message is answered, not when it is turned on. A chat that can't be compacted any further says that, and its other buttons stay.

**4. The card goes when it no longer holds:** a message is taken, another model is chosen, or another chat is shown. When the chat is compacted or its limits change, by someone else or in another tab, the card says that there may be room now. For that the client's store keeps the `seq` of a thread's last `thread_compacted` or `thread_setting_changed`, as `resized`. It is not activity: the list of threads doesn't move.

**5. One place says why.** A command's answer may say `said`: the page has told the reader itself. The composer then gives the words back and adds nothing. If the card can't be loaded, the composer says "That wasn't sent: this chat doesn't have room for it."

**6. A message sent again and refused stays where it is.** One whose answer never came stands in the thread with "Send again", and no box has its words. A refusal used to take it away, and the words with it.

**7. The strip says "Compacting the chat"** while a turn does, and doesn't count the seconds since the last output, since compacting has none.

The card is `app/src/on-demand/full-chat.tsx`, loaded as the first message is refused so. It has a budget line of its own, `full-chat`, and takes the kit's parts from the page: imported there, they would be a chunk that every page names ([ADR-0044](0044-highlighting-and-math-on-demand.md)).

## Options considered

| Option | Why not |
|---|---|
| **Compact, then send the message by itself** | One click fewer. But a summary takes up to a minute, in which the person may write on, and a summary may come to nothing. |
| **A dialog** | It can't be missed. But it covers the chat, which the person may need to read to decide, and the words. |
| **A line in the thread, as a failed turn has** | It would stay after there is room. The message isn't in the thread either. |
| **Read how full the chat is before sending** | It would warn first. But that figure isn't the refusal's, and every message would wait for a read. The notice before a compaction is a part of its own. |

## Consequences

- Easier: a full chat is dealt with where it is met, without knowing where its settings are.
- Harder: a new way out that the server names needs its button here. One this page doesn't know has none.
- To revisit: the settings themselves, the notice before a chat is compacted, and `/compact` with a note, which are the RFC's next parts.

## Action items

1. [x] The card, its ways out, and the words taken to a new chat
2. [x] The strip while a turn compacts the chat
3. [x] The notice from 10 points before a compaction, and the meter's mark where it starts ([ADR-0107](0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md))
4. [x] The chat's settings, in the box's options rather than its menu (ADR-0107)
5. [ ] The account's settings, and the sizes in the choice of model. The sizes: [#1833](https://github.com/alexnodeland/lattice/pull/1833)
