# ADR-0113: Automations say what they are for, and a page that can't be read keeps its frame

**Status:** Accepted
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Amends:** [ADR-0105](0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md) (how Automations and Runs lead to each other, and what a failed page shows), [ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md) (what is folded on an automation's page), [ADR-0065](0065-empty-error-and-not-found-states.md) (where a workspace's page that failed is shown) and [ADR-0017](0017-the-artifacts-and-proposals-areas.md) (how a stage that an automation leaves out is drawn)

## Context

Automations listed each automation by its id, such as `oncall:triage`, with "in code", "Enabled" and "caught up" on every row. What an automation is for, which its author may have written, was on its own page only. So a list where all was well was as loud as one where something wasn't, and said least about what mattered.

Automations and Runs belong together, and each led to the other by a line of text at the title's end that looked like neither a place nor a button.

A person who may not see automations lost the whole app when they followed the link: the page that says so stood alone, without the panel, and its one way on was to start again.

The new look was drawn and approved without a drawing of these pages, so their shape is decided here.

## Decision

1. **One switch, Automations and Runs, at the top of both pages.** Its parts are links, with addresses of their own, and it looks as a filter of a list does. Automations stays the one place in the panel.
2. **An automation's row leads with what it is for,** in its author's words, then its id and where it is kept. Where its author gave no words, the id leads. reflexr's list gives the description.
3. **A row's end says only what is out of the ordinary:** that it is disabled, how many events it is behind, and how many it couldn't handle. An automation that is on and keeps up says nothing.
4. **Its own page says how many events it couldn't handle, and never why.** They failed as the automation weighed them, before any run, so Runs doesn't have them. Why may be a filter's own exception, which can quote what someone wrote, perhaps in a chat the reader may not see; so, as for a run ([ADR-0032](0032-runs-in-admin.md)), it stays in reflexr's own read. An automation's JSON is folded, to edit or to read, under what it does.
5. **Runs lists the automations' first,** then the agent's turns in chats, as this is Automations' page. On a phone, a run's thumbs are a menu in its top corner, in line from run to run, and what can be done to it has the line beneath.
6. **What an automation leaves out is one line,** after what it does: "No filter, dedupe or timeout". ADR-0017 gave each a row that said "none". That there is no filter still matters to whoever accepts an automation, so it is said and not dropped. Compared, a proposed edit still has every stage, so one that is added reads as one change.
7. **Schedules are listed only where there are any,** and their times are to the minute.
8. **A page that can't be read, or that the reader may not see, says so in its frame.** Its heading takes the focus. The panel and a phone's places stay. A page that failed offers "Try again", and one that isn't the reader's to see leads to the workspace's Home. Only where the frame itself can't be read does the message stand alone, as it did.

## Options considered

| Option | Why not |
|---|---|
| **Runs as a place of its own in the panel** | The owner settled on four places. Runs is where one looks after a doubt about an automation. |
| **Tabs with one address** | A link to the runs, and the browser's back button, would lose which was open. |
| **"Enabled" on every row, for certainty** | The same word on every row hides the one that differs. |
| **List the events it couldn't handle, each with why** | It was built, and taken out: the text can hold what a person or a model said. A number alone sends a person to whoever runs the application, who can read why. |
| **Hide Automations from whoever may not see it** | The panel would have to ask grantr on every page, and a link from someone else would still have to explain itself. |

## Consequences

- An automation without a description is no better off than before. The page can't write one, and the agent that drafts automations is the place to ask for them.
- The descriptions are the authors' words, as long as they made them; a row wraps and never cuts.
- Someone who looked for "Enabled" on a row finds it on the automation's own page.
- A page's failure no longer clears the frame, so a stream that failed with it keeps its own alert there, beside the page's.
- "Dead-lettered" stays the word for a run that failed every attempt: admin's Runs and reflexr's docs use it, and changing it is a change of all three.
