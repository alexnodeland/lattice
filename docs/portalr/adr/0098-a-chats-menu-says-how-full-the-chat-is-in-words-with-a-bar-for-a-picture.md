# ADR-0098: A chat's menu says how full the chat is, in words, with a bar for a picture

**Status:** Accepted, amended 2026-12-24 (see Amendment), and by [ADR-0099](0099-good-is-a-blue-and-bad-an-orange-in-the-brand-kit.md) (the bar's colours), [ADR-0107](0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md) (when it is read, by what maximum it is counted, and the bar's mark) and [ADR-0108](0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md) (in the message box's options, and no longer in the menu)
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Implements:** the portal's half of [artifactr ADR-0108](../../artifactr/adr/0108-what-a-model-holds-and-how-full-a-chat-is.md) and [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s first Tracking item, "how full the chat is, in the chat's menu"

## Context

artifactr answers `GET /v1/workspaces/{id}/threads/{thread}/context?model=` with how full a chat is for the model that will answer its next message: measured, not measured, or measured by another model, over a window that may be unknown. The portal draws it, and only draws it: nothing here measures.

Three limits shape the drawing. The first page's size is a ceiling the owner raises ([ADR-0040](0040-scenarios-against-a-generated-application-and-size-budgets.md)), so a figure that few people look at has to load when they look. A reader who is red-green colour-blind must not need the colour to tell room from nearly full. And a `menu`'s accessible tree owns its items and nothing else: axe's `aria-required-children` fails an open menu that holds a `meter`, or a live region, as soon as one is inside it, with or without a `group` around it (checked with axe-core 4.14).

## Decision

- **Where:** at the top of the chat's menu, above its actions and a separator. `Menu` takes a `note`, plain text that isn't an action and isn't arrowed to, and `describedBy`, the id of what in it describes the menu, so that opening the menu announces the sentence. A viewer with no action in the menu has no menu today (`ThreadMenu` is nothing without items), and that is left as it is: the figure is not a reason to open a menu with nothing to do in it.
- **When:** a read of the context as the menu opens, for the model the next message asks for, and again when a run ends while the menu is open. Never as the page loads or a message is posted. The query (`client/src/context.ts`) keeps nothing past what shows it (`gcTime: 0`) and isn't tried twice. The model is the picker's choice once the picker has loaded, else the one this browser remembers for the thread, which the picker will start on; `null` is the agent's own.
- **Loaded on demand:** the words, the bar and the read are `app/src/on-demand/chat-meter.tsx`, loaded the first time the menu opens, with a budget line of its own, `chat-meter`. It imports nothing of the kit, which would be a chunk every page names. The first load carries only the loader, the placeholder sentence and the props.
- **Words first.** Each state has its own sentence, a pure function of what the server said (`say`):
  - measured: "About 40% of what this model can read at once."; from 80% on, "Nearly full: about 92% of what this model can read at once."
  - rounding never overstates: under half a percent is "less than 1%", 99.5% to 100% is "more than 99%", "all" and "Full" are said only of exactly full, and "None" only of empty;
  - over: "Over what this model can read at once, at about 120% of it. The next message may fail." (or "just over 100%");
  - measured by another model: the same, with "Counted by deep, which counts differently.";
  - nothing sent yet: no percentage and no bar, with the window if it is known;
  - a window that isn't known: "This model's size isn't known. The chat used about 3,214 tokens.";
  - while it is read, and when it can't be: a sentence of their own.
- **The bar is a picture.** It is hidden from assistive technology, and the sentence is the whole of what is said. It is drawn for a figure above 0 only. The fill is the working colour, and the warning colour from 80%, with a mark at 80% cut through the fill, so that a bar past it reads as past it in any colour; under forced colours the fill is the system's highlight, or its text colour from 80%, and the track is drawn.
- **No `role="meter"`.** It is the role for such a figure, and in a menu it isn't valid. The figure is read as text, as the menu's description, and in browse mode as the text it is.

## Options considered

- **A `meter` in a group inside the menu.** The ARIA `meter` is the right role for the figure, and in a menu axe fails it. Rejected.
- **A native `<meter>` beside the bar, for assistive technology.** Fails the same way inside the menu; outside it, a modal menu makes the rest of the page inert while it is open.
- **A live region for the read's arrival.** Same failure inside the menu. The read is usually done before the menu's description is read; a screen reader that reads it sooner reads "Checking how full this chat is…". Not verified with a real screen reader.
- **Blue and orange.** The usual pair, since a red-green colour-blind reader tells them apart. The kit's tokens have a violet working colour and a gold warning colour, 20 or more apart to CIEDE2000 under protanopia, deuteranopia and tritanopia and 3:1 against the surface in both schemes, which a test holds; neither is red or green. A blue and an orange of the kit's own are a new pair of tokens in the brand kit, and the owner's to decide.

## Consequences

- Easier: compaction's notice and `/compact` can say the same sentence, from the same function.
- Harder: nothing in the first load grows by more than the loader; the bar's colours follow the brand kit's.
- To revisit: a real screen reader's reading of the menu; blue and orange tokens; the figure for the model the composer will choose, before the picker has loaded and when the remembered model is no longer offered.

## Amendment (2026-12-24)

The sentences gave a share of "what this model can read at once", and not how much that is. The owner found that opaque: the maximum differs from model to model, and the server says it exactly. So the sentence gives the tokens, the maximum and the model, and the share after them:

- measured: "51,200 of 128,000 tokens used (40%) with Fast."; from 80% on, "Nearly full: …"; at the maximum, "Full: …";
- "about" before the tokens where part of them is an estimate, of what was said since the last request, and only there;
- over: "Over the maximum: 12,000 of 10,000 tokens (120%) with Fast. The next message may fail.";
- nothing sent yet: "Nothing has been sent to a model yet. Fast can read up to 128,000 tokens.";
- a maximum that isn't known: "3,214 tokens used. The most Fast can read isn't known."

The model has the label its picker gives it, read as the menu opens unless the picker has already read it. It isn't named where only one model is offered, or where the models can't be read. How a share is rounded is unchanged.
