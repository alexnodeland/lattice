/**
 * What a chat too full for a message says, above the box that has the words back (portalr
 * ADR-0101, artifactr ADR-0115): the figures the server refused it by, and a button for each way
 * out that it says would work for this person. Loaded as the first message is refused so. It
 * imports nothing of the kit, whose parts the page hands it: they would be a chunk every page
 * names.
 */

import { type Api, models } from "@portalr/client";
import type { Alert, Button, Sent } from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { DEFAULT } from "../model-memory";

/** What a person may do in a full chat that makes room, as the server names them. */
export type Way = "compact" | "raise_maximum" | "turn_on_automatic";

/** Why the server refused a message with `reason: thread_full`: the figures it went by. */
export interface Refusal {
  /** The model that would have answered, or null where the server doesn't know it. */
  readonly model: string | null;
  readonly used_tokens: number;
  readonly message_tokens: number;
  readonly reply_tokens: number;
  readonly maximum_tokens: number;
  /** The least maximum that would hold the message. */
  readonly needed_tokens: number;
  /** The most the chat's maximum may be set to, or null where nothing says. */
  readonly ceiling_tokens: number | null;
  /** Whether compacting could make it fit, whoever may ask for it. */
  readonly compacting: boolean;
  /** What would make it fit, of what this person may do. */
  readonly ways: readonly Way[];
}

/** A command that makes room, as the stream sends it. */
export type MakesRoom =
  | { readonly type: "compact_thread" }
  | {
      readonly type: "set_thread_setting";
      readonly key: "context-max";
      readonly model: string | null;
      readonly value: number;
    }
  | { readonly type: "set_thread_setting"; readonly key: "compact:auto"; readonly value: true };

const count = (tokens: number) => tokens.toLocaleString("en");

/** What the maximum would be raised to: as far as it may be, or, where nothing says, as needed. */
const raised = (refusal: Refusal) => refusal.ceiling_tokens ?? refusal.needed_tokens;

/** Why the message wasn't sent, in words; `name` is its model's, where there is a choice of them. */
export function why(refusal: Refusal, name?: string): string {
  const { used_tokens: used, maximum_tokens: maximum } = refusal;
  const figure = `${count(used)} of ${count(maximum)} tokens used${name ? ` with ${name}` : ""}`;
  const rest = count(refusal.message_tokens + refusal.reply_tokens);
  return shorterFits(refusal)
    ? `This chat doesn't have room for your message: ${figure}, and it and a reply take about ${rest} more. It wasn't sent.`
    : `This chat is full: ${figure}, and your message and a reply take about ${rest} more. It wasn't sent.`;
}

/** Whether a message as long as a reply would fit: then it is this one that is too long. */
const shorterFits = ({ used_tokens: used, reply_tokens: reply, maximum_tokens: most }: Refusal) =>
  used + 2 * reply < most;

/** What else would help, in words: what no button here does. */
export function advice(refusal: Refusal, choice: boolean): string {
  const { ways, compacting, ceiling_tokens: ceiling, needed_tokens: needed } = refusal;
  return [
    shorterFits(refusal) && "A shorter message would fit.",
    // Something would make room, and nothing this person may do does.
    ways.length === 0 &&
      (compacting || ceiling === null || ceiling >= needed) &&
      "Someone who may change this chat can make room in it.",
    choice && "Another model may read more.",
  ]
    .filter(Boolean)
    .join(" ");
}

/** What each way is called, and what it says once it is done. */
const label = (way: Way, refusal: Refusal) =>
  ({
    compact: "Compact",
    raise_maximum: `Raise the maximum to ${count(raised(refusal))}`,
    turn_on_automatic: "Turn on automatic compaction",
  })[way];

const DONE: Record<Way | "other", string> = {
  compact: "The chat was compacted. Send your message again.",
  raise_maximum: "The maximum was raised. Send your message again.",
  turn_on_automatic:
    "Automatic compaction is on for this chat. Send your message again: room is made before it is answered.",
  // Someone else's, or another tab's: it may have made room, or not.
  other: "This chat has changed since, and may have room now. Send your message again.",
};

const command = (way: Way, refusal: Refusal): MakesRoom => {
  switch (way) {
    case "compact":
      return { type: "compact_thread" };
    case "raise_maximum":
      return {
        type: "set_thread_setting",
        key: "context-max",
        model: refusal.model,
        value: raised(refusal),
      };
    case "turn_on_automatic":
      return { type: "set_thread_setting", key: "compact:auto", value: true };
    default:
      return way satisfies never;
  }
};

/** Why a way out wasn't taken, by how its command ended. */
function undone(way: Way, { outcome, result }: Awaited<Sent>): string {
  if (outcome === "closed") {
    return "That wasn't done: the connection closed.";
  }
  const { type } = (result?.rejection ?? {}) as { readonly type?: unknown };
  return way === "compact" && type === "invalid_state"
    ? "This chat couldn't be compacted any further just now."
    : "That wasn't done: the server refused it.";
}

/**
 * The card. Nothing is sent again by itself: the words are in the box, where the person may have
 * changed them, and the focus goes back there once room is made.
 */
export function FullChat({
  refusal,
  changed,
  place,
  onRoom,
  onDone,
  newChat,
  parts,
}: {
  refusal: Refusal;
  /** The chat was compacted, or its limits changed, after the refusal, by whoever. */
  changed: boolean;
  /** Where the models are read, to name the refusal's. */
  place: { readonly api: Api; readonly tenant: string; readonly workspace: string };
  /** Send a command that makes room. */
  onRoom: (command: MakesRoom) => Sent;
  /** Room was made by a button here: the page takes the focus back to the words. */
  onDone: () => void;
  /** The way to a new chat with the words, which is always there. */
  newChat: ReactNode;
  parts: { readonly Alert: typeof Alert; readonly Button: typeof Button };
}) {
  const offered = useQuery(models(place.api, place.tenant, place.workspace)).data ?? [];
  const [doing, setDoing] = useState<Way | null>(null);
  const [done, setDone] = useState<Way | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const choice = offered.length > 1;
  const name = choice
    ? offered.find((model) => model.id === (refusal.model ?? DEFAULT))?.label
    : undefined;
  const take = async (way: Way) => {
    setDoing(way);
    setFailed(null);
    const settled = await onRoom(command(way, refusal));
    setDoing(null);
    if (settled.outcome === "done") {
      setDone(way);
      onDone();
    } else {
      setFailed(undone(way, settled));
    }
  };
  // While one of these is under way its own event may arrive before its answer.
  const made = done ?? (changed && doing === null ? "other" : null);
  if (made !== null) {
    return <parts.Alert key="made">{DONE[made]}</parts.Alert>;
  }
  const more = advice(refusal, choice);
  return (
    <parts.Alert key="full" tone="error">
      <div className="flex flex-col gap-2">
        <p>
          {why(refusal, name)}
          {more && ` ${more}`}
        </p>
        {failed && <p>{failed}</p>}
        <div className="flex flex-wrap items-center gap-2">
          {refusal.ways.map((way, index) => (
            <parts.Button
              key={way}
              size="sm"
              variant={index === 0 ? "primary" : "secondary"}
              pending={doing === way}
              disabled={doing !== null}
              onClick={() => take(way)}
            >
              {label(way, refusal)}
            </parts.Button>
          ))}
          {newChat}
        </div>
        {doing === "compact" && (
          <p className="text-muted text-xs">Compacting the chat. It may take a minute.</p>
        )}
      </div>
    </parts.Alert>
  );
}
