/**
 * How full a chat is, in its menu (portalr ADR-0098, artifactr ADR-0108), loaded the first time
 * the menu opens, with the read of it: words first, then a bar for the states that have a
 * figure. Each state of what the server measured has its own plain sentence, which is also what a
 * screen reader hears, as the menu's description; the bar is only its picture. Nothing in it is
 * in the first page's bytes, and it imports nothing of the kit: the kit's parts would be a chunk
 * every page names.
 */

import { type Api, type ThreadContext, threadContext } from "@portalr/client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

/** From this share of the window on, a chat is nearly full, and the sentence says so. */
export const NEARLY = 0.8;

/** Where the chat is read: the thread's workspace, and who is asking. */
interface Place {
  readonly api: Api;
  readonly tenant: string;
  readonly workspace: string;
}

const tokens = (count: number) => `${count.toLocaleString("en")} tokens`;

/**
 * A share as a person reads it, rounded so that it never claims more or less than is true: not
 * 100% unless the chat is full, not 0% unless it is empty.
 */
function share(fraction: number): string {
  if (fraction < 0.005) {
    return "less than 1%";
  }
  if (fraction < 1 && fraction >= 0.995) {
    return "more than 99%";
  }
  return `about ${Math.round(fraction * 100)}%`;
}

/** What a loaded read says, and the share of the window the bar fills, or null where it has none. */
export function say({ fill, measured_model: counted }: ThreadContext): {
  sentence: string;
  fraction: number | null;
} {
  const { basis, fraction, used_tokens: used, window } = fill;
  if (basis === "not_measured") {
    return {
      sentence: `Nothing has been sent to this model yet, so there is nothing to measure. ${
        window.tokens
          ? `It can read about ${tokens(window.tokens)} at once.`
          : "Its size isn't known."
      }`,
      fraction: null,
    };
  }
  const by =
    basis === "other_model"
      ? ` Counted by ${counted ?? "another model"}, which counts differently.`
      : "";
  if (fraction === null) {
    return {
      sentence: `This model's size isn't known. The chat used about ${tokens(used ?? 0)}.${by}`,
      fraction: null,
    };
  }
  const of = "of what this model can read at once";
  if (fraction > 1) {
    return {
      sentence: `Over what this model can read at once, at ${
        fraction < 1.005 ? "just over 100%" : share(fraction)
      } of it. The next message may fail.${by}`,
      fraction,
    };
  }
  if (fraction === 1) {
    return { sentence: `Full: all ${of}.${by}`, fraction };
  }
  if (fraction === 0) {
    return { sentence: `None ${of} is used.${by}`, fraction };
  }
  const words = share(fraction);
  return {
    sentence:
      fraction >= NEARLY
        ? `Nearly full: ${words} ${of}.${by}`
        : `${words.charAt(0).toUpperCase()}${words.slice(1)} ${of}.${by}`,
    fraction,
  };
}

/** The sentence while it is read, and when it can't be. */
export const LOADING = "Checking how full this chat is…";
export const FAILED = "How full this chat is couldn't be read.";

/**
 * How full the thread is for the model that will answer its next message (null for the agent's
 * own): asked as this mounts, which is when the menu opens, and again when a run ends while it
 * is open, never as a message is posted. `id` is the sentence's, which the menu describes itself
 * by.
 */
export function ChatMeter({
  place,
  thread,
  model,
  running,
  id,
}: {
  place: Place;
  thread: string;
  model: string | null;
  /** A turn is running: when it ends, the figure is read again. */
  running: boolean;
  id: string;
}) {
  const { data, isError, refetch } = useQuery(
    threadContext(place.api, place.tenant, place.workspace, thread, model),
  );
  const was = useRef(running);
  useEffect(() => {
    if (was.current && !running) {
      void refetch();
    }
    was.current = running;
  }, [running, refetch]);
  const { sentence, fraction } = data ? say(data) : { sentence: null, fraction: null };
  const text = sentence ?? (isError ? FAILED : LOADING);
  return (
    <div className="flex flex-col gap-1">
      <p id={id} className="text-fg text-xs">
        {text}
      </p>
      {fraction !== null && fraction > 0 && (
        <>
          {/* Only the sentence is read: a menu owns items, and a meter or a live region in it is
              not allowed, so the bar is its picture (portalr ADR-0098). */}
          <div
            aria-hidden="true"
            className="relative h-(--progress-height) overflow-hidden rounded-(--progress-radius) border border-line bg-paper forced-colors:border-system-text"
          >
            <div
              className={`h-full origin-left transition-transform duration-(--progress-duration) motion-reduce:transition-none forced-color-adjust-none ${
                fraction >= NEARLY
                  ? "bg-status-warn forced-colors:bg-system-text"
                  : "bg-accent forced-colors:bg-system-highlight"
              }`}
              style={{ transform: `scaleX(${Math.min(1, fraction)})` }}
            />
            <span className="absolute inset-y-0 left-[80%] w-px bg-paper" />
          </div>
        </>
      )}
    </div>
  );
}
