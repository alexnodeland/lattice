/**
 * How full a chat is, in its menu (portalr ADR-0098, artifactr ADR-0108), loaded the first time
 * the menu opens, with the read of it: words first, then a bar for the states that have a
 * figure. Each state of what the server measured has its own plain sentence, which is also what a
 * screen reader hears, as the menu's description; the bar is only its picture. Nothing in it is
 * in the first page's bytes, and it imports nothing of the kit: the kit's parts would be a chunk
 * every page names.
 */

import {
  type Api,
  models,
  type OfferedModel,
  type ThreadContext,
  threadContext,
} from "@portalr/client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { DEFAULT } from "../model-memory";

/** From this share of the window on, a chat is nearly full, and the sentence says so. */
export const NEARLY = 0.8;

/** Where the chat is read: the thread's workspace, and who is asking. */
interface Place {
  readonly api: Api;
  readonly tenant: string;
  readonly workspace: string;
}

/** A model as the sentence names it: the id a message asks for, and the picker's label. */
type Named = Pick<OfferedModel, "id" | "label">;

const count = (tokens: number) => tokens.toLocaleString("en");

/**
 * A share as a person reads it, rounded so that it never claims more or less than is true: not
 * 100% unless the chat is full, not 0% unless it is empty.
 */
function share(fraction: number): string {
  if (fraction > 0 && fraction < 0.005) {
    return "less than 1%";
  }
  if (fraction < 1 && fraction >= 0.995) {
    return "more than 99%";
  }
  if (fraction > 1 && fraction < 1.005) {
    return "just over 100%";
  }
  return `${Math.round(fraction * 100)}%`;
}

/**
 * What a loaded read says, and the share of the window the bar fills, or null where it has none:
 * the tokens used, the most the model can read, and which model that is, since each has its own.
 * A model is named by its label where there is a choice of `offered` models, and otherwise not.
 */
export function say(
  { fill, measured_model: measured, model }: ThreadContext,
  offered: readonly Named[] = [],
): { sentence: string; fraction: number | null } {
  const { basis, estimated_tokens: estimated, fraction, used_tokens: used, window } = fill;
  const labelled = (id: string) => offered.find((one) => one.id === id)?.label;
  const name = offered.length > 1 ? labelled(model ?? DEFAULT) : undefined;
  if (basis === "not_measured") {
    return {
      sentence: `Nothing has been sent to a model yet. ${
        window.tokens
          ? `${name ?? "This one"} can read up to ${count(window.tokens)} tokens.`
          : `The most ${name ?? "this one"} can read isn't known.`
      }`,
      fraction: null,
    };
  }
  const by =
    basis === "other_model"
      ? ` Counted by ${(measured && (labelled(measured) ?? measured)) || "another model"}, which counts differently.`
      : "";
  // What was said since the last request, or a compaction left out, is an estimate: so is the whole.
  const amount = `${estimated !== 0 ? "about " : ""}${count(used ?? 0)}`;
  if (fraction === null || !window.tokens) {
    return {
      sentence: capital(
        `${amount} tokens used. The most ${name ?? "this model"} can read isn't known.${by}`,
      ),
      fraction: null,
    };
  }
  const figure = `${amount} of ${count(window.tokens)} tokens`;
  const rest = `(${share(fraction)})${name ? ` with ${name}` : ""}.`;
  if (fraction > 1) {
    return {
      sentence: `Over the maximum: ${figure} ${rest} The next message may fail.${by}`,
      fraction,
    };
  }
  const state = fraction === 1 ? "Full: " : fraction >= NEARLY ? "Nearly full: " : "";
  return { sentence: capital(`${state}${figure} used ${rest}${by}`), fraction };
}

const capital = (sentence: string) => `${sentence.charAt(0).toUpperCase()}${sentence.slice(1)}`;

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
  // The names the picker shows; without them the sentence names no model.
  const offered = useQuery(models(place.api, place.tenant, place.workspace)).data;
  const was = useRef(running);
  useEffect(() => {
    if (was.current && !running) {
      void refetch();
    }
    was.current = running;
  }, [running, refetch]);
  const { sentence, fraction } = data ? say(data, offered) : { sentence: null, fraction: null };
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
                  ? "bg-bad forced-colors:bg-system-text"
                  : "bg-good forced-colors:bg-system-highlight"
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
