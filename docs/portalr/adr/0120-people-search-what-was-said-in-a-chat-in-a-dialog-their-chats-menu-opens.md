# ADR-0120: People search what was said in a chat, in a dialog their chat's menu opens

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Implements:** "Search in this chat, over every message, summarized or not" of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#what-people-see) ([#1423](https://github.com/alexnodeland/lattice/issues/1423)), over artifactr's `search_thread` ([artifactr ADR-0121](../../artifactr/adr/0121-what-was-said-in-a-chat-is-kept-as-rows-searched-by-its-words-and-the-agent-looks-it-up-once-compacted.md))

## Context

After a compaction the agent can look up anything said in the chat; people could only scroll. The command is in the generated client, and the portal showed nothing of it.

## Decision

**1. Where it is.** "Search this chat" is the first entry of the menu a chat's title opens ([ADR-0108](0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md)), `/search words` in the message box ([ADR-0116](0116-the-message-box-runs-a-line-that-is-a-command.md)), and Ctrl+Shift+F outside any dialog or menu. Ctrl+F and ⌘F stay the browser's, and ⌘K, Ctrl+K and "/" stay the palette's. It is offered to whoever grantr allows `artifactr:read_history` on the chat, which the page now asks with its other checks. The palette doesn't offer it: it is the workspace's, and knows no chat; a second search button in the frame would be a second place to look.

**2. What it is.** A dialog, a sheet on a phone (the kit's), with one field and under it the results. The dialog's title names it, and the field has that name too, for a screen reader, without drawing it twice. Each result says who said it, when, and what it was if it isn't a message (a notice, an answer, or a result "Result · Read a file", by the tool's name in the portal's words), and an extract with the words found marked: bold, a wash and a line under them, so not by colour alone. Results are as the server gives them, best first, with "Show more" while there is a `next`. The time is as the chat gives times: the time alone for today, the date before that; the whole moment, with its weekday, is the title for a pointer and the words a screen reader reads. It searches as the person types, after 300 ms, and the read is keyed by the words, so an answer to older words is never shown for newer ones: while the words differ from those last searched, it says "Searching…".

**3. Not a pane.** The wide window already gives the beside-the-chat pane to a file ([ADR-0109](0109-a-file-is-read-in-a-pane-beside-its-chat-and-is-one-box-wherever-it-is.md)), and a non-modal pane would be a second one on a page whose column is already narrowed by the first. A dialog also leaves ⌘K working as the palette's own rule says, which gives up while a dialog is open. This is the owner's to change.

**4. Going there.** Choosing a result closes the dialog and takes the reader to where it was said: the page scrolls to it, a screen reader's focus moves to it, and it is marked for 2.5 seconds with the focus ring's own line and a wash, which have room around it, from the spacing tokens, so that neither touches the words or buttons in it. What holds it opens: a long message unfolds, a group of tool calls unfurls beneath (never into a sheet) and the call opens. The chat's page holds the whole log (the stream replays it), so nothing is loaded. A "Back to the search" button stays over the chat until it is used, and opens the dialog again with the words, the results the cache holds and the focus on the result last gone to. A result the chat doesn't draw, such as a call of a run the reader may not see, says so in its row and when chosen, and the dialog stays. A result whose words are past the part the chat keeps of it (the log keeps its start) opens, and its row says that what was found is past it. A result is found by the `seq` of the event that returned it, which the state now keeps (`returnedAt`; a question's answer keeps `seq`): the call's own `seq` is where it was called.

**5. Text from a chat is untrusted.** An extract is drawn as text: no Markdown, no HTML, no link. Of Markdown only three kinds of marks are left out, as marks and not words, without moving what is marked: `**…**` where it opens at a start or after a space or an opening bracket before a non-space and closes after a non-space before a space, punctuation or the end; paired code ticks, leaving what is inside them alone; and a heading's `#`s at the start of a line. A single `*`, underscores and everything else stay, so that code is as it was written (`f(**a, **b)`, `src/*.ts`, `__init__`). An extract is an isolate, so that an unclosed right-to-left mark can't reorder what follows it, and a word of any length breaks inside the dialog. The server's `matches` count code points, as Python does, and a string counts UTF-16 units: they are converted before the extract is cut, which a test proves with an emoji before the match, and so does the scenario against the real server, whose message begins with one.

**6. States.** Nothing typed says what is searched, in one line. Nothing found says so, and that every word has to be there. Loading is "Searching…", after one retry of a failed read, not three. A failed read says what the kit's sentence for it is, never the server's, and offers to try again; a failed "Show more" keeps every result shown, says "More couldn't be read." and offers to try again. Offline says so and goes on when the connection is back. A chat being compacted says that what was said can still be searched. The statuses are one region that stays and changes its words, so a screen reader hears each change.

*What was said since.* What a search found is old at once: it is read again each time the dialog opens or the words change (`staleTime` 0), and a "Nothing found" that is open looks again when the chat grows, without a keystroke. A list with results is never moved by what is said while it is read.

*A right withdrawn.* A 401 or 403 says "You can't read this chat any more, so it can't be searched." and asks grantr again what the reader may do. So does an answer of nothing, once for the words: a chat restricted while the dialog is open has nothing to find for them, and that isn't "nothing found". Where grantr says they may not, the dialog stays, says so, takes the field away and puts the focus on what it says; closing it gives the focus back to what had it, and the page offers no search after that. The way back to the search goes with it.

*Where the focus goes.* Closing the dialog gives the focus back to what had it when it opened: the message box, the menu's button for a choice made in the menu, and the message box when nothing had it. The way back to the search can be put away by its own button, and goes when the reader sends something or leaves the chat.

*Words.* `/search` and the field take at most 500 characters, as the server does; Ctrl+Shift+F is read by the key and, on a layout where that key types another letter, by the place of the F.

**7. It loads when it is opened.** The dialog's shell is in the chat's page; the field, the results and the extract's drawing are the `search-chat` part, with the kit's parts handed in. `size-budget.json` has an entry for it; the first page was meant to grow by nothing; it grew by about 480 bytes of the search's own code, and the bundler's split of shared chunks added more (see the amendment to ADR-0040). The page's `total` grows by the menu entry, the key, the shell and what opens a fold, and is raised by an amendment to [ADR-0040](0040-scenarios-against-a-generated-application-and-size-budgets.md).

## Options considered

| Option | Why not |
|---|---|
| A pane beside the chat on a wide window | The file's place already (decision 3); and a second pane would need the palette's keys to be told about it |
| ⌘F as the way in | It is the browser's find, which is right for what is on the page |
| An entry in the palette | The palette knows a workspace, not a chat |
| Matching a result by its tool's name and run | Ambiguous when a run calls a tool twice |

## Consequences

- A person finds a value only a cleared result had, and is taken to it.
- Opening a fold from outside is a context in the kit (`Revealing`), which a message and a call read.
- Whoever may not read the chat's history has no entry, and `/search` says so.
- The page asks grantr for one more action.
