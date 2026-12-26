/**
 * Artifacts' titles, from their data through their kind's renderer, for the places that name an
 * artifact: its id is a fallback, never the first choice (portalr ADR-0029).
 */

import { type Data, type Renderers, rendererFor } from "@portalr/ui";
import { RENDERERS } from "./renderers";

const isData = (value: unknown): value is Data =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** An artifact's title, or null where its data hold none. */
export const titleOf = (kind: string, data: unknown, renderers: Renderers = RENDERERS) =>
  isData(data) ? rendererFor(kind, renderers).title(data) : null;

/** An artifact as artifactr lists it: what a card or a name is drawn from. */
export interface Listed {
  readonly id: string;
  readonly kind: string;
  readonly version: number;
  readonly data: Data;
}

/**
 * The artifacts artifactr lists. What the list holds that isn't an artifact with an id, a kind and
 * data is skipped: it is read as a list, which it is trusted to be, not validated.
 */
export const listedOf = (listed: unknown): readonly Listed[] =>
  (Array.isArray(listed) ? (listed as unknown[]) : []).flatMap((each) =>
    isData(each) &&
    typeof each.id === "string" &&
    typeof each.kind === "string" &&
    isData(each.data)
      ? [{ id: each.id, kind: each.kind, version: Number(each.version), data: each.data }]
      : [],
  );

/** The titles of the artifacts artifactr lists, by id. */
export function titlesOf(listed: unknown, renderers: Renderers = RENDERERS): Map<string, string> {
  return new Map(
    listedOf(listed).flatMap(({ id, kind, data }): [string, string][] => {
      const title = titleOf(kind, data, renderers);
      return title === null ? [] : [[id, title]];
    }),
  );
}
