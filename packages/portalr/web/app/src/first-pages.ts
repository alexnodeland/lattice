/**
 * The first pages of the files on a page of cards (portalr ADR-0110). Each is rendered by the
 * file's app when it is asked for, and artifactr renders a person at most so many a minute, which
 * the file they open next needs too: so only the files seen are asked for, two at a time, each
 * once, and none more once artifactr says to wait. A page that didn't come is no error here: its
 * card shows what it would without one.
 */

import { Refused } from "@portalr/client";
import { useQueries } from "@tanstack/react-query";
import type { Context } from "./context";

/** How many are asked for at once. */
const AT_ONCE = 2;

/**
 * Each wanted file's first page, by its id: its image, null while it is waited for, or nothing
 * where it won't come.
 */
export function useFirstPages(
  { queries, queryClient }: Context,
  tenant: string,
  workspace: string,
  wanted: readonly { readonly id: string; readonly version: number }[],
): ReadonlyMap<string, string | null> {
  const asked = wanted.map(({ id, version }) => {
    const page = queries.files.page(tenant, workspace, id, version, 1);
    return { page, state: queryClient.getQueryState(page.queryKey) };
  });
  const told = asked.some(
    ({ state }) => state?.error instanceof Refused && state.error.status === 429,
  );
  let room = told ? 0 : AT_ONCE;
  const read = useQueries({
    // One that is answered, either way, isn't asked for again: it is only read from the cache.
    queries: asked.map(({ page, state }) => ({
      ...page,
      retry: false,
      enabled: (state?.status ?? "pending") === "pending" && room-- > 0,
    })),
  });
  return new Map(
    wanted.flatMap(({ id }, at): [string, string | null][] => {
      const answer = read[at];
      return answer?.data !== undefined
        ? [[id, answer.data]]
        : answer?.isError || told
          ? []
          : [[id, null]];
    }),
  );
}
