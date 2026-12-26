/**
 * A chat's size and its limits (portalr ADR-0098, ADR-0107; artifactr ADR-0108, ADR-0113), loaded
 * the first time anything shows them: the sentence and its bar in the chat's menu, the same in the
 * message box's options with the limits themselves to change, and the quiet line over the box as a
 * chat nears its start or is compacted. Each state has its own plain words; a bar is only their
 * picture. Nothing in it is in the first page's bytes, and it imports nothing of the kit, whose
 * parts the page hands it: they would be a chunk every page names.
 */

import type { OfferedModel, ThreadContext } from "@portalr/client";
import type { Button, IconButton, Sent, Switch, TextField } from "@portalr/ui";
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { DEFAULT } from "../chat-model";
import { type Compacting, NEARLY, type SizeRead, type Standing, standing } from "../chat-standing";

/** The earliest a chat may be set to be compacted, in percent of its maximum (lattice ADR-0051). */
const EARLIEST = 20;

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

const capital = (sentence: string) => `${sentence.charAt(0).toUpperCase()}${sentence.slice(1)}`;

/** What another model's count is worth, where the figure is one. */
function countedBy({ fill, measured_model: measured }: ThreadContext, offered: readonly Named[]) {
  const label = offered.find((one) => one.id === measured)?.label ?? measured;
  return fill.basis === "other_model"
    ? `Counted by ${label || "another model"}, which counts differently.`
    : null;
}

/** What the chat uses; "about" where part of it is an estimate, of what was said since. */
const amount = ({ fill }: ThreadContext) =>
  `${fill.estimated_tokens !== 0 ? "about " : ""}${count(fill.used_tokens ?? 0)}`;

/**
 * What a loaded read says, and the share of the maximum the bar fills, or null where it has none:
 * the tokens used, the most the chat may use, and with which model, since each has its own. A
 * model is named by its label where there is a choice of `offered` models, and otherwise not.
 */
export function say(
  read: ThreadContext,
  offered: readonly Named[] = [],
): { sentence: string; fraction: number | null } {
  const { maximum, fraction, tight } = standing(read);
  const name =
    offered.length > 1
      ? offered.find((one) => one.id === (read.model ?? DEFAULT))?.label
      : undefined;
  if (read.fill.basis === "not_measured") {
    const most = !maximum
      ? `The most ${name ?? "this one"} can read isn't known.`
      : maximum === read.fill.window.tokens
        ? `${name ?? "This one"} can read up to ${count(maximum)} tokens.`
        : `This chat may use up to ${count(maximum)} tokens${name ? ` with ${name}` : ""}.`;
    return { sentence: `Nothing has been sent to a model yet. ${most}`, fraction: null };
  }
  const by = countedBy(read, offered);
  const sentences = (...said: (string | null)[]) => said.filter(Boolean).join(" ");
  if (fraction === null || !maximum) {
    const unknown = `The most ${name ?? "this model"} can read isn't known.`;
    return {
      sentence: sentences(capital(`${amount(read)} tokens used.`), unknown, by),
      fraction: null,
    };
  }
  const figure = `${amount(read)} of ${count(maximum)} tokens`;
  const how = `(${share(fraction)})${name ? ` with ${name}` : ""}.`;
  if (fraction > 1) {
    const over = `Over the maximum: ${figure} ${how}`;
    return { sentence: sentences(over, "The next message may fail.", by), fraction };
  }
  const state = fraction === 1 ? "Full: " : tight ? "Nearly full: " : "";
  return { sentence: sentences(capital(`${state}${figure} used ${how}`), by), fraction };
}

/** When the chat is compacted, in words; null where the server says nothing of limits. */
export function starts({ limits }: ThreadContext, { auto, at, start, near }: Standing) {
  if (limits?.unread) {
    return "Its limits couldn't be read, so it isn't compacted by itself just now.";
  }
  if (!limits || auto === null) {
    return null;
  }
  if (!auto) {
    return limits.compact_auto.workspace
      ? "It isn't compacted by itself."
      : "It isn't compacted by itself: that is off for this workspace.";
  }
  if (near === "due") {
    return "It is compacted before its next answer.";
  }
  return start === null
    ? `Compacts by itself at ${at}% of its maximum.`
    : `Compacts by itself at ${count(start)}, the mark.`;
}

/** The figure beside the panel's "Chat size": what it uses of the most it may. */
export function figure(read: ThreadContext): string {
  const { used, maximum } = standing(read);
  if (used === null) {
    return maximum ? `Up to ${count(maximum)} tokens` : "";
  }
  return capital(
    maximum ? `${amount(read)} of ${count(maximum)} tokens` : `${amount(read)} tokens`,
  );
}

