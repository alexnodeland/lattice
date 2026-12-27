/**
 * The reader's messages on their way: shown in the thread as soon as they are sent, under an id
 * the app chooses, until the thread has them. One the server refused is taken away, and the
 * composer gives its words back. One whose answer never came, which the server may have, stays,
 * unsent, to be sent again under the same id, which the server takes once; and stays so if it is
 * refused then, as no composer has its words.
 */

import type { ArtifactrV1 } from "@portalr/client";
import type { Sent } from "@portalr/ui";
import { useSyncExternalStore } from "react";
import type { Refusal } from "./on-demand/full-chat";
import { usePostingStore } from "./workspace";

export type { Posting } from "./posting-store";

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
 * while `send` posts it under the id and the command's id it is given. They are kept by the
 * workspace (`PostingStore`), so a chat's page that is left and come back to draws them again.
 *
 * An entry is also where a message's command id is kept, while its outcome is unknown: the same
 * words sent again in the same chat, whether the first is on its way or its answer never came, are
 * the same message under the same command, which the server does once. Any answer lets the
 * command id go (the server remembers a result by it, so the same one would be answered the same
 * for ever); so does the message's being seen in the chat. `known` has the ids of messages learned
 * to be posted, which an alert that said we didn't know is tied to.
 */
export function usePosting(thread: string) {
  const store = usePostingStore();
  const { entries, known } = useSyncExternalStore(store.subscribe, store.snapshot);
  async function post(
    content: string,
    send: (messageId: ArtifactrV1.MessageId, commandId: string) => Sent,
    id?: ArtifactrV1.MessageId,
    here: () => boolean = () => true,
  ): Sent {
    const { entries: now } = store.snapshot();
    // One already on its way, or whose outcome is unknown: by its id where it has one, else the
    // same words in this chat.
    const found =
      id === undefined
        ? now.find((each) => each.thread === thread && !each.done && each.content === content)
        : now.find((each) => each.id === id);
    const message = found?.id ?? id ?? messageId();
    const command = found?.command ?? crypto.randomUUID();
    store.put({ id: message, thread, content, command, unsent: false, done: false });
    const sent = await send(message, command);
    const unsure = found?.unsent === true;
    const subject = { subject: message };
    if (alreadyPosted(sent, message) || sent.outcome === "done") {
      // Done, or an earlier try, from here or another tab, did it: it is on its way to the thread.
      store.change(message, { unsent: false, done: true });
      store.learn(message);
      return { outcome: "done", ...subject };
    }
    if (sent.outcome === "refused") {
      // An answer: its command id is no more use, as the server remembers its refusal. Where the
      // composer that sent it is gone, nothing gives the words back: the chat draws it as not
      // sent, to be sent again.
      store.change(
        message,
        unsure || !here() ? { unsent: true, command: crypto.randomUUID() } : null,
      );
    } else {
      store.change(message, { unsent: true });
    }
    return { ...sent, ...subject };
  }
  return {
    posting: entries.filter((each) => each.thread === thread),
    post,
    known,
  };
}
