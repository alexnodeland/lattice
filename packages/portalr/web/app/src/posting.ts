/**
 * The reader's messages on their way: shown in the thread as soon as they are sent, under an id
 * the app chooses, until the thread has them. One the server refused is taken away, and the
 * composer gives its words back. One whose answer never came, which the server may have, stays,
 * unsent, to be sent again under the same id, which the server takes once; and stays so if it is
 * refused then, as no composer has its words.
 */

import type { Artifactr, ArtifactrV1 } from "@portalr/client";
import type { Sent } from "@portalr/ui";
import { useState } from "react";
import type { Refusal } from "./on-demand/full-chat";

/** A message the reader sent, by the id it was sent with, as the thread will have it. */
export interface Posting {
  readonly id: string;
  readonly content: string;
  /** Whether its answer never came: it may have been posted, or not. */
  readonly unsent: boolean;
}

/** The fields of the server's refusal, or null where a command wasn't refused with any. */
function refusalOf(sent: Awaited<Sent>): Readonly<Record<string, unknown>> | null {
  const refused = sent.outcome === "refused" ? sent.result?.rejection : undefined;
  return typeof refused === "object" && refused !== null
    ? (refused as Readonly<Record<string, unknown>>)
    : null;
}

/** What a chat too full for a message says, loaded as the first is refused so (portalr ADR-0101). */
export const loadFull = () => import("./on-demand/full-chat");

/**
 * The refusal of a message as one the chat is too full for (artifactr ADR-0115), with the figures
 * it went by, or null for any other end.
 */
export function fullOf(sent: Awaited<Sent>): Refusal | null {
  const refused = refusalOf(sent);
  return refused?.reason === "thread_full" ? (refused as unknown as Refusal) : null;
}

/**
 * Whether a create was refused because an earlier try, from here or another tab, made `entity`
 * `id`: by the refusal's typed fields, its reason and what it names, not by its words.
 */
export function alreadyMade(
  sent: Awaited<Sent>,
  entity: "message" | "thread",
  id: string,
): boolean {
  const rejection = refusalOf(sent);
  return (
    rejection?.type === "invalid_state" &&
    rejection.reason === "already_exists" &&
    rejection.entity === entity &&
    rejection.id === id
  );
}

const alreadyPosted = (sent: Awaited<Sent>, id: string) => alreadyMade(sent, "message", id);

/** A new message's id, as artifactr's own are made. */
export const messageId = () => `msg_${crypto.randomUUID().replaceAll("-", "")}`;

/**
 * The messages being posted to a thread that it doesn't have yet, and `post`, which shows one
 * while `send` posts it under the id it is given.
 */
export function usePosting(messages: readonly Artifactr.Message[] | undefined) {
  const [posting, setPosting] = useState<readonly Posting[]>([]);
  const posted = new Set(messages?.map(({ id }) => id));
  const settle = (id: string, change: Partial<Posting> | null) =>
    setPosting((all) =>
      change === null
        ? all.filter((each) => each.id !== id)
        : all.map((each) => (each.id === id ? { ...each, ...change } : each)),
    );
  async function post(
    content: string,
    send: (messageId: ArtifactrV1.MessageId) => Sent,
    id: ArtifactrV1.MessageId = messageId(),
  ): Sent {
    const again = posting.some((each) => each.id === id);
    setPosting((all) => [...all.filter((each) => each.id !== id), { id, content, unsent: false }]);
    const sent = await send(id);
    if (alreadyPosted(sent, id)) {
      // An earlier try, from here or another tab, posted it: it is on its way to the thread.
      settle(id, { unsent: false });
      return { outcome: "done" };
    }
    if (sent.outcome === "refused") {
      settle(id, again ? { unsent: true } : null);
    } else if (sent.outcome === "closed") {
      settle(id, { unsent: true });
    }
    return sent;
  }
  return { posting: posting.filter(({ id }) => !posted.has(id)), post };
}
