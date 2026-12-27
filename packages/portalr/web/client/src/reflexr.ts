/**
 * reflexr's workspace protocol: a workspace's stored rules and runs, as reflexr's own events
 * build them, and the feedback on its runs.
 *
 * The reducer has one handler for every event of reflexr's own that the protocol's schema names,
 * which the compiler checks; the application's events, and any this version doesn't know, are
 * kept by the log and change nothing here, but relayr's `tracker:` events, of which it keeps the
 * item each was about, so a run they fired links to it (lattice RFC-0004).
 */

import type { Feedback } from "./feedback";
import type * as v1 from "./generated/reflexr.v1";
import type { Classified, Protocol, Stream } from "./stream";
import type { TrackerItem } from "./trackers";

/** reflexr's own events, which this version of the protocol names: those whose `type` is a literal. */
export type Known = v1.LoggedEvent extends infer E
  ? E extends { type: infer T }
    ? string extends T
      ? never
      : E
    : never
  : never;

/** What a person did to a run: made it runnable again, skipped it, or cancelled it. */
export interface Intervention {
  readonly kind: "retried" | "skipped" | "cancelled";
  /** Where the log recorded it: no two steps share one. */
  readonly seq: number;
  /** Who did it, as the log recorded. */
  readonly actor: v1.EventFrame["actor"];
  /** When, as the log recorded: an ISO time. */
  readonly at: string;
  /** Why, if they said. */
  readonly reason: string | null;
}

export interface Run {
  readonly id: string;
  readonly rule: string;
  /** Queued for its next attempt (`pending`), running, waiting to retry, or how it ended. */
  readonly status:
    | "pending"
    | "running"
    | "retrying"
    | "succeeded"
    | "dead_lettered"
    | "cancelled"
    | "skipped";
  readonly attempt: number;
  /** How many times a person retried it: each retry starts its attempts again. */
  readonly retries: number;
  /** The `seq` it started at: the later, the newer. */
  readonly started: number;
  /** A stable code for why the last attempt failed, such as `guardrail_blocked`; never the error. */
  readonly reason: string | null;
  /** What people did to it, oldest first. */
  readonly history: readonly Intervention[];
  /** The feedback given on it, oldest first. */
  readonly feedback: readonly Feedback<v1.EventFrame["actor"]>[];
  /** The causal chain it belongs to, by the id of the chain's first event. */
  readonly chain: string;
}

export interface Rule {
  readonly name: string;
  readonly version: number;
  readonly archived: boolean;
  readonly firings: number;
}

export interface Workspace {
  readonly rules: Readonly<Record<string, Rule>>;
  readonly runs: Readonly<Record<string, Run>>;
  /**
   * The item each `tracker:` event was about, by the event's `seq`, for the firings that match it;
   * never what it said. It holds one entry per such event the stream brought.
   */
  readonly tracked: Readonly<Record<number, TrackerItem>>;
  /** The tracker items each firing matched, by its run's id, where it matched any. */
  readonly firedBy: Readonly<Record<string, readonly TrackerItem[]>>;
}

type Handlers = {
  readonly [T in Known["type"]]: (
    state: Workspace,
    event: Extract<Known, { type: T }>,
    envelope: v1.EventFrame,
  ) => Workspace;
};

function withRun(state: Workspace, id: string, change: Partial<Run>): Workspace {
  const run: Run = state.runs[id] ?? {
    id,
    rule: "",
    status: "running",
    attempt: 1,
    retries: 0,
    started: 0,
    reason: null,
    history: [],
    feedback: [],
    chain: "",
  };
  return { ...state, runs: { ...state.runs, [id]: { ...run, ...change } } };
}

function withRule(state: Workspace, name: string, change: Partial<Rule>): Workspace {
  const rule = state.rules[name] ?? { name, version: 0, archived: false, firings: 0 };
  return { ...state, rules: { ...state.rules, [name]: { ...rule, ...change } } };
}

/** A run a person changed: its new status, if any, and what they did, with who and when. */
function intervened(
  kind: Intervention["kind"],
  status: Run["status"],
  extra: (state: Workspace, id: string) => Partial<Run> = () => ({}),
) {
  return (
    state: Workspace,
    event: { readonly run_id: string; readonly reason?: string | null },
    envelope: v1.EventFrame,
  ): Workspace => {
    const history = state.runs[event.run_id]?.history ?? [];
    const step: Intervention = {
      kind,
      seq: envelope.seq,
      actor: envelope.actor,
      at: envelope.ts,
      reason: event.reason ?? null,
    };
    return withRun(state, event.run_id, {
      status,
      history: [...history, step],
      ...extra(state, event.run_id),
    });
  };
}

function ignore(state: Workspace): Workspace {
  return state;
}

