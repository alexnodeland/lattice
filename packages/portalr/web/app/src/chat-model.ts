/**
 * The model a chat's next message asks for (portalr ADR-0086): the one last chosen in the chat,
 * which this browser remembers, where the workspace still allows it, else the one it starts on.
 */

import { type Api, models, type OfferedModel } from "@portalr/client";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

/** The model a message that names none answers with. */
export const DEFAULT = "default";

/** Where this browser remembers a thread's model. */
const key = (thread: string) => `portalr:model:${thread}`;

/** The model last chosen in a thread here, or null; storage that can't be read has none. */
export function remembered(thread: string): string | null {
  try {
    return localStorage.getItem(key(thread));
  } catch {
    return null;
  }
}

/** Remember a thread's model here; the default, null, is remembered as nothing. */
function remember(thread: string, model: string | null): void {
  try {
    if (model === null) {
      localStorage.removeItem(key(thread));
    } else {
      localStorage.setItem(key(thread), model);
    }
  } catch {
    // Without storage the choice lasts as long as the page.
  }
}

/** No models: one list, so that what depends on the list doesn't change while it is read. */
const NONE: readonly OfferedModel[] = [];

/** What a chat's model is chosen among, and the one chosen. */
export interface ChatModel {
  /** The models the workspace allows, in its order; none before they are read, or if they can't be. */
  readonly offered: readonly OfferedModel[];
  /** The model the next message names, or null for the default. */
  readonly model: string | null;
  /** Choose one, by its id. */
  readonly choose: (model: string) => void;
}

/**
 * The chat's model, with the models read once `read` is set: never as the page loads. Until then
 * it is the one remembered. One no longer allowed is the default's, or the first there is where
 * the default isn't allowed either, so that what is shown as chosen is what is asked for.
 */
export function useChatModel(
  { api, tenant, workspace }: { api: Api; tenant: string; workspace: string },
  thread: string,
  read: boolean,
): ChatModel {
  const { data: offered = NONE, isPending } = useQuery({
    ...models(api, tenant, workspace),
    enabled: read,
  });
  const [chosen, setChosen] = useState<{ thread: string; model: string | null } | null>(null);
  const last = useMemo(() => remembered(thread), [thread]);
  const wanted = chosen?.thread === thread ? chosen.model : last;
  const allowed = (id: string | null) => offered.some((each) => each.id === (id ?? DEFAULT));
  const first = allowed(null) ? null : (offered[0]?.id ?? null);
  return {
    offered,
    model: isPending || allowed(wanted) ? wanted : first,
    choose: (id) => {
      const model = id === DEFAULT ? null : id;
      remember(thread, model);
      setChosen({ thread, model });
    },
  };
}
