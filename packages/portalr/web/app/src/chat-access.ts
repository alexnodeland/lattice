/**
 * Who has access to a chat, as far as grantr lets the reader ask (portalr ADR-0022): read ahead by
 * the page's loader, and read by the chat's title row. It imports nothing of the kit: the loader is
 * in the first page's bytes, and what it imports is with it.
 */

import { allowedIn, workspaceOf } from "@portalr/client";
import { useQuery } from "@tanstack/react-query";
import type { Context } from "./context";

/** Listing a workspace's grants, and its restrictions, is asked on the workspace. */
const LISTS = ["grantr:grant", "grantr:restrict"] as const;

/** Listing the tenant's members, to share with any of them, is asked on the tenant. */
const MEMBERS = ["grantr:add_member"] as const;

const TENANT = { kind: "tenant" } as const;

/**
 * What a person may do with a chat, asked of grantr on the chat itself: reading it, which a
 * restriction takes away while it's open, posting in it, and changing who sees it. The chat's page
 * asks them, and so do the menus of its rows, so that each reads the other's answer.
 */
export const CHAT_ACTIONS = [
  "artifactr:read_threads",
  "artifactr:read_history",
  "artifactr:post_message",
  "artifactr:stop_run",
  "artifactr:set_thread_mode",
  "artifactr:compact_thread",
  "artifactr:set_thread_setting",
  "grantr:grant",
  "grantr:revoke",
  "grantr:restrict",
] as const;

/** A chat, as grantr names a resource. */
export const threadOf = (workspace: string, thread: string) =>
  ({ kind: "thread", workspace, id: thread }) as const;

type Queries = Context["queries"];

/** What is asked of grantr before the lists are read: who may read them. */
const asksOf = (queries: Queries, tenant: string, workspace: string) => ({
  lists: allowedIn(queries, tenant, workspaceOf(workspace), LISTS),
  members: allowedIn(queries, tenant, TENANT, MEMBERS),
});

/** Whether a person may change who sees a chat, by what grantr allows them on it. */
export const manages = (allowed: ReadonlySet<string>) =>
  allowed.has("grantr:grant") || allowed.has("grantr:restrict");

/** What the chat's menu reads, read ahead, as far as grantr allows; it never throws. */
export async function prefetchAccess(
  { queries, queryClient }: Pick<Context, "queries" | "queryClient">,
  tenant: string,
  workspace: string,
  allowed: ReadonlySet<string>,
) {
  if (!manages(allowed)) {
    return;
  }
  const asks = asksOf(queries, tenant, workspace);
  const [lists, members] = await Promise.all([
    queryClient.ensureQueryData(asks.lists).then(asks.lists.select),
    queryClient.ensureQueryData(asks.members).then(asks.members.select),
  ]).catch(() => [new Set<string>(), new Set<string>()]);
  await Promise.all([
    lists.has("grantr:grant") &&
      queryClient.prefetchQuery(queries.grantr.grants(tenant, workspace)),
    lists.has("grantr:restrict") &&
      queryClient.prefetchQuery(queries.grantr.restrictions(tenant, workspace)),
    members.has("grantr:add_member") && queryClient.prefetchQuery(queries.grantr.members(tenant)),
  ]);
}

/**
 * The workspace's grants and restrictions and the tenant's members, each null where grantr doesn't
 * let the reader list it, and none of it asked for by someone who can't change who sees the chat.
 */
export function useAccess(queries: Queries, tenant: string, workspace: string, wanted: boolean) {
  const asks = asksOf(queries, tenant, workspace);
  const lists = useQuery({ ...asks.lists, enabled: wanted });
  const inTenant = useQuery({ ...asks.members, enabled: wanted });
  const may = {
    grants: lists.data?.has("grantr:grant") ?? false,
    restrictions: lists.data?.has("grantr:restrict") ?? false,
    members: inTenant.data?.has("grantr:add_member") ?? false,
  };
  const grants = useQuery({ ...queries.grantr.grants(tenant, workspace), enabled: may.grants });
  const restrictions = useQuery({
    ...queries.grantr.restrictions(tenant, workspace),
    enabled: may.restrictions,
  });
  const members = useQuery({ ...queries.grantr.members(tenant), enabled: may.members });
  const reads = [
    lists,
    inTenant,
    ...(may.grants ? [grants] : []),
    ...(may.restrictions ? [restrictions] : []),
    ...(may.members ? [members] : []),
  ];
  return {
    failed: wanted && reads.some((read) => read.isLoadingError),
    ready: wanted && reads.every((read) => read.data !== undefined),
    grants: (may.grants && grants.data) || null,
    restrictions: (may.restrictions && restrictions.data) || null,
    members: (may.members && members.data) || null,
  };
}