/** What the panel says under its bar: what is wrong first, then when the chat is compacted. */
export function notes(read: ThreadContext, offered: readonly Named[] = []): string {
  const stands = standing(read);
  const { used, maximum, fraction, tight } = stands;
  return [
    read.fill.basis === "not_measured" && "Nothing has been sent to a model yet.",
    used !== null && !maximum && "The most this model can read isn't known.",
    fraction !== null && fraction > 1 && "Over the maximum: the next message may fail.",
    fraction === 1 ? "It is full." : fraction !== null && fraction < 1 && tight && "Nearly full.",
    countedBy(read, offered),
    starts(read, stands),
  ]
    .filter(Boolean)
    .join(" ");
}

/** The line over the box, as a chat nears its start: null where there is nothing to say yet. */
export function warning({ near, start, used, fraction }: Standing): string | null {
  switch (near) {
    case "soon":
      return start === null || used === null
        ? null
        : `About ${count(start - used)} tokens until this chat is compacted.`;
    case "due":
      return "This chat is compacted before its next answer.";
    case "filling":
      return `This chat is ${share(fraction ?? 0)} full.`;
    default:
      return null;
  }
}

/** The sentence while it is read, and when it can't be. */
export const LOADING = "Checking how full this chat is…";
export const FAILED = "How full this chat is couldn't be read.";

/**
 * The bar, the picture of a sentence beside it, which assistive technology skips: a menu owns
 * items, and a meter or a live region in it is not allowed (portalr ADR-0098). Its mark stands
 * where the chat is compacted by itself, or, where nothing says, where it is nearly full.
 */
function Bar({ stands }: { stands: Standing }) {
  const { fraction, auto, at, tight } = stands;
  if (fraction === null || fraction === 0) {
    return null;
  }
  const mark = auto === null ? NEARLY * 100 : auto ? at : null;
  return (
    <div aria-hidden="true" className="relative">
      <div className="h-(--progress-height) overflow-hidden rounded-(--progress-radius) border border-line bg-paper forced-colors:border-system-text">
        <div
          className={`h-full origin-left transition-transform duration-(--progress-duration) motion-reduce:transition-none forced-color-adjust-none ${
            tight
              ? "bg-bad forced-colors:bg-system-text"
              : "bg-good forced-colors:bg-system-highlight"
          }`}
          style={{ transform: `scaleX(${Math.min(1, fraction)})` }}
        />
      </div>
      {mark !== null && (
        <span
          data-mark=""
          className="absolute -inset-y-0.5 w-0.5 rounded-full bg-fg forced-color-adjust-none forced-colors:bg-system-text"
          style={{ left: `${mark}%` }}
        />
      )}
    </div>
  );
}

/** How full the chat is, in its menu. `id` is the sentence's, which the menu describes itself by. */
export function ChatMeter({
  size: { read, failed },
  offered,
  id,
}: {
  size: SizeRead;
  offered: readonly Named[];
  id: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <p id={id} className="text-fg text-xs">
        {read ? say(read, offered).sentence : failed ? FAILED : LOADING}
      </p>
      {read && <Bar stands={standing(read)} />}
    </div>
  );
}

/** A command that changes one of the chat's limits; null follows the settings again. */
export type SetsLimit = { readonly type: "set_thread_setting" } & (
  | { readonly key: "context-max"; readonly model: string; readonly value: number | null }
  | { readonly key: "compact:at"; readonly value: number | null }
  | { readonly key: "compact:auto"; readonly value: boolean | null }
);

/** What is said of a compaction someone here asked for. */
export const COMPACTING: Record<Compacting, string> = {
  doing: "Compacting the chat. It may take a minute.",
  done: "The chat was compacted.",
  nothing: "This chat can't be made any shorter just now.",
  closed: "The chat wasn't compacted: the connection closed.",
  refused: "The chat wasn't compacted: the server refused it.",
};

/** The chat's size in the box's options: its figure, its bar, when it is compacted, and what to do. */
export function ChatSize({
  size: { read, failed },
  offered,
  compacting,
  onCompact,
  onLimits,
  parts,
}: {
  size: SizeRead;
  offered: readonly Named[];
  compacting: Compacting | null;
  /** Compact it now, where the reader may. */
  onCompact: (() => void) | undefined;
  /** Show the limits, where the reader may change them. */
  onLimits: (() => void) | undefined;
  parts: { readonly Button: typeof Button };
}) {
  // Nothing to compact in a chat nothing has been sent in, and no limits where none are told.
  const compacts = read && read.fill.basis !== "not_measured" ? onCompact : undefined;
  const limits = read?.limits ? onLimits : undefined;
  return (
    <section aria-label="Chat size" className="flex flex-col gap-1.5">
      <p className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold text-muted text-sm">Chat size</span>
        <span className="text-fg text-xs tabular-nums">{read && figure(read)}</span>
      </p>
      {read && <Bar stands={standing(read)} />}
      <p className="text-muted text-xs">
        {read ? notes(read, offered) : failed ? FAILED : LOADING}
      </p>
      {(compacts || limits) && (
        <div className="flex gap-2 pt-1">
          {compacts && (
            <parts.Button
              variant="secondary"
              size="sm"
              className="flex-1"
              pending={compacting === "doing"}
              onClick={compacts}
            >
              Compact now
            </parts.Button>
          )}
          {limits && (
            <parts.Button
              variant="secondary"
              size="sm"
              className="flex-1"
              data-limits=""
              onClick={limits}
            >
              Change limits
            </parts.Button>
          )}
        </div>
      )}
    </section>
  );
}

