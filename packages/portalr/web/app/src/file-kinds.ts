/**
 * How the Files page sorts the kinds of file (portalr ADR-0110): each kind's group, for the
 * filter, and its icon. A kind that isn't here, such as an application's own, is in "Other", with
 * a plain file's icon.
 */

import { type Glyph, glyphs } from "@portalr/ui";

/** The groups, in the filter's order, by what the address calls each. */
export const GROUPS = {
  notes: "Notes",
  documents: "Documents",
  designs: "Design and media",
  apps: "Apps and forms",
  other: "Other",
} as const;

export type FileGroup = keyof typeof GROUPS;

const KINDS: ReadonlyMap<string, readonly [FileGroup, Glyph]> = new Map([
  ["note", ["notes", glyphs.fileText]],
  ["word_document", ["documents", glyphs.fileText]],
  ["pdf_document", ["documents", glyphs.fileText]],
  ["page_layout", ["documents", glyphs.fileText]],
  ["workbook", ["documents", glyphs.table]],
  ["presentation", ["documents", glyphs.slides]],
  ["excalidraw_diagram", ["designs", glyphs.shapes]],
  ["drawing", ["designs", glyphs.shapes]],
  ["vector_image", ["designs", glyphs.shapes]],
  ["design", ["designs", glyphs.shapes]],
  ["layered_image", ["designs", glyphs.image]],
  ["cad_model", ["designs", glyphs.cube]],
  ["scene", ["designs", glyphs.cube]],
  ["video_project", ["designs", glyphs.film]],
  ["motion_graphics", ["designs", glyphs.film]],
  ["audio_session", ["designs", glyphs.waveform]],
  ["app", ["apps", glyphs.appWindow]],
  ["form", ["apps", glyphs.listChecks]],
  ["submission", ["apps", glyphs.listChecks]],
  ["dashboard", ["apps", glyphs.chartBar]],
  ["rule", ["other", glyphs.zap]],
]);

/** The group a kind of file is in, for the filter. */
export const groupOf = (kind: string): FileGroup => KINDS.get(kind)?.[0] ?? "other";

/** A kind's icon. */
export const iconOf = (kind: string): Glyph => KINDS.get(kind)?.[1] ?? glyphs.fileText;
