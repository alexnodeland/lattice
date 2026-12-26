# ADR-0110: The Files page shows what each file holds

**Status:** Proposed
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0017](0017-the-artifacts-and-proposals-areas.md) (what a kind's renderer says) and [ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md) (the page's upload zone)

## Context

The Files page was a list of rows: a name, a kind, a version and an age. A person looking for "the quote for the kitchen" had to know its name, though they would know it at a glance. The largest thing on the page was a dashed box for uploads, which most visits don't need. And there was no way to see only the documents.

The new look ([ADR-0103](0103-the-portal-is-glass-over-a-coloured-light-with-round-shapes.md)) and the panel ([ADR-0105](0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md)) were drawn and approved without a drawing of this page, so its shape is decided here.

## Decision

1. **Each file is a card with a picture of what it holds**, then its name, its kind with an icon, and when it was made or changed. Two stand side by side on a phone, and more as the window is wider. The version leaves the list: it is on the file's page.
2. **A kind's renderer says what its picture is made of.** `Renderer.glance` gives data, not elements: a note's first lines, a form's questions, a dashboard's first figures, a diagram's outlines, a workbook's sheets. A kind without one shows its `about` line, such as what an app is for, or else its kind's icon. An application's own kinds get a picture the same way.
3. **A picture runs nothing.** Since a glance is data that the kit draws, a page of forty files starts no app, loads no add-on, and has no link or field inside a card. The picture is `inert` and is not said to a screen reader: the card's one link is named by the file's title, and described by its kind and age.
4. **A native file's picture is its first page,** as its app renders it. artifactr renders at most 30 pages a minute for one person, unless it is told otherwise, and the document they open next needs some of those. So a first page is asked for only while its card is in the window or about to be, two at a time, once a visit, and at most 15 in a minute, over every visit to the page. After artifactr says to wait, none is asked for in the next minute. A card shows an empty sheet while its page is on its way, and the file's outline where the page won't come or there is no more room in the minute.
5. **A filter by kind, in words:** Notes, Documents, Design and media, Apps and forms, Other. Only the groups that have a file are offered, with how many, and no filter is shown where there is one group. It is in the address, as Chats' is. On a phone it is one line that scrolls sideways.
6. **Uploading is a button beside the page's title,** and a file can be dropped anywhere on the page, which says so while one is dragged over it. The files that are taken, and how large, are folded at the page's foot under "Supported files". A chat's own zone and a check-in's stay as they are.

## Options considered

| Option | Why not |
|---|---|
| **Rows, with a small picture at the start** | The picture is too small to tell two documents apart. Rows suit what is told by its words, as chats and runs are. |
| **Draw each file with its renderer, made small** | A page would run every app, load the charts and the highlighter, and hold hundreds of links and fields that nobody should reach there. |
| **Keep pictures as images on the server** | No file would wait for its page. But every kind needs a renderer on the server, and something to store, to protect and to erase. It can come later for native files alone, behind the same card. |
| **One segment for each kind** | A workspace may hold more than twenty kinds, with several apps' files among them. |
| **Folders** | Files are grouped by project, with their chats ([RFC-0020](../../rfcs/0020-home-one-main-chat-a-feed-and-projects.md)). |

## Consequences

- The first visit to a page of native files renders up to a windowful of pages. artifactr gives a page it has kept without rendering it again, and the browser keeps each for a day, so later visits cost it little. They count toward the page's own 15 all the same, as the page can't tell which were rendered.
- Someone who scrolls quickly through many documents sees outlines for some of them, until the minute has passed.
- A glance is made from the list the page already reads, which carries each file's data. A workspace of very large notes makes that list heavy, as it did before; a glance reads only the first 4,000 characters of a text, and draws at most 200 of a diagram's elements, each line through at most 24 of its points.
- The kit gains `FileCards` and `FileCard`, `FileButton` (the chooser's button without its zone) and `DropAnywhere`; `SegmentedFilter` can keep to one `line`; and nine icons.
- The app's `total` grows from 515,673 to 521,816 gzipped bytes, under its ceiling of 526,000, and its `initial` from about 207,200 to 207,591, as every route is preloaded. No ceiling moves ([ADR-0040](0040-scenarios-against-a-generated-application-and-size-budgets.md)).
- To revisit: a file's own page, which still opens on its facts rather than its content.
