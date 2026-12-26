/**
 * The ways a long chat is made shorter (artifactr ADR-0116), by the names people read wherever
 * one is chosen: in a chat's own limits, and in admin's settings.
 */

import type { components } from "./generated/artifactr.openapi";

/** How a chat is compacted, as the server names it. */
export type Way = components["schemas"]["StrategyInEffect"]["value"];

/** What each way is called: a few words, for a line; what it does is said beneath it. */
export const WAYS: Readonly<Record<Way, string>> = {
  newest: "Newest part whole",
  fade: "Fading with age",
  words: "Nothing summarized",
};
