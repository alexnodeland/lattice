# ADR-0099: Good is a blue and bad an orange, in the brand kit

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Amends:** the status colours of [ADR-0039](0039-elevation-status-colour-states-and-density.md), and the bar's colours in [ADR-0098](0098-a-chats-menu-says-how-full-the-chat-is-in-words-with-a-bar-for-a-picture.md)

## Context

The bar that shows how full a chat is has two states: room left, and nearly full. ADR-0098 drew them in the working colour and in the gold that a warning has, since the brand kit had nothing for good and bad, and left a blue and an orange for the owner to decide. The owner decided for them: good leans blue and bad leans orange, a pair that a reader who can't tell red from green can tell.

ADR-0039's colours don't say this. Its red is for what failed and its gold for a warning, and what succeeded has no colour at all.

## Decision

- **Two tokens in the kit's inventory:** `--good` (`#1264b0` light, `#5aa9f5` dark), where there is no need to act, and `--bad` (`#c45508`, `#f0903a`), where there is. They are marks and never text.
- **Their floors:** each is 3:1 or more on the paper and the surface, and the two are 20 or more apart, to CIEDE2000, to a reader who sees every colour and, simulated, to one with protanopia, deuteranopia or tritanopia. The validator holds every kit to both, and tests hold the default. The default's pair is more than 45 apart to each of these readers.
- **For what has only these two states.** The chat's bar is the first. The words and the mark at 80% stay, so the colour is still never the only cue.
- **A status keeps its red and its gold, with its shape and its word.** The orange can't be told from both: over a grid of oranges at 3:1 on the light paper, the best is 12.6 from the nearer of the two to some reader, and the one chosen is 3 from the gold. So the orange isn't a third status beside them.
- **A kit that names neither has the default's.** The bar no longer follows a kit's working colour.

## Options considered

| Option | For | Against |
|---|---|---|
| **A blue and an orange of their own (chosen, by the owner)** | The same two colours for good and bad wherever they come to be used | Two more tokens; the orange is close to the gold |
| The working colour and the gold, as ADR-0098 had them | No new token | The working colour is a kit's own, and says "act here" on a button |
| Change ADR-0039's red and gold to this pair | One set of colours | A failure and a warning would be one colour, and the danger colour follows the red |

## Consequences

- Easier: another two-state figure takes the pair and its tests with it.
- Harder: a kit's author has two more colours to set, or to leave as they are.
- To revisit: whether a budget's bar and a feedback chart's two halves should take the pair.
