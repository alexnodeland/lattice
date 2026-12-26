/**
 * The first pages of the files on a page of cards (portalr ADR-0110). Each is rendered by the
 * file's app when it is asked for, and artifactr renders a person at most so many a minute, 30
 * unless it is told otherwise, which the file they open next needs too. So only the files in
 * sight are asked for, two at a time and at most fifteen a minute, however far the page is
 * scrolled and however often it is come back to, and none for a minute once artifactr says to
 * wait. A page that didn't come is no error here: its card shows what it would without one.
 */

import { Refused } from "@portalr/client";
import { type QueryClient, useQueries } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { Context } from "./context";

/** How many are asked for at once. */
const AT_ONCE = 2;

/** How many are asked for in a minute: half of what artifactr renders in one. */
const A_MINUTE = 15;

const MINUTE = 60_000;

/** When each page of the last minute was asked for, the oldest first: kept past a visit. */
const TIMES = new WeakMap<QueryClient, readonly number[]>();

/**
 * Each near file's first page, by its id: its image, null while it is waited for, or nothing
 * where it won't come, or not within the minute.
 */
export function useFirstPages(
  { queries, queryClient }: Context,
  tenant: string,
  workspace: string,
  near: readonly { readonly id: string; readonly version: number }[],
): ReadonlyMap<string, string | null> {
  const [since] = useState(() => Date.now());
  // Each is asked for once a visit; one that failed on an earlier visit is asked for again.
  const [asked, setAsked] = useState<ReadonlySet<string>>(new Set());
  const [full, setFull] = useState(false);
  const read = useQueries({
    queries: near.map(({ id, version }) => ({
      ...queries.files.page(tenant, workspace, id, version, 1),
      enabled: asked.has(id),
      retry: false,
      refetchOnReconnect: false,
      refetchOnWindowFocus: false,
    })),
  });
  const cards = near.map(({ id }, at) => {
    const answer = read[at];
    const failed = answer?.isError === true && answer.errorUpdatedAt >= since;
    return {
      id,
      image: answer?.data,
      failed,
      // When artifactr said to wait, if it did.
      told:
        failed && answer.error instanceof Refused && answer.error.status === 429
          ? answer.errorUpdatedAt
          : 0,
    };
  });
  const waiting = cards.filter(({ id, image }) => image === undefined && !asked.has(id));
  const going = cards.filter(
    ({ id, image, failed }) => image === undefined && !failed && asked.has(id),
  );
  const told = Math.max(0, ...cards.map((card) => card.told));

  // After every render: what is in sight, what has come and the minute each make room for more.
  useEffect(() => {
    const now = Date.now();
    const times = [
      ...(TIMES.get(queryClient) ?? []),
      // Told to wait is a minute's worth, spent when it was said.
      ...(told > 0 ? Array.from({ length: A_MINUTE }, () => told) : []),
    ]
      .filter((time) => now - time < MINUTE)
      .slice(-A_MINUTE);
    const room = Math.min(AT_ONCE - going.length, A_MINUTE - times.length);
    const next = waiting.slice(0, Math.max(0, room)).map(({ id }) => id);
    TIMES.set(queryClient, [...times, ...next.map(() => now)]);
    if (next.length > 0) {
      setAsked((held) => new Set([...held, ...next]));
    }
    setFull(times.length >= A_MINUTE);
    const [oldest] = times;
    if (waiting.length === 0 || times.length < A_MINUTE || oldest === undefined) {
      return;
    }
    const timer = setTimeout(() => setFull(false), oldest + MINUTE - now);
    return () => clearTimeout(timer);
  });

  return new Map(
    cards.flatMap(({ id, image, failed }): [string, string | null][] =>
      image !== undefined ? [[id, image]] : failed || (full && !asked.has(id)) ? [] : [[id, null]],
    ),
  );
}
