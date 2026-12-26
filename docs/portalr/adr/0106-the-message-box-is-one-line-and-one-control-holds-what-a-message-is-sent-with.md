# ADR-0106: The message box is one line, and one control holds what a message is sent with

**Status:** Accepted, amended by [ADR-0107](0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md) (the chat's size in the options)
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0080](0080-ink-on-paper-the-products-visual-language.md) (the composer's row, its Attach panel), [ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md) (the agent's mode), [ADR-0086](0086-the-composer-chooses-the-model-of-the-next-turn.md) (the picker) and [ADR-0087](0087-a-command-first-layout-a-top-bar-a-palette-a-table-and-a-split-view.md) (a phone's composer and its sheets)

## Context

A chat's message box had grown a row for each thing added to it. On a desktop: Attach with its words, a two-part switch for the agent's mode, a labelled select for the model, a hint and a wide Send, on a row of their own under two empty lines ([ADR-0080](0080-ink-on-paper-the-products-visual-language.md), [ADR-0085](0085-polish-one-shape-per-part-and-what-is-folded.md), [ADR-0086](0086-the-composer-chooses-the-model-of-the-next-turn.md)). On a phone: other controls for the same things, a "+" with a sheet of two steps, a pill for the model with a sheet of its own, and the mode's word between them ([ADR-0087](0087-a-command-first-layout-a-top-bar-a-palette-a-table-and-a-split-view.md)). Two sets of controls were two things to learn, to test and to keep the same, and most messages need none of them. The owner approved a drawing of one box for both, after the new look ([ADR-0103](0103-the-portal-is-glass-over-a-coloured-light-with-round-shapes.md)).

## Decision

1. **One line, the same at every width.** From its start: a "+", the words, one control for the chat's options, and a round Send with an arrow. Home's box is the same part with less in it.
2. **It grows with its words.** Words that need more than their line take the box's whole width, over the controls, and the box grows with them, to a height, then scrolls. It is one line again once the words are shorter than they were when it turned. That rule, rather than "when they would fit", is what keeps it from turning back and forth: the whole width is wider than the line, so words can fit the one and not the other.
3. **"+" opens the system's file chooser at once.** It takes what the workspace takes. The files going have a row in the box, over the words, with their progress, Stop, and what came of them. Where no app for files is on, "+" says so.
4. **One control for what a message is sent with.** It says the model, where there is a choice of one, and "Asks first" where the agent does, as that changes what comes of a message. On a phone the model's name is said to a screen reader and shown in the sheet, so the words have the room. It opens a panel over the box, or a sheet on a phone, with the **model**, **Before it changes something** (Ask me, or Go ahead), and the **chat's size**.
5. **The agent's mode is a question, not a name.** "Auto" and "Ask" become the two answers to "Before it changes something". The protocol keeps `edit` and `suggest`.
6. **The keyboard reaches the words first,** then "+", the options and Send, wherever they are drawn. When the words are on a row of their own that is the order on screen too.

## What stays

- **The models are read only once the box has the focus or its options open,** never as the page loads, and a chat starts on the model this browser remembers for it (ADR-0086). A message sent before the models are read now names the remembered model; it used to name none. If the workspace no longer allows it, the runner answers with the default and says so, as it does for any model.
- **A running turn keeps its model,** and the panel says so.
- **Who may post but not change the mode sees it, unchangeable.** Who may change it but not post has it where the box would be.
- **A phone's thumb bar** stands where Send would while nothing is written (ADR-0082, ADR-0087).
- **The chat's menu keeps the chat's size** ([ADR-0098](0098-a-chats-menu-says-how-full-the-chat-is-in-words-with-a-bar-for-a-picture.md)): who may not post has no box to read it in.

## Consequences

- The kit's `Composer` has two places, `attach` and `options`; `ChoiceList` is bare rows with a check at the end, in admin's settings too; `SegmentedFilter` can fill its width; and `Popover` can sit over something other than its button.
- The model's picker is no longer an add-on: what is left of it is small, and is part of the chat page's own chunk, which the first page does not load. `size-budget.json` loses the `model-picker` line, and the first page's bytes do not grow.
- What each kind of file may weigh is no longer listed before one is chosen. The chooser offers only the kinds taken, and a file that is too large is refused by name, with the most its kind may be.
- At 320 pixels, with a question's Answer in the row, the row's end goes under the words, which keep enough room to be read.