const handlers: Handlers = {
  "reflexr:rule_installed": (state, event) =>
    withRule(state, event.rule, { version: event.version, archived: false }),
  "reflexr:rule_archived": (state, event) =>
    withRule(state, event.rule, { version: event.version, archived: true }),
  "reflexr:rule_fired": (state, event) => {
    const fired = withRule(state, event.rule, {
      firings: (state.rules[event.rule]?.firings ?? 0) + 1,
    });
    // Two of an item's changes in one firing are one item.
    const seen = new Map(
      event.matched.flatMap((seq) => {
        const item = state.tracked[seq];
        return item ? [[`${item.tracker} ${item.link}`, item] as const] : [];
      }),
    );
    const items = [...seen.values()];
    return items.length === 0
      ? fired
      : { ...fired, firedBy: { ...fired.firedBy, [event.firing_id]: items } };
  },
  "reflexr:run_started": (state, event, envelope) =>
    withRun(state, event.run_id, {
      rule: event.rule,
      status: "running",
      attempt: event.attempt,
      // Its first attempt's `seq`: a later attempt doesn't make the run newer.
      started: state.runs[event.run_id]?.started || envelope.seq,
      chain: envelope.correlation_id,
    }),
  "reflexr:run_retrying": (state, event) =>
    withRun(state, event.run_id, {
      status: "retrying",
      attempt: event.attempt,
      reason: event.reason ?? null,
    }),
  "reflexr:run_requeued": intervened("retried", "pending", (state, id) => ({
    retries: (state.runs[id]?.retries ?? 0) + 1,
    // A new set of attempts: why the last failed is no longer the news.
    reason: null,
  })),
  "reflexr:run_succeeded": (state, event) =>
    withRun(state, event.run_id, { status: "succeeded", reason: null }),
  "reflexr:run_dead_lettered": (state, event) =>
    withRun(state, event.run_id, { status: "dead_lettered", reason: event.reason ?? null }),
  "reflexr:run_cancelled": intervened("cancelled", "cancelled"),
  "reflexr:run_skipped": intervened("skipped", "skipped"),
  // Facts the store doesn't show: a rule's errors, resets and progress, and ticks.
  "reflexr:rule_errored": ignore,
  "reflexr:rule_reset": ignore,
  "reflexr:run_progressed": ignore,
  "reflexr:tick": ignore,
  "reflexr:feedback_given": (state, event, envelope) => {
    const { target } = event;
    const run = target.kind === "run" ? state.runs[target.run_id] : null;
    if (!run) {
      return state; // a firing's or a chain's, or a run before what the store read
    }
    const feedback = { actor: envelope.actor, type: event.feedback_type, value: event.value };
    return withRun(state, run.id, { feedback: [...run.feedback, feedback] });
  },
};

/**
 * The events a run is built from, which a stream asks for in its hello and no others: a screen
 * that shows runs alone then gets none of the bodies of the application's events, which may hold
 * what people said (portalr ADR-0032).
 */
export const RUN_EVENTS: readonly Known["type"][] = [
  "reflexr:run_started",
  "reflexr:run_retrying",
  "reflexr:run_requeued",
  "reflexr:run_succeeded",
  "reflexr:run_dead_lettered",
  "reflexr:run_cancelled",
  "reflexr:run_skipped",
];

/** Whether the event is one of reflexr's own that this version knows. */
export function isKnown(event: v1.LoggedEvent): event is Known {
  return Object.hasOwn(handlers, event.type);
}

/**
 * The item a `tracker:` event was about, if relayr's followers published it, as their source,
 * `tracker`, and it names and links its item (lattice RFC-0004): an event of that type from anyone
 * else is no item, whether or not the application reserved the namespace. What the event says of
 * the item isn't kept.
 */
export function trackerItem(envelope: v1.EventFrame): TrackerItem | null {
  const { event, actor } = envelope;
  if (!event.type.startsWith("tracker:") || actor.kind !== "source" || actor.name !== "tracker") {
    return null;
  }
  const { tracker, name, link } = event as Record<string, unknown>;
  return typeof tracker === "string" && typeof name === "string" && typeof link === "string"
    ? { tracker, name, link }
    : null;
}

/** The state after one event. */
export function apply(state: Workspace, envelope: v1.EventFrame): Workspace {
  const { event } = envelope;
  if (!isKnown(event)) {
    const item = trackerItem(envelope);
    return item === null
      ? state
      : { ...state, tracked: { ...state.tracked, [envelope.seq]: item } };
  }
  // A correlated union: `handlers[event.type]` takes this very event, which the compiler can't
  // follow through the lookup.
  const handler = handlers[event.type] as (
    state: Workspace,
    event: Known,
    envelope: v1.EventFrame,
  ) => Workspace;
  return handler(state, event, envelope);
}

function classify(frame: v1.ServerFrame): Classified<v1.ServerFrame, v1.CommandResult> {
  switch (frame.type) {
    case "welcome":
      return { kind: "welcome", headSeq: frame.head_seq, reset: frame.reset ?? false };
    case "replay_complete":
      return { kind: "replay_complete" };
    case "event":
      return { kind: "event", envelope: frame };
    case "command_result":
      return { kind: "result", result: frame };
    case "error":
      return { kind: "error", message: frame.message, commandId: frame.command_id };
    default:
      return frame satisfies never;
  }
}

/** The result of a command too large to send: refused here, never sent (see `COMMAND_BYTES`). */
const refusedAsTooLarge = (commandId: string): v1.CommandResult => ({
  type: "command_result",
  command_id: commandId,
  ok: false,
  rejection: { type: "too_large" },
});

/** reflexr's workspace protocol, for a `Stream`. A publish with an `id` is idempotent itself. */
export const reflexr: Protocol<Workspace, v1.ServerFrame, v1.Command, v1.CommandResult> = {
  name: "reflexr.v1",
  initial: () => ({ rules: {}, runs: {}, tracked: {}, firedBy: {} }),
  classify,
  apply,
  other: (state) => state,
  creates: () => false,
  refusal: refusedAsTooLarge,
};

/** A store over a reflexr workspace's stream. */
export type ReflexrStream = Stream<
  Workspace,
  v1.ServerFrame,
  v1.Command,
  v1.CommandResult,
  v1.Hello
>;