/**
 * The quiet line over the box: what is near, or how a compaction asked for here stands, whichever
 * was said last. Compact is on it where nothing else makes room.
 */
export function Nearing({
  stands,
  compacting,
  onCompact,
  onRest,
  parts,
}: {
  stands: Standing | undefined;
  compacting: Compacting | null;
  onCompact: (() => void) | undefined;
  /** The button had the focus and is gone: the page takes the focus to the words. */
  onRest: () => void;
  parts: { readonly Button: typeof Button };
}) {
  const filling = stands?.near === "filling";
  const button = onCompact && filling && compacting !== "done" && compacting !== "nothing";
  const pressed = useRef(false);
  useEffect(() => {
    if (pressed.current && !button) {
      pressed.current = false;
      if (document.activeElement === document.body) {
        onRest();
      }
    }
  }, [button, onRest]);
  return (
    <div className="flex min-h-6 flex-wrap items-center justify-center gap-x-3 px-4 text-xs">
      <p role="status" className={filling || compacting ? "text-fg" : "text-muted"}>
        {compacting ? COMPACTING[compacting] : stands && warning(stands)}
      </p>
      {button && (
        <parts.Button
          variant="ghost"
          size="sm"
          pending={compacting === "doing"}
          onClick={() => {
            pressed.current = true;
            onCompact();
          }}
        >
          Compact now
        </parts.Button>
      )}
    </div>
  );
}

/** Whose value a limit is, in words. */
export const WHOSE = {
  chat: "Set for this chat.",
  starter: "From the settings of whoever started this chat.",
  workspace: "From this workspace's settings.",
  model: "The most this model can read.",
} as const;

