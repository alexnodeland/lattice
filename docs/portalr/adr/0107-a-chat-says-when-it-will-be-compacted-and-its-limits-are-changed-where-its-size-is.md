# ADR-0107: A chat says when it will be compacted, and its limits are changed where its size is

**Status:** Accepted, amended by [ADR-0108](0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md) (the size in the message box's options alone); amended 2026-12-26 (see Amendment)
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0098](0098-a-chats-menu-says-how-full-the-chat-is-in-words-with-a-bar-for-a-picture.md) (when the size is read, by what maximum it is counted, and the bar's mark) and [ADR-0106](0106-the-message-box-is-one-line-and-one-control-holds-what-a-message-is-sent-with.md) (the options' third part)
**Implements:** the portal's part of [artifactr ADR-0113](../../artifactr/adr/0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md) and [ADR-0114](../../artifactr/adr/0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md), for [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s [amendment](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts) ([#1423](https://github.com/alexnodeland/lattice/issues/1423))

## Context

A chat is compacted by itself from 80% of its maximum, and its maximum, that percentage, and whether it happens at all may be set for each chat. The portal showed none of it. Its bar was marked at 80% whatever the chat's own start was, its figures were of what the model can read rather than of the chat's own maximum, and a compaction came as a surprise, in the middle of a turn.

The owner asked for limits a person can set and for automatic compaction that can be turned off, and for all of it to work as Claude Code's does: a quiet line as a compaction comes near, a way to compact now, and settings a step away. They approved a drawing of the options' panel with the figure, the marked bar, "Compact now" and "Change limits".

## Decision

**1. The panel says when.** Under the bar: "Compacts by itself at 25,600, the mark." The mark is at the chat's own start, and there is none where the chat isn't compacted by itself. The figures are of the chat's own maximum, here and in the chat's menu.

**2. A quiet line over the box, from ten points before the start:** "About 2,300 tokens until this chat is compacted." Once it is due: "This chat is compacted before its next answer." With automatic compaction off there is nothing to wait for, so it says "This chat is 86% full." from where the start would be, with **Compact now** beside it. The box's options have a small ring then, with its words in the control's name.

**3. Orange means that little room is left and nothing makes any.** A chat past its start that is compacted by itself is blue: it is about to have room. Wherever something is orange, words beside it say "nearly full", "full" or "over the maximum"; one test holds the two together over every size and kind of limits.

**4. Compact now closes the panel, and the line says how it went.** A summary may take minutes, and what it was asked from may be gone by then, so the page holds how it stands. It stays said until the next message is sent.

**5. Change limits is a second step in the same panel,** with Back; Escape goes back before it closes. It has the most tokens with the model in use, whether the chat is compacted by itself, and at what percent, with the tokens that is.

- They are the chat's, for everyone in it, and the heading says so.
- Each says whose value it is: this chat's, its starter's settings, the workspace's, or the model's own size. One that is this chat's own has **Follow the settings**.
- Save sends only what was changed, one command for each. One that the server doesn't take says why under its own field, with the most it may be where that is why; the others are saved.
- On a phone the sheet's Done says Cancel there, since it saves nothing.

**6. The size is read once for all that shows it, by the page.** It is read as the box first has the focus, or as the options or the menu open: never as the page loads, and never as a message is sent. It is read again as a turn ends or stops to ask, and as the chat is compacted or its limits change, whoever did it. ADR-0098 read it only when the menu opened, and nothing could then be said beforehand.

**7. Who may do what is grantr's.** `artifactr:compact_thread` shows Compact now, and `artifactr:set_thread_setting` shows Change limits. Everyone who may write sees the size and the line.

The words, the bar, the line and the limits are `app/src/on-demand/chat-size.tsx`, which takes `chat-meter`'s place and is loaded when something shows one of them. What the page itself holds is `app/src/chat-standing.ts`: whether there is anything to say.

## Options considered

| Option | Why not |
|---|---|
| **A share of the maximum in the line,** as Claude Code has | The owner found a share alone opaque, and asked for tokens. Where nothing makes room the share is said, as how full the chat is. |
| **The line always there** | It would be one more thing over the box, of no use for most of a chat's life. |
| **A dialog for the limits** | It covers the chat for three fields, and is a second place for one subject. |
| **Save each limit as it is changed** | A maximum half typed would hold for everyone in the chat. |
| **A slider for the start** | It is easier to set roughly. But a number is what the panel then says, and it is quicker on a keyboard and for a screen reader. |
| **Read the size as the page loads** | Every page of a chat would ask for a figure that few look at. |

## Consequences

- The first time the box has the focus there is one more small read, and one as each turn ends.
- **Sizes:** the first page's bytes don't grow. The app's `total` came to about 515,700 bytes, over its ceiling of 515,000, and the ceiling is raised to 526,000, which leaves the 2% that [ADR-0040](0040-scenarios-against-a-generated-application-and-size-budgets.md) gives a ceiling near its size. The add-on `chat-size` has 4,300; `chat-meter`, which had 1,700, is gone.
- The least start, 20%, is written in the portal as it is in lattice-core: the server tells the most that a start may be, and not the least.
- To revisit: a person's own settings on their account page, the maximum beside each model's name, and `/compact`, `/context` and `/autocompact` in the box, which are the RFC's next parts.

## Amendment (2026-12-26): how the chat is compacted is chosen there too

A chat can be compacted in one of three ways ([artifactr ADR-0116](../../artifactr/adr/0116-a-chat-is-compacted-in-one-of-three-ways-and-peoples-own-words-stay-in-each.md)), and it may have a way of its own. Change limits has the choice, after the three limits, with the same rules: whose value it is, Follow the settings, one command, and a reason beneath it where it isn't taken.

- **Each way has a short name and a line that says what it does with what is older.** They are "Newest part whole", "Fading with age" and "Nothing summarized", in `@portalr/client`, so that every page that offers the choice calls it the same.
- **The line of "Nothing summarized" says that the chat can still fill up,** since a long chat of mostly talk does, and then takes no more messages.
- **It is one line until it is opened,** which says the way there is and what it does. The three with their lines are as tall as the rest of the form, and few chats need another way.
- **It changes nothing until the next compaction,** as the setting does.
- **The panel stays over the box as it grows.** Past the room there is it scrolls, where it used to move to the box's other side. That holds for every panel of the kit that opens from a button.

How much of the chat stays (`compact:keep`) isn't there yet.

## Amendment (2026-12-26): how much of the chat stays is there as well

The owner decided what `compact:keep` is a share of: the chat, not the maximum ([RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)). Change limits has it now, as "Newest part, in percent", from 10 to 60.

- **It is folded with the three ways,** beneath them. It says how much, where they say how, and fewer chats need it than need another way.
- **Folded, it is said only where it is the chat's own,** so that nobody has to open it to learn that this chat differs. The workspace's share is left unsaid there.
- **What is wrong in it opens the fold,** whether it was written wrong or the server didn't take it. A form that didn't save and showed no reason would be a dead end.
- **The least and the most are written in the portal,** as the least start is: the server tells neither.
- **Sizes:** the add-on `chat-size` comes to about 4,530 bytes, and its ceiling is raised from 4,300 to 4,650. The first page doesn't grow.
