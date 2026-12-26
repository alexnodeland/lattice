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

/**
 * What people may add to a chat's summary (artifactr ADR-0117): how many lines in all, and how
 * many characters each. The server holds them to it, and a test holds these to the server.
 */
export const ADDED_LINES = { most: 20, longest: 400 } as const;

/** The bytes of text the server counts as a token where no model has counted them. */
const BYTES_PER_TOKEN = 3.6;

/**
 * The bytes sent around people's lines whenever there are any, which tell the agent whose they are
 * and what they do.
 */
const AROUND_LINES = 205;

/**
 * About how many tokens those lines take of each request, as the server estimates it: one a line,
 * after a dash, and what is sent around them.
 */
export const addedTokens = (texts: readonly string[]): number => {
  if (texts.length === 0) return 0;
  const bytes = texts.reduce(
    (sum, text) => sum + new TextEncoder().encode(`- ${text}\n`).length,
    AROUND_LINES,
  );
  return Math.ceil(bytes / BYTES_PER_TOKEN);
};