/** What was written as a whole number, "32,000", "32.000" and "32 000" too, or null. */
export function whole(written: string): number | null {
  const plain = written.trim();
  return /^\d{1,9}$/.test(plain) || /^\d{1,3}([.,'’\s]\d{3}){1,2}$/.test(plain)
    ? Number(plain.replace(/\D/g, ""))
    : null;
}

/** Why a limit wasn't changed: the most it may be, where that is why (artifactr ADR-0113). */
export function unset({ outcome, result }: Awaited<Sent>): string {
  const { reason, ceiling } = (result?.rejection ?? {}) as {
    readonly reason?: unknown;
    readonly ceiling?: unknown;
  };
  if (outcome === "closed") {
    return "That wasn't saved: the connection closed.";
  }
  if (reason !== "above_ceiling") {
    return "That wasn't saved: the server refused it.";
  }
  return typeof ceiling === "number"
    ? `The most it can be is ${count(ceiling)} now.`
    : "It is off for this workspace now.";
}

/** The chat's limits, by the command's key for each. */
type Limit = SetsLimit["key"];

/**
 * The chat's limits, to change for everyone in it: the most tokens it may use with the model in
 * use, whether it is compacted by itself, and from where. Each says whose value it is, and one set
 * for this chat can follow the settings again. What was changed is sent as Save is pressed, one
 * command each, as two people who change different ones don't undo each other's; one that isn't
 * taken says why under its own field, and the others are saved.
 */
export function ChatLimits({
  limits,
  name,
  onSet,
  onBack,
  parts,
}: {
  limits: NonNullable<ThreadContext["limits"]>;
  /** The model's, where there is a choice of them. */
  name: string | undefined;
  onSet: (command: SetsLimit) => Sent;
  /** Leave them: done with, or not. */
  onBack: () => void;
  parts: {
    readonly Button: typeof Button;
    readonly IconButton: typeof IconButton;
    readonly Switch: typeof Switch;
    readonly TextField: typeof TextField;
    readonly back: Parameters<typeof IconButton>[0]["icon"];
  };
}) {
  const { context_max: most, compact_auto: auto, compact_at: at, model } = limits;
  const [maximum, setMaximum] = useState(most.value === null ? "" : count(most.value));
  const [on, setOn] = useState(auto.value);
  const [start, setStart] = useState(String(at.value));
  const [pending, setPending] = useState(false);
  const [errors, setErrors] = useState<Partial<Record<Limit, string>>>({});
  const byItself = useId();
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => back.current?.focus(), []);

  const tokens = whole(maximum);
  const percent = whole(start);
  /** What was written that can't be sent, by whose field it is. */
  const wrong = () => {
    const found: Partial<Record<Limit, string>> = {};
    if (model !== null && !(maximum === "" && most.value === null)) {
      if (!tokens) {
        found["context-max"] = "Write a whole number of tokens.";
      } else if (most.ceiling !== null && tokens > most.ceiling) {
        found["context-max"] = `The most it can be is ${count(most.ceiling)}.`;
      }
    }
    if (on && (percent === null || percent < EARLIEST || percent > at.workspace)) {
      found["compact:at"] = `Write a whole number from ${EARLIEST} to ${at.workspace}.`;
    }
    return found;
  };

  const send = async (commands: readonly SetsLimit[]) => {
    setPending(true);
    const failed: Partial<Record<Limit, string>> = {};
    for (const command of commands) {
      const settled = await onSet(command);
      if (settled.outcome !== "done") {
        failed[command.key] = unset(settled);
      }
    }
    setPending(false);
    setErrors(failed);
    if (Object.keys(failed).length === 0) {
      onBack();
    }
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    // The panel is drawn within the box, whose form this one's isn't.
    event.stopPropagation();
    const found = wrong();
    setErrors(found);
    if (Object.keys(found).length > 0) {
      return;
    }
    const type = "set_thread_setting";
    void send([
      ...(model !== null && tokens !== null && tokens !== most.value
        ? [{ type, key: "context-max", model, value: tokens } as const]
        : []),
      ...(on !== auto.value ? [{ type, key: "compact:auto", value: on } as const] : []),
      ...(on && percent !== null && percent !== at.value
        ? [{ type, key: "compact:at", value: percent } as const]
        : []),
    ]);
  };
  /** The way back to the settings' value, for one that is this chat's own. */
  const follow = (source: keyof typeof WHOSE | null, what: string, command: SetsLimit) =>
    source === "chat" && (
      <parts.Button
        variant="ghost"
        size="sm"
        className="self-start"
        disabled={pending}
        onClick={() => send([command])}
      >
        Follow the settings<span className="sr-only"> for {what}</span>
      </parts.Button>
    );
  const type = "set_thread_setting";
  const reach = tokens !== null && percent !== null ? Math.ceil((tokens * percent) / 100) : null;
  const said = (...parts: (string | false | null)[]): ReactNode => parts.filter(Boolean).join(" ");
  return (
    <form onSubmit={save} noValidate className="flex flex-col gap-4">
      <div className="flex items-center gap-1">
        <parts.IconButton
          ref={back}
          label="Back to the options"
          icon={parts.back}
          onClick={onBack}
        />
        <p className="font-semibold text-fg text-sm">Limits, for everyone in this chat</p>
      </div>
      {model !== null && (
        <div className="flex flex-col gap-1">
          <parts.TextField
            label={`Most tokens${name ? ` with ${name}` : ""}`}
            inputMode="numeric"
            autoComplete="off"
            value={maximum}
            onChange={(event) => setMaximum(event.currentTarget.value)}
            error={errors["context-max"] ?? null}
            hint={said(
              most.ceiling !== null && `Up to ${count(most.ceiling)}.`,
              most.source && WHOSE[most.source],
            )}
          />
          {follow(most.source, "the most tokens", { type, key: "context-max", model, value: null })}
        </div>
      )}
      <div className="flex flex-col gap-1">
        <span className="flex items-center justify-between gap-3">
          <span id={byItself} className="font-semibold text-fg text-sm">
            Compact by itself
          </span>
          <parts.Switch
            aria-labelledby={byItself}
            aria-describedby={`${byItself}-whose`}
            checked={on}
            disabled={!auto.workspace}
            onCheckedChange={setOn}
          />
        </span>
        <span id={`${byItself}-whose`} className="text-muted text-xs">
          {auto.workspace ? WHOSE[auto.source] : "It is off for this workspace."}
        </span>
        {errors["compact:auto"] && (
          <p role="alert" className="text-fg text-sm">
            {errors["compact:auto"]}
          </p>
        )}
        {follow(auto.source, "compacting by itself", { type, key: "compact:auto", value: null })}
      </div>
      {on && (
        <div className="flex flex-col gap-1">
          <parts.TextField
            label="Compact at, in percent"
            inputMode="numeric"
            autoComplete="off"
            value={start}
            onChange={(event) => setStart(event.currentTarget.value)}
            error={errors["compact:at"] ?? null}
            hint={said(reach !== null && `That is ${count(reach)} tokens.`, WHOSE[at.source])}
          />
          {follow(at.source, "where it starts", { type, key: "compact:at", value: null })}
        </div>
      )}
      <parts.Button type="submit" pending={pending} className="self-end">
        Save
      </parts.Button>
    </form>
  );
}
