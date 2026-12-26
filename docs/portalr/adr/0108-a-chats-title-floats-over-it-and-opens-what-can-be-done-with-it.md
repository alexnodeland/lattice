# ADR-0108: A chat's title floats over it and opens what can be done with it

**Status:** Accepted, amended by [ADR-0109](0109-a-file-is-read-in-a-pane-beside-its-chat-and-is-one-box-wherever-it-is.md) (the button for the latest file) and on 2026-12-26 (see its two Amendments)
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0040](0040-scenarios-against-a-generated-application-and-size-budgets.md) (the native files' add-on's ceiling), [ADR-0105](0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md) (what floats at the top of a phone's chat), [ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md) (a chat's page header and its overflow), [ADR-0098](0098-a-chats-menu-says-how-full-the-chat-is-in-words-with-a-bar-for-a-picture.md) and [ADR-0107](0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md) (the chat's size leaves its menu), [ADR-0022](0022-restricting-and-sharing-a-thread.md) (where sharing is reached)

## Context

A chat's page started with a header: the title in the largest type, a line that said whether it is restricted, and a menu of three dots. It scrolled away with the first messages, so in a long chat nothing on the page said which chat it was, and its menu was a long way up. On a phone the header came under a bar with three more controls in it.

The owner asked for more tucked away and a clearer hierarchy ([ADR-0105](0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md)), and on 2026-12-25 approved a drawing in which the title is a pill of glass that stays at the top, with the chat passing under it.

## Decision

**1. A chat has no header. Its title floats at the top,** in the row where the folded panel's pill is, and stays there as the chat scrolls. It is the page's one heading, in the size of a control. A title that is too long is cut at its end: a screen reader hears it whole, and a pointer that rests on it sees it.

**2. The title opens the menu:** **Share…** and **Restrict**, or **Lift restriction**, each where grantr allows it. The button's name is the title and nothing more. Someone who may do neither has the title alone, not a button that opens nothing.

**3. A restricted chat has a lock before its title,** which a screen reader hears as "Restricted to the people it's shared with". It is outside the heading, so the chat's name stays its name.

**4. At the row's end are what is used most:** **Share**, and the chat's **latest file** where that isn't beside the chat already. A phone has Share in the menu alone.

**5. On a phone the row is the way back, the title in the middle, and the file.** The way back is **All chats**, with a count of what waits elsewhere. The search and Inbox's own button leave the row: both are one press away, behind the way back.

**6. What passes under the row, or out under the message box, goes out of focus** (`as-scroll-edge`, `as-scroll-foot`): more so towards the window's edge, so that the last sharp line is one that can still be read whole.

**7. The chat's size is in the message box's options and no longer in this menu.** ADR-0107 put the size there with its limits and Compact now, and a second place said the same with nothing to do about it. The kit's `Menu` loses the note and the description that only the size used.

**8. The page draws the row, and the frame lends it its part.** `PageBar` is the first thing in the page. While it is shown, `SideShell` draws no row of its own and hands it what stands at the start, the folded panel's pill or a phone's way back. A chat that is still being read, or that failed, has no `PageBar`, and so has the frame's row.

**9. What can't be read doesn't take the chat away.** Where who has access to it can't be read, the title is there without its menu, and a line under the row says so. A refused restriction is said in the same place, until another chat is opened.

## Options considered

| Option | Why not |
|---|---|
| **The page sends its title up into the frame's row,** through a portal | The heading would be outside `<main>`, where the focus goes after a page change, and outside the part of the page that a session replay leaves empty, so a chat's name would be recorded. A chat still loading would have an empty pill. |
| **A header that shrinks as the chat scrolls** | Two shapes of one thing, and the page moves under the reader's finger as it changes. |
| **The three dots beside the title** | One more control in the row, for the menu of what the title names. |
| **Everything in the menu, and nothing at the row's end** | The latest file is what a person returns to a chat for most, and would be two presses away. |
| **The size kept in the menu as well** | It is read each time the menu opens, and says what the options say. |

## Consequences

- A chat says which it is wherever the reader has scrolled, and the first message starts higher.
- Going from a chat to the search or to Inbox is two presses on a phone, and was one.
- Someone who may read a chat and not write in it sees no size: they have no message box. ADR-0107 already meant it for those who may write.
- With the panel folded, its pill is in `<main>` on a chat, so "Skip to content" stops before its buttons and not after them. The heading, which screen readers go to by a key, is right after.
- With text at twice its size in a narrow window the row wraps, rather than be wider than the page.
- **Sizes:** the app's total stays where it was, at about 515,700 bytes, and its first page is about 500 bytes larger, at 207,700 of 212,000. What the page's loader reads ahead is in a module of its own, `chat-access.ts`, which imports nothing of the kit: with it beside the row, the row and its dialog were in the first page's bytes, 73,000 more. The native files' add-on goes from 15,000 to 16,600, for about 16,200: a part of TanStack Query that the old header shared with it is now its alone.
- To revisit: **Rename** joins the menu once a chat can be renamed ([#1763](https://github.com/alexnodeland/lattice/issues/1763)). The latest file's button becomes the switch for the file's own pane beside the chat. Files, Automations and Inbox keep their headers for now.

## Amendment (2026-12-26): Rename joins the menu

As foreseen above, a chat can be renamed ([artifactr ADR-0118](../../artifactr/adr/0118-a-chat-is-renamed-by-whoever-may-write-in-it-and-its-log-keeps-the-name-it-had.md), [#1763](https://github.com/alexnodeland/lattice/issues/1763)).

- **Rename… is the menu's first item, for whoever may write in the chat.** So the title of a chat a person may write in is always a button now, also where they may neither share nor restrict it. Someone who may only read it still has the title alone.
- **It opens a small dialog** with the name in a field, selected, and Cancel and Save side by side. Its form is loaded the first time it is opened. The kit's `Dialog` takes an `action` for this: the button that does what the dialog is for, in the row of the one that closes it.
- **The name changes once the log says so,** not as Save is pressed, so everyone who has the chat open sees the same name at the same time.
- **The rows of the panel and of All chats have no menu,** so a chat is renamed from its own page. A menu on a row comes with projects ([RFC-0020](../../rfcs/0020-home-one-main-chat-a-feed-and-projects.md)), which need one to say which project a chat is in.

## Amendment (2026-12-26): Rename from the lists ([#1763](https://github.com/alexnodeland/lattice/issues/1763))

The last bullet of the amendment above is replaced: a row has a menu now, because renaming from the list is what people reach for, and the menu is the place RFC-0020's projects will add their items to.

- **Each chat's row, in the panel and on the Chats page, has a "…" button** named for its chat ("Options for Kitchen plan"; "Untitled" where it has no name), whose menu holds **Rename…** and, later, more. It opens the dialog that the title's menu opens, whose field is empty for a chat with no name. The new name shows once the log says so, in every open list, as it does from the chat's page.
- **With a mouse the button shows as the row is hovered or something in it holds the focus, and while its menu is open; with a finger it is always there.** It takes its room at all times, so no name moves as it shows: the panel's names stop short of it, and on the Chats page it stands in the chevron's place (the row's `corner`). It is outside the row's link, which still covers the row: the keyboard reaches the link, then the button, and the focus returns to the button when the dialog closes. The kit has it as `RowMenu`, and `SideItem` takes a `menu` as `Row` takes a `corner`.
- **grantr is asked as the menu opens, not as the list is drawn,** about that chat alone and with the actions the chat's page asks (`CHAT_ACTIONS`), so a chat that has been open already has its answer, and one opened after it reads the same cache. Until it answers, the menu says "Checking…" and cannot be chosen from. For someone who may not post in the chat the menu closes and the row has no button from then on; where grantr can't be reached it says so, and the button stays for a second try. Every row has a button until it is known that it would offer nothing: a reader who may only read a chat sees the button once, on a chat they haven't opened.
- **One dialog serves a list,** opened by whichever row's menu was used, so a list of hundreds has one dialog and not hundreds.
- **Sizes:** the app's first page grows by about 300 bytes, from 209,877 to 210,174 of 212,000; its total, from 534,752 to 536,226 of 537,000.
