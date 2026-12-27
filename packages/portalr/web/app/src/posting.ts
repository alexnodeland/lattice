/**
 * The reader's messages on their way: shown in the thread as soon as they are sent, under an id
 * the app chooses, until the thread has them. One the server refused is taken away, and the
 * composer gives its words back. One whose answer never came, which the server may have, stays,
 * unsent, to be sent again under the same id, which the server takes once; and stays so if it is
 * refused then, as no composer has its words.
 */

import type { Artifactr, ArtifactrV1 } from "@portalr/client";
import type { Sent } from "@portalr/ui";
import { useEffect, useState } from "react";
import type { Refusal } from "./on-demand/full-chat";

/** A message the reader sent, by the id it was sent with, as the thread will have it. */
export interface Posting {
  readonly id: string;
  /** The chat it is for: a message that failed in one chat is not shown in another, or sent to it. */
  readonly thread: string;
  readonly content: string;
  /** The command it is posted by, the same until there is an answer. */
  readonly command: string;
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
 * while `send` posts it under the id and the command's id it is given.
 *
 * An entry is also where a message's command id is kept, while its outcome is unknown: the same
 * words sent again in the same chat (or its own button) are the same message under the same
 * command, which the server does once. Any answer lets the command id go (the server remembers a
 * refusal by it, so the same one would be refused for ever); so does the message's being known
 * posted, by any way it is learned, and `known` then rises, for the page to forget the alert that
 * said we didn't know.
 */
export function usePosting(messages: readonly Artifactr.Message[] | undefined, thread: string) {
  const [posting, setPosting] = useState<readonly Posting[]>([]);
  const [known, setKnown] = useState(0);
  const posted = new Set(messages?.map(({ id }) => id));
  const settle = (id: string, change: Partial<Posting> | null) =>
    setPosting((all) =>
      change === null
        ? all.filter((each) => each.id !== id)
        : all.map((each) => (each.id === id ? { ...each, ...change } : each)),
    );
  // A message whose answer never came, and which the thread then has: not unsure any more.
  useEffect(() => {
    const seen = new Set(messages?.map(({ id }) => id));
    if (posting.some((each) => each.unsent && seen.has(each.id))) {
      setPosting((all) =>
        all.map((each) => (each.unsent && seen.has(each.id) ? { ...each, unsent: false } : each)),
      );
      setKnown((n) => n + 1);
    }
  }, [messages, posting]);
  async function post(
    content: string,
    send: (messageId: ArtifactrV1.MessageId, commandId: string) => Sent,
    id?: ArtifactrV1.MessageId,
  ): Sent {
    // The one whose outcome is unknown: by its id where it has one, else the same words here.
    const found =
      id === undefined
        ? posting.find(
            (each) =>
              each.thread === thread &&
              each.unsent &&
              each.content === content &&
              !posted.has(each.id),
          )
        : posting.find((each) => each.id === id);
    const message = found?.id ?? id ?? messageId();
    const command = found?.command ?? crypto.randomUUID();
    setPosting((all) => [
      ...all.filter((each) => each.id !== message),
      { id: message, thread, content, command, unsent: false },
    ]);
    const sent = await send(message, command);
    const unsure = found?.unsent === true;
    if (alreadyPosted(sent, message)) {
      // An earlier try, from here or another tab, posted it: it is on its way to the thread.
      settle(message, { unsent: false });
      if (unsure) {
        setKnown((n) => n + 1);
      }
      return { outcome: "done" };
    }
    if (sent.outcome === "done" && unsure) {
      setKnown((n) => n + 1);
    }
    if (sent.outcome === "refused") {
      // An answer: its command id is no more use, as the server remembers its refusal.
      settle(message, found ? { unsent: true, command: crypto.randomUUID() } : null);
    } else if (sent.outcome === "closed") {
      settle(message, { unsent: true });
    }
    return sent;
  }
  return {
    posting: posting.filter((each) => each.thread === thread && !posted.has(each.id)),
    post,
    known,
  };
}
