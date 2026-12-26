# ADR-0114: An admin page opens on what it is about

**Status:** Accepted, amended by [ADR-0115](0115-a-setting-is-a-line-that-says-what-applies-and-opens-to-change-it.md) (Settings as it was)
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Amends:** [ADR-0021](0021-the-areas-on-the-frame-and-what-admin-needs.md) (no warning colour for a budget), [ADR-0024](0024-access-members-groups-and-keys.md) (Access's tabs), [ADR-0028](0028-usage-and-spend.md) (the donut of the workspaces' spend), [ADR-0036](0036-the-chart-theme-and-colour-blind-mode.md) (the tracker's marks), [ADR-0081](0081-plain-a-bright-page-one-colour-and-a-mark-for-what-waits.md) (the toolbar's row above a table) and [ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md) (what is on a page's title line, and Access's group of switch and toolbar)

## Context

Admin has the new look's light and glass, but its pages kept their old arrangement. Each opened on a row of its own for a button or a window, under the title and above what the page is about. Eleven areas stood in one list. Home's cards gave a figure and led nowhere. Access had underlined tabs, where the rest of the portal has a switch of pills. On a phone, a card's button had a line to itself.

The tracker, which shows each day's spend against its share of the budget, told its levels apart by three inks and a hatch. A day over its share was teal, the ink that says the least about being over. [ADR-0099](0099-good-is-a-blue-and-bad-an-orange-in-the-brand-kit.md) has since given the kit a blue for good and an orange for bad, and left open whether a budget's bar takes them.

The new look was drawn and approved without a drawing of admin, so its shape is decided here.

## Decision

1. **The rail has two groups under Home: Manage and Watch.** Manage is Access, Integrations and Settings. Watch is Runs, Feedback, Usage, Adoption, Traces, Logs and Audit. A group with nothing the reader may see isn't there.
2. **A card on Home opens the page that says more,** where grantr allows that page. The whole card is the link, and its title is the link's name. Failed turns opens Logs with Health over 24 hours. Workspaces opens nothing, as admin has no page of them. A card that couldn't be read offers "Try again" for that card alone.
3. **What acts on a page is at the end of its title's line, and what acts on a section at the end of the section's:** Invite and Add, Create, Find, Filter, and a page's window. A form still opens beneath, as a card, or as a sheet on a phone. What a closed filter is set to is said beside its button, cut short where there is no room. Below 640 pixels, a window of days goes under the title. A window has no written label or hint any more: its parts say "7 days", and the line under the title says that days are in UTC.
4. **Access's parts, and a file version's views, are the switch of pills that lists already have.** It keeps one line and scrolls to the part that is open. Under forced colours the open part has an outline, here and in every filter of this shape.
5. **A day's level in the tracker is a height:** a line for nothing, half, three quarters, and the whole of the row for over. Over is the kit's orange, and hatched in every mode. The other two are the first of a chart's inks.
6. **A tenant's budget has the badge that Home's has,** "Near budget" or "Over budget", in the list of tenants.
7. **A workspace's share of the spend is a bar in its row of the table,** with the percentage beside it, the largest first and "No workspace" last. The donut that said the same is gone from Usage.
8. **A card on a phone has its actions at the end of its heading's line,** or under it where they need the room. A value that says what it is, such as a person or a time, is shown without its label, which a screen reader still hears.
9. **A time in a table is to the minute,** with the second, and how long ago, on hover.

## Options considered

| Option | Why not |
|---|---|
| **Three or four groups in the rail** | Most would hold two areas, and a heading for two saves nobody a look. |
| **The second colour of the pair, blue, for a day under its share** | The violet is every chart's first ink, and the bars beneath it on the page are the same days. Only being over is news. |
| **Orange for near as well** | It is a warning, not a fault. The height and the name say it. |
| **The donut beside the table** | It repeats the table's figures, and its slices past the third are folded into "Other". |
| **A page's window in the frame, for all pages** | Traces and Logs are read in hours, and Usage and Feedback in days. |

## Consequences

- What a page is about starts 50 to 100 pixels higher on a wide window, so more of its first table or chart is seen without scrolling.
- The place at a title's end is made once, by the frame or a section, and filled from wherever the button is written. A title that isn't `Top` or `SectionTop` has no such place, so a toolbar under one would show no buttons. Each page's tests press theirs.
- The brand kit still names `--tabs-*`, though nothing draws them now: a kit that sets one would otherwise be refused.
- This answers ADR-0099's question for a budget: over takes the orange, and nothing takes the blue. The feedback chart's two halves are still to be decided.
- Settings keeps its arrangement for now. Each setting says its name three times and has a loud Save, which is a change of its own.
