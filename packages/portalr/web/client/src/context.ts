/**
 * How full a thread is (artifactr ADR-0108): one read of the thread's context for the model that
 * will answer the next message. Apart from the queries every page holds, as `models.ts` is, so
 * that only the chat's menu, which draws it, carries it: the first page's bytes don't.
 */

import type { components as Artifactr } from "./generated/artifactr.openapi";
import type { Api } from "./rest";

/** How full a chat is of what its model can read, as the server measured and estimated it. */
export type ThreadContext = Artifactr["schemas"]["ThreadContext"];

/**
 * A thread's context for `model` (null for the agent's own), read fresh each time it is asked,
 * and dropped as soon as nothing shows it: a figure from before the last turn would be wrong, so
 * a reader that comes back asks again. It is not tried twice, and not on a window's focus.
 */
export const threadContext = (
  api: Api,
  tenant: string,
  workspace: string,
  thread: string,
  model: string | null,
) =>
  ({
    queryKey: ["portalr", tenant, "thread-context", workspace, thread, model] as const,
    queryFn: async (): Promise<ThreadContext> => {
      const { data } = await api.artifactr.GET(
        null,
        "/workspaces/{workspace_id}/threads/{thread_id}/context",
        {
          headers: { "X-Tenant": tenant },
          params: {
            path: { workspace_id: workspace, thread_id: thread },
            query: model === null ? {} : { model },
          },
        },
      );
      if (data === undefined) {
        throw new Error("how full the chat is couldn't be read");
      }
      return data;
    },
    staleTime: 0,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  }) as const;
