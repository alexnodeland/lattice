/**
 * A command a part hands its caller, in flight: whether it is, how it ended, and why one wasn't
 * done, said where it was asked for. The chat's parts and a form's share it.
 */

import { useState } from "react";
import { Alert } from "./alert";
import { isObject } from "./json";

/**
 * How a command a part handed its caller ended, as `client`'s stream settles it: done, refused, or
 * not sent, and, where the server answered, its result, whose rejection says why it was refused.
 */
export type Sent = Promise<{
  readonly outcome: "done" | "refused" | "closed";
  /** The server's error that left a command unanswered: it may have been done. */
  readonly unsure?: string;
  readonly result?: { readonly rejection?: unknown };
  /** The caller says why it wasn't done, in a place of its own: the part says nothing more. */
  readonly said?: boolean;
  /** What the command was about, such as the message's id, which an alert is tied to. */
  readonly subject?: string;
}>;

const UNSENT = {
  refused: "That wasn't done: the server refused it.",
  closed: "That wasn't sent: the connection closed.",
  // The server sent an error that named no command: this one may or may not have been done.
  unsure:
    "We don't know whether that was sent: the server reported an error. If it was, it will show up here; a message sent again from the same draft is not posted twice.",
  // An integration it needs is off here: said of the workspace, never of the reader's grants.
  not_enabled: "Not available in this workspace.",
  // The application defines no such feedback: said of the workspace, with the type left out.
  no_feedback: "Thumbs aren't available in this workspace.",
  // Said here only where nothing better says it: the chat's page offers what makes room.
  thread_full: "That wasn't sent: this chat doesn't have room for it.",
  // Past what one message or one edit may be, which the client refuses before it is sent.
  too_large: "That wasn't sent: it's too long. Shorten it, then send it again.",
} as const;

/** Why a command wasn't done, in words, by how it ended and the server's rejection. */
const unsentSaid = (outcome: "refused" | "closed", rejection: unknown, unsure?: string) => {
  if (outcome === "closed" && unsure !== undefined) {
    return UNSENT.unsure;
  }
  if (outcome === "refused" && isObject(rejection)) {
    if (rejection.type === "not_enabled") {
      return UNSENT.not_enabled;
    }
    if (rejection.type === "not_found" && rejection.entity === "feedback type") {
      return UNSENT.no_feedback;
    }
    if (rejection.reason === "thread_full") {
      return UNSENT.thread_full;
    }
    if (rejection.type === "too_large") {
      return UNSENT.too_large;
    }
  }
  return UNSENT[outcome];
};

/** How a command ended, as a `Sent` settles. */
type Settled = Awaited<Sent>;

/**
 * A command in flight: whether it is, and why the last one wasn't done. `send` says whether it
 * was; a caller that says why itself, as a form puts a refusal under its fields, gives `told`,
 * which says so of each that wasn't, and is then the only one to say it.
 */
export function useSending() {
  const [pending, setPending] = useState(false);
  const [unsent, setUnsent] = useState<string | null>(null);
  const [subject, setSubject] = useState<string | undefined>(undefined);
  async function send(command: () => Sent, told?: (settled: Settled) => boolean): Promise<boolean> {
    setPending(true);
    setUnsent(null);
    setSubject(undefined);
    const settled = await command();
    setPending(false);
    if (settled.outcome === "done") {
      return true;
    }
    if (!told?.(settled) && !settled.said) {
      setUnsent(unsentSaid(settled.outcome, settled.result?.rejection, settled.unsure));
      setSubject(settled.subject);
    }
    return false;
  }
  /** Forget why the last one wasn't done, as a form does once it is changed and checked again. */
  const forget = () => {
    setUnsent(null);
    setSubject(undefined);
  };
  return { pending, unsent, subject, send, forget };
}

/** Why a command wasn't done, announced. */
export function Unsent({ reason }: { reason: string | null }) {
  return reason && <Alert tone="error">{reason}</Alert>;
}
