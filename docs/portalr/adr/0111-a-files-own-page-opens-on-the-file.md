# ADR-0111: A file's own page opens on the file

**Status:** Proposed
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0048](0048-native-files-in-the-app.md) (the native file's section on its page), [ADR-0049](0049-checking-a-native-file-out-and-in.md) and [ADR-0055](0055-every-kind-inline-and-a-native-file-read-and-edited-in-its-thread.md) (where a check-out starts, and where the editor is on this page), [ADR-0054](0054-readable-revisions.md) (how many revisions are listed, and their name), [ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md) (the page's header and its overflow) and [ADR-0040](0040-scenarios-against-a-generated-application-and-size-budgets.md) (the app's total ceiling)

## Context

A person who opened a Word document from the Files page saw facts about it first: a card with its name, type, size and outline. Its pages were further down, four at a time, each about as wide as a thumb. In a chat the same document opened as pages to read, with its outline and its text a press away ([ADR-0055](0055-every-kind-inline-and-a-native-file-read-and-edited-in-its-thread.md), [ADR-0109](0109-a-file-is-read-in-a-pane-beside-its-chat-and-is-one-box-wherever-it-is.md)). So a file was easier to read anywhere but on its own page.

The page also said several things twice, such as the name and the version, and its header scrolled away. The new look was drawn and approved without a drawing of this page, so its shape is decided here, from what was approved for a chat.

## Decision

1. **The page starts with a chat's row:** the title in a pill of glass that stays at the top ([ADR-0108](0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md)). The title opens the menu: **Copy id**, and **Helpful** and **Not helpful**, checked as they were given. At the row's end are the version, which leads to the versions below, and a native file's download.
2. **One quiet line says what it is:** its kind in words, a native file's size and pages, when it was last changed and by whom, and that it is archived. Each is said once.
3. **What waits for an answer comes before the file.** Open proposals are above it, since they are about to change what is read below.
4. **Then the file.** A native file is drawn by the view its chat draws (`NativeInline`): its pages one at a time, a workbook's cells, its outline or its text. Its editor takes the same box, and "Back to preview" gives it back. The card of facts is shown only where native files' routes aren't served, and the strip of small pages is gone.
5. **A check-out starts above the file, at the end of the row of views, wherever the file is shown.** What it does is said below the file, with who has it. The editor no longer opens under the controls on this page, so there is one way to edit a file here and in a chat.
6. **"Versions", not "Revisions":** the page called one thing by both names. The latest three are listed, and "Show all 12 versions" lists the rest and moves the focus on to the first of them.
7. **On a phone** the row is **All files**, the title in the middle and the download. The version leaves the row, as the versions are under the file. The places stay along the foot, as this is a page of Files and has no message box to give the room to.

## Options considered

| Option | Why not |
|---|---|
| **Keep the facts first, and make the pages larger** | What a person came for would still be a scroll away, and the name and type would be said twice. |
| **Two columns: the file, and its versions beside it** | The file would be narrower for the sake of what is seldom read. On a phone it is one column anyway. |
| **The versions behind a button in the row** | A diff needs width and room to be read. A list under the file has both, and can be linked to. |
| **All of a document's pages, one under another** | Each page is a render on the server, and artifactr allows a person 30 in a minute. |

## Consequences

- A document can be read as soon as its page opens. Its first page is often in the browser already, from its card on the Files page.
- A long document's pages can no longer be seen side by side. A proposal still shows them so, beside the version it would change.
- The page and the chat share one view, so a change to one is a change to both. `NativeFile`'s own section, `PageStrip` and the editor's second shape are removed.
- A step or a test that looked for "File actions" or "Revisions" on this page looks for the title's button and "Versions".
- **Sizes:** the native files' add-on falls from 14,821 to 14,275 gzipped bytes. The app's `total` is 525,021 with this and what it stands on, 0.2% under its ceiling of 526,000, so the ceiling moves to 537,000, for 2.3%. The first page's `initial` stays at about 208,270 of 212,000.
- To revisit: a file's history as a line through time, once people have files with many versions.
