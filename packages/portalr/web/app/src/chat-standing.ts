/**
 * Where a chat stands against its limits (portalr ADR-0107; artifactr ADR-0108, ADR-0113), read
 * off the server's answer once, for everything that says it: the ring on the box's options, the
 * line over the box, the panel and the menu. The page holds this much, to know whether there is
 * anything to say; the words are loaded when there is.
 */

import { type Api, type ThreadContext, threadContext } from "@portalr/client";
import type { Sent } from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

/** A chat within this many points of its start is said to be near it. */
const NEAR = 10;

/** From this share on, a chat whose limits aren't known is nearly full. */
export const NEARLY = 0.8;

export interface Standing {
  /** What the chat uses, or null where nobody knows. */
  readonly used: number | null;
  /** The most it may use with this model, or null where that isn't known. */
  readonly maximum: number | null;
  /** What it uses of that, where both are known. */
  readonly fraction: number | null;
  /** Whether it is compacted by itself; null where the server says nothing of limits. */
  readonly auto: boolean | null;
  /** From what percent of its maximum it is compacted, or, with that off, should be. */
  readonly at: number | null;
  /** The same in tokens, where the maximum is known. */
  readonly start: number | null;
  /**
   * What there is to say before anyone asks: it is about to be compacted (`soon`), it is due and
   * its next answer waits for it (`due`), or it is filling up and nothing makes room by itself
   * (`filling`).
   */
  readonly near: "soon" | "due" | "filling" | null;
  /** Little room is left and nothing makes any: what the colours say, always beside its words. */
  readonly tight: boolean;
}

export function standing({ fill, limits, fraction_of_maximum }: ThreadContext): Standing {
  // Nothing sent, or sent and never counted: the chat's size isn't known, whatever else is read
  // (artifactr ADR-0120). It is then no 0%, and nowhere near anything.
  const unknown = fill.basis === "not_measured" || fill.basis === "uncounted";
  const used = unknown ? null : fill.used_tokens;
  // Limits the server couldn't read say nothing of what was chosen: only the model's own holds.
  if (!limits || limits.unread) {
    const maximum = fill.window.tokens ?? null;
    const share = unknown ? null : fill.fraction;
    const unsaid = { auto: null, at: null, start: null, near: null };
    return { used, maximum, fraction: share, ...unsaid, tight: (share ?? 0) >= NEARLY };
  }
  const maximum = limits.context_max.value;
  const fraction = used === null ? null : (fraction_of_maximum ?? null);
  const auto = limits.compact_auto.value;
  const { value: at, tokens: start } = limits.compact_at;
  const percent = (fraction ?? 0) * 100;
  const near = !auto
    ? percent >= at
      ? "filling"
      : null
    : percent >= at
      ? "due"
      : fraction !== null && percent >= at - NEAR
        ? "soon"
        : null;
  return {
    ...{ used, maximum, fraction, auto, at, start, near },
    tight: near === "filling" || percent >= 100,
  };
}

/** A chat's size as its page holds it: the read, once there is one, or that it couldn't be made. */
export interface SizeRead {
  readonly read: ThreadContext | undefined;
  readonly failed: boolean;
}

/**
 * The chat's size for the model its next message asks for, once `wanted`: never as the page loads.
 * It is one read for all that shows it, made again as a turn ends or stops to ask, when `rested`
 * grows, and as the chat is compacted or its limits change, whoever did it, when `resized` moves.
 */
export function useChatSize(
  { api, tenant, workspace }: { api: Api; tenant: string; workspace: string },
  thread: string,
  model: string | null,
  { wanted, rested, resized }: { wanted: boolean; rested: number; resized: number },
): SizeRead & {
  /** Read it again if it couldn't be, as someone looks. */
  readonly again: () => void;
  /** What was read, or, before there is any, what is read now. */
  readonly settled: () => Promise<ThreadContext | undefined>;
} {
  const { data, isError, refetch } = useQuery({
    ...threadContext(api, tenant, workspace, thread, model),
    enabled: wanted,
  });
  const was = useRef({ thread, rested, resized });
  useEffect(() => {
    const before = was.current;
    was.current = { thread, rested, resized };
    const moved = resized !== before.resized || rested > before.rested;
    if (wanted && thread === before.thread && moved) {
      void refetch();
    }
  }, [wanted, thread, rested, resized, refetch]);
  const again = () => {
    if (isError) {
      void refetch();
    }
  };
  const settled = async () => data ?? (await refetch()).data;
  return { read: data, failed: isError, again, settled };
}

/** How asking for a compaction stands: under way, done, or why it came to nothing. */
export type Compacting = "doing" | "done" | "nothing" | "closed" | "refused";

/**
 * Compacting the chat as someone here asked for it. The page holds how it stands, since what it
 * was asked from may be gone before it is done, which can take minutes; `forget` drops it, as the
 * next message does.
 */
export function useCompacting(thread: string, send: (note: string) => Sent) {
  const [asked, setAsked] = useState<{ thread: string; how: Compacting } | null>(null);
  const compact = async (note = "") => {
    setAsked({ thread, how: "doing" });
    const { outcome, result } = await send(note);
    const { type } = (result?.rejection ?? {}) as { readonly type?: unknown };
    const how = outcome === "refused" && type === "invalid_state" ? "nothing" : outcome;
    setAsked({ thread, how });
    return how;
  };
  return {
    compacting: asked?.thread === thread ? asked.how : null,
    compact,
    forget: () => setAsked(null),
  };
}
