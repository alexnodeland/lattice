/**
 * The kit's icons: Phosphor's (https://phosphoricons.com, MIT: licenses/phosphor.txt, NOTICE),
 * regular weight, each a path on a 256-unit grid, filled in the text's colour by `Icon`. The kit
 * keeps its own names for them (`icons.json` says which Phosphor icon each is), so a call site
 * reads `glyphs.check`.
 *
 * Each is a module of its own in `glyphs/`, written by `moon run ui:icons`, and `glyphs` is their
 * namespace: a bundle holds the ones its code names, and a glyph only a route loaded on demand
 * uses goes in that route's chunk, not the first page's. Name a glyph as `glyphs.name`, never
 * look one up by a computed key, which would keep them all.
 */
export type { Glyph } from "./glyph";
export * as glyphs from "./glyphs/index";
