# ADR-0105: The app's frame is a side panel, and a phone's places are along its foot

**Status:** Accepted, amended by [ADR-0108](0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md) (what floats at the top of a chat); [ADR-0112](0112-what-waits-in-the-inbox-is-answered-in-the-inbox.md) (Proposed) would amend it (what the Inbox lists), and so would [ADR-0113](0113-automations-say-what-they-are-for-and-a-page-that-cant-be-read-keeps-its-frame.md) (Proposed) (how Automations and Runs lead to each other, and what a failed page shows)
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0087](0087-a-command-first-layout-a-top-bar-a-palette-a-table-and-a-split-view.md) (the top bar, the areas' row, the phone's tab bar, the threads' table, and where a chat is started)

## Context

The app's frame was one bar along the top with five areas on it ([ADR-0087](0087-a-command-first-layout-a-top-bar-a-palette-a-table-and-a-split-view.md)), and a workspace opened on a table of its chats. The owner found the portal clunky and dated, and asked for better navigation, with more tucked away and a clearer hierarchy, on a desktop and on a phone. [ADR-0103](0103-the-portal-is-glass-over-a-coloured-light-with-round-shapes.md) changed the surfaces; this changes what they hold.

They were shown drawings, and on 2026-12-25 answered:

- **The look:** "Yes, build it".
- **The places:** four, Home, Inbox, Files and Automations, with projects and side chats in the side panel.
- **The names:** "Chats, Files, Automations" on screen ([ADR-0104](0104-on-screen-its-chats-files-and-automations-and-the-code-keeps-its-names.md)).
- **The home page:** "Chat, with feed beside it", and on a phone a switch between them at the top; the main chat is "Yours, one per workspace" (lattice RFC-0020).
- **The order:** the look now, then long chats, then Home, the feed and projects.

So the frame comes before the main chat, the feed and the projects it will hold, and says below what stands in for them until then.

## Decision

In the app. admin keeps its rail.

### A wide window has a panel

From 1024 pixels a panel of glass stands at the window's side (`SideShell`), from the top down:

- the switcher between workspaces and tenants, the search, and a button that folds the panel away;
- the places: **Home**, **Inbox**, **Files** and **Automations**, with how many things wait for the reader counted on Inbox;
- the **chats**, the 30 most recently active by name alone, with a new chat's button beside their heading and **All chats** after the last. One that waits for the reader or is working has the mark of that status at its end, said in its name too; one that has moved on since this browser read it is heavier, and says so;
- the account, at the foot.

**Folded, it stays folded**, in that browser (`portalr:side`). It leaves a pill in the corner with the way back, the search, a new chat, and what waits, counted, where anything does.

**Narrower, with a mouse, it is folded to begin with** and opens over the page as a dialog: it keeps Tab, and closes on Escape, on a press outside it, or as a place is chosen.

### A phone has its places along its foot

A phone is the kit's `phone` variant, as before. It has no panel:

- its places are tabs along the window's foot: Home, **Chats**, Inbox, Files and Automations, with the same count on Inbox;
- what floats at the top depends on the page. Home has the account, the switcher and the search. A chat has its way back (All chats), what waits, and the search. The other places start with their title and have nothing above it;
- a chat has no tabs: it is a task of its own, and its composer and what it asks hold the foot, as in ADR-0087.

The search still docks along the foot of a phone, on the keyboard. It opens from Home's and a chat's magnifier and from the field on Chats.

### The pages

| Address | Page |
|---|---|
| `/t/T/w/W` | **Home**: a chat started from what is written, and up to three ways to carry on (the last chat, what waits, a file) |
| `…/chats` | **Chats**: every chat as a row, with who spoke last, what they said and when; the filter (`show`), "Mark all as read", and a chat named before it is written in |
| `…/inbox` | **Inbox**: the chats whose agent asks something, each opening at its question, then the open proposals; those answered are folded beneath; and the way to the tenant's approvals |
| `…/proposals` | Goes to the Inbox |
| `…/artifacts`, `…/rules`, `…/runs` | Stay. The runs are reached from Automations, and that is the place marked there |

An address kept from when the chats were at the workspace's own (`?show=`) goes to Chats, its filter kept. Outside a workspace the same frame holds the tenant's two places, **Workspaces** and **Approvals**.

**Chats are rows at every width.** The table that ADR-0087 had from 1024 pixels, with its columns, its arrow keys and a "Mark as read" on each row, is gone: the panel does what it was for, and one shape is less to keep.

**A session replay** has an empty box where the panel's chats are, since they are names ([ADR-0077](0077-session-replay-its-own-yes-masked-in-the-browser-and-checked-at-the-relay.md)).

## What stands in until later

- **Home** is a place to start a chat until the main chat and the feed exist (RFC-0020). Projects then join the panel.
- **The switcher in the middle of a phone's Home bar** is where the switch between the chat and the feed will be.
- **The runs** are under Automations until the feed shows what ran.

## Consequences

- What a person returns to most, their chats, is in view on every page, and going between two of them is one press.
- What waits is counted on every page of a workspace, in one of three places: on Inbox, in the folded panel's pill, or on a phone's chat.
- The page loses the panel's width (15.5rem) unless it is folded.
- On a phone, Inbox, Files and Automations have no magnifier: the search is one tab away, on Home or on Chats.
- A tenant's page lists its workspaces by name alone: the links straight to each one's areas are gone, so another workspace's files are two presses away.
- A chat's name still can't be changed after it is made.
- `AppShell` and the rows' `Tracks` are gone from the kit, the threads' table from the app, and every screenshot of the app's frame moves.
