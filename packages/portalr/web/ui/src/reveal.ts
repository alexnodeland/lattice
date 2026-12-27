/**
 * The place in a chat that a search sent the reader to (portalr ADR-0120). What holds it opens: a
 * long message unfolds, a group of tool calls and the call in it unfurl. `seq` is the event's
 * place in the log, which a search names what it found by; `nonce` changes each time the reader
 * is sent, so being sent to the same place again opens it again.
 */

import { createContext, useContext } from "react";

export interface Sought {
  readonly seq: number;
  readonly nonce: number;
}

export const Revealing = createContext<Sought | null>(null);

/**
 * The `nonce` of the visit that is to open the part of the chat at one of `seqs`, or null where
 * none is: a part opens in an effect that depends on it.
 */
export function useRevealed(...seqs: readonly (number | undefined)[]): number | null {
  const sought = useContext(Revealing);
  return sought !== null && seqs.includes(sought.seq) ? sought.nonce : null;
}

/** The id of the part of a chat at `seq`, which the page scrolls to, and its screen reader's focus. */
export const saidAt = (seq: number) => `said-${seq}`;

/**
 * What the part a search took the reader to wears for a moment, where the page marks it (the
 * `data-found` attribute): the focus ring's own line and the wash, so it is marked by more than a
 * colour, and still after the colours go (forced colours draw the outline).
 */
export const FOUND =
  "data-found:bg-wash data-found:outline-(length:--focus-width) data-found:outline-focus data-found:rounded-(--radius-3) data-found:outline-offset-(--space-2) data-found:shadow-[0_0_0_var(--space-2)_var(--color-wash)]";
