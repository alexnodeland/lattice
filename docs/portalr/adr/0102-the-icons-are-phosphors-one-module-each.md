# ADR-0102: The icons are Phosphor's, one module each

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0080](0080-ink-on-paper-the-products-visual-language.md) (the icons)

## Context

[ADR-0080](0080-ink-on-paper-the-products-visual-language.md) drew the kit's icons itself: 54 glyphs, each one path stroked at 1.5 units on a 16-unit grid, shipped whole as one object. The owner has since asked for a new look for the portal, and for modern, smaller icons in it. A set drawn by hand grows by hand too: the look's screens need icons the kit doesn't have, and each would have to be drawn to match the rest.

## Decision

- **The icons are [Phosphor](https://phosphoricons.com)'s,** regular weight, MIT. The owner chose them, drawn into the new look's screens.
- **The kit keeps its own names.** `ui/icons.json` says which of Phosphor's icons each name is, so a call site still reads `glyphs.check`, and changing what stands for a run is one line there.
- **The paths are written, not imported.** `moon run ui:icons` reads them from `@phosphor-icons/core`, a development dependency at an exact version, and writes one module for each into `ui/src/glyphs/`. No bundle holds the package. A test fails when the modules drift from the package or from `icons.json`.
- **A page loads the icons it uses.** `glyphs` is the modules' namespace, so a bundle holds only the glyphs its code names, and one that only a route loaded on demand uses isn't in the first page. A glyph is therefore named as `glyphs.name`, never looked up by a computed key, which would keep them all.
- **`Icon` fills the path** on Phosphor's 256-unit grid, in the text's colour, with no stroke. It is still 16 pixels across, beside the word it stands for and hidden from assistive technology.
- **The licence travels with them:** `ui/licenses/phosphor.txt` and `ui/NOTICE`, which the wheel's check requires.

## Alternatives

| Option | For | Against |
|---|---|---|
| **Phosphor (chosen)** | About 1,500 icons in six weights that belong together, so a filled one can mark the current place; MIT | A pack other products use too |
| Lucide, which the UIs used before ADR-0080 | Known, ISC | One weight, and the look the owner asked to leave |
| Keep drawing the kit's own | Nobody else's | Every new icon is drawn by hand, and the set reads as uneven beside a professional one |
| `@phosphor-icons/react` | No generator | A component and six weights for each icon, where the kit needs one path |

## Consequences

- A line is about 1 pixel thick at 16 pixels, where the kit's own was 1.5: the icons are lighter on the page.
- The first pages grow by under 600 bytes compressed: the app from 208,522 to 209,090 and admin from 227,427 to 227,904, both within their ceilings. Icons that several routes share are small files of their own, about ten more in each UI.
- A new icon is a line in `icons.json` and a run of the generator. Renovate moves the package, and the drift test then asks for the modules to be written again.
- Another weight, such as a filled icon for the current place, needs a way for `icons.json` to name it. Nothing needs one yet.
