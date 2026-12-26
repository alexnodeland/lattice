# ADR-0109: A file is read in a pane beside its chat, and is one box wherever it is

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0087](0087-a-command-first-layout-a-top-bar-a-palette-a-table-and-a-split-view.md) (a thread beside its artifact, and where an approval waits), [ADR-0052](0052-artifacts-inline-in-their-thread.md) and [ADR-0061](0061-icon-buttons-and-the-inline-artifacts-header.md) (what an inline file's card offers in a wide window), [ADR-0108](0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md) (the button for the latest file)

## Context

From 1100 pixels, [ADR-0087](0087-a-command-first-layout-a-top-bar-a-palette-a-table-and-a-split-view.md) split a chat's window in two halves: the chat, and its latest file with a line between them. Nobody could close the half, or put another file there. An approval that waited went to the file's half, away from the messages that led to it. The file was drawn a second time for that half and left out of the chat, so making the window wider or narrower started a running app again and emptied a form.

The owner approved a drawing on 2026-12-25 in which the file is a pane of glass at the window's end, with its own row of controls, that is opened and closed.

## Decision

**1. From 1100 pixels, one of a chat's files is in a pane of glass at the window's end,** as tall as the window, and scrolls by itself. The chat keeps to the room that is left. Narrower, and on a phone, there is no pane: a file is its card in the chat and its full view, as before.

**2. The pane is a place, not a second copy.** A file is one box, in the chat's list where it was made, and the box is drawn in one of three places: its card, the pane, or the whole window. Moving between them changes only where it is on the screen. An app goes on running, a form keeps what was written in it, and an editor keeps its file.

**3. The file in it is the chat's latest,** the last that was made here or an app that was updated since, and the next one when the agent makes it, until the person puts another there with **Show beside the chat** on that file's card. That choice lasts until they leave the chat, and so does writing in the file that is there: a newer one doesn't take its place then. While a file is in the pane, a small card holds its place in the chat and says so. Pressing it opens the full view, but for an app, whose full view is its own and is reached in the pane.

**4. The person closes the pane, and it stays closed** in that browser, in every chat, until it is opened again: from a file's card, or by the file's button at the end of the title's row, which was a link to the latest file. Closing it gives the focus to that button, since the file's card may be far up the chat. Opening it from a card takes the focus to the pane.

**5. The pane's own row floats at its top:** Close and Full view at the start, and at the end the version, which leads to all of them, a native file's Download, and Open its page.

**6. An approval waits in the chat,** at its foot, at every width. While one waits, the message box is under it in the flow, so that nothing covers Deny and Approve.

**7. The glass is on a plate behind the box.** A blur on the box itself would make it the frame of anything `fixed` inside it, and an app's own full view would fill the pane and not the window. While something in the pane fills the window, the pane is over the side panel and the title's row.

**8. An app that is updated keeps its place.** Its card moves down the chat to the call that updated it ([ADR-0055](0055-every-kind-inline-and-a-native-file-read-and-edited-in-its-thread.md)), and is the same card to React, so the pane, a full view and the focus stay. The app itself starts again. Its frame has a new window once its card has moved, so the host makes a new frame then, and a bridge that listens to it.

**9. A note's first heading isn't drawn where it repeats the note's name,** which its card and the pane already say. The name is a heading, so a screen reader still finds it as one. Its page did this already ([ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md)).

## Options considered

| Option | Why not |
|---|---|
| **The pane draws the file itself, and the chat leaves it out** (as before) | An app starts again, and a form loses its answers, each time the file is put there or the window crosses 1100 pixels. |
| **The file is drawn once and moved between two parents** | A frame that is taken out of the page and put back is loaded again. |
| **The pane open only when asked for** | What the agent just made is what the person is waiting to see. |
| **A width the person drags** | One more thing to set, for a width that suits most. It can be added without changing the rest. |
| **The approval in the pane's corner** (as before) | It covers the file, and is far from what it is about. It would also have nowhere to go once the pane can be closed. |

## Consequences

- The chat's column is narrower than half the window's width with the pane open, and as wide as any chat with it closed.
- A chat with several files shows each in its place, and one of them in the pane. Before, the latest wasn't in the chat at all.
- In a wide window, a file's card has one button for its place, **Show beside the chat**, and its full view is in the pane.
- What records a session leaves the pane out, as it does the chat: it is inside the same blocked part of the page.
- **Sizes:** the app's first page is about 150 bytes larger, at 207,800 of 212,000, and its total about 1,000, at 516,700 of 526,000.
- **What stands in until later:** the drawing's menu of versions is a link to the file's page, which lists them, and its pencil isn't drawn, since only a file's page can edit every kind. Both can be added to the pane's row.
