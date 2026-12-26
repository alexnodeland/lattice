/**
 * A chat's size and its limits (portalr ADR-0098, ADR-0107; artifactr ADR-0108, ADR-0113), loaded
 * the first time anything shows them: the figure, its bar and its words in the message box's
 * options, with the limits themselves to change, and the quiet line over the box as a chat nears
 * its start or is compacted. Each state has its own plain words; a bar is only their
 * picture. Nothing in it is in the first page's bytes, and it imports nothing of the kit, whose
 * parts the page hands it: they would be a chunk every page names.
 */

import { type OfferedModel, type ThreadContext, WAYS, type Way } from "@portalr/client";
import type {
  Button,
  ChoiceList,
  Disclosure,
  IconButton,
  Ran,
  Sent,
  Switch,
  TextField,
} from "@portalr/ui";
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { type Compacting, NEARLY, type SizeRead, type Standing, standing } from "../chat-standing";

/** The earliest a chat may be set to be compacted, in percent of its maximum (lattice ADR-0051). */
const EARLIEST = 20;

/** The least and the most of a chat that may stay as it is, in percent (artifactr ADR-0116). */
const KEPT = [10, 60] as const;

/** A model as it is named here: the id a message asks for, and the picker's label. */
type Named = Pick<OfferedModel, "id" | "label">;

const count = (tokens: number) => tokens.toLocaleString("en");

/** A share as a person reads it, rounded so that it never says 100% unless the chat is full. */
function share(fraction: number): string {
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

/** What is said where the provider counted no request: not when it is compacted, which it isn't. */
export const UNCOUNTED =
  "The model that answered last didn't say how many tokens it used, so how full this chat is isn't known, and it isn't compacted by itself.";

/** What the panel says under its bar: what is wrong first, then when the chat is compacted. */
export function notes(read: ThreadContext, offered: readonly Named[] = []): string {
  if (read.fill.basis === "uncounted") {
    return UNCOUNTED;
  }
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

/** What is said while it is read, and when it can't be. */
export const LOADING = "Checking how full this chat is…";
export const FAILED = "How full this chat is couldn't be read.";

/**
 * The bar, the picture of the words beside it, which assistive technology skips. Its mark stands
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

/** A command that changes one of the chat's limits; null follows the settings again. */
export type SetsLimit = { readonly type: "set_thread_setting" } & (
  | { readonly key: "context-max"; readonly model: string; readonly value: number | null }
  | { readonly key: "compact:at" | "compact:keep"; readonly value: number | null }
  | { readonly key: "compact:auto"; readonly value: boolean | null }
  | { readonly key: "compact:how"; readonly value: Way | null }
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

/** What each way to compact a chat does with it, as someone who chooses one needs to know. */
const MEANS: Readonly<Record<Way, string>> = {
  newest: "What is older is summarized.",
  fade: "What is older loses its tool results first, and is summarized later.",
  words: "Only old tool results are left out, so the chat can still fill up.",
};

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

/**
 * What `/autocompact` was given, done (portalr ADR-0116): a number of tokens, "200k" and "1M" too,
 * is the most this chat may use with the model in use, and `auto` follows the settings again. What
 * can't be done keeps what was written, and says why.
 */
export async function limitTo(
  given: string,
  limits: ThreadContext["limits"],
  set: (command: SetsLimit) => Sent,
): Promise<Ran> {
  const [, digits = given, unit = ""] = /^(\d{1,4})\s*([km])$/i.exec(given) ?? [];
  const value = given.toLowerCase() === "auto" ? null : whole(digits);
  if (value === 0 || (value === null && given.toLowerCase() !== "auto")) {
    return { kept: true, said: "Write a number of tokens, such as 200k, or auto." };
  }
  if (!limits?.model) {
    const why = limits ? "this model can't have a maximum" : "this chat's limits aren't known";
    return { kept: true, said: `That wasn't saved: ${why}.` };
  }
  const { model, context_max: most, compact_auto: auto } = limits;
  if (value === null && most.source !== "chat") {
    return { said: "This chat's maximum already follows the settings." };
  }
  const tokens = value && value * (UNITS[unit.toLowerCase()] ?? 1);
  const settled = await set({
    type: "set_thread_setting",
    key: "context-max",
    model,
    value: tokens,
  });
  if (settled.outcome !== "done") {
    return { kept: true, said: unset(settled) };
  }
  const done =
    tokens === null
      ? "This chat's maximum follows the settings again."
      : `This chat may now use up to ${count(tokens)} tokens with this model.`;
  return { said: auto.value ? done : `${done} It isn't compacted by itself.` };
}

const UNITS: Readonly<Record<string, number>> = { k: 1_000, m: 1_000_000 };

/** The chat's limits, by the command's key for each. */
type Limit = SetsLimit["key"];

/**
 * The chat's limits, to change for everyone in it: the most tokens it may use with the model in
 * use, whether it is compacted by itself, from where, and how. Each says whose value it is, and one set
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
    readonly ChoiceList: typeof ChoiceList;
    readonly Disclosure: typeof Disclosure;
    readonly IconButton: typeof IconButton;
    readonly Switch: typeof Switch;
    readonly TextField: typeof TextField;
    readonly back: Parameters<typeof IconButton>[0]["icon"];
  };
}) {
  const { context_max: most, compact_auto: auto, compact_at: at, model } = limits;
  const { compact_how: how, compact_keep: keep } = limits;
  const [maximum, setMaximum] = useState(most.value === null ? "" : count(most.value));
  const [on, setOn] = useState(auto.value);
  const [start, setStart] = useState(String(at.value));
  const [way, setWay] = useState(how.value);
  const [newest, setNewest] = useState(String(keep.value));
  const [choosing, setChoosing] = useState(false);
  const [pending, setPending] = useState(false);
  const [errors, setErrors] = useState<Partial<Record<Limit, string>>>({});
  const byItself = useId();
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => back.current?.focus(), []);

  const tokens = whole(maximum);
  const percent = whole(start);
  const kept = whole(newest);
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
    if (kept === null || kept < KEPT[0] || kept > KEPT[1]) {
      found["compact:keep"] = `Write a whole number from ${KEPT[0]} to ${KEPT[1]}.`;
    }
    return found;
  };

  /** Say what was wrong, with the part that is folded open where it is in there. */
  const say = (found: Partial<Record<Limit, string>>) => {
    setErrors(found);
    if (found["compact:keep"]) {
      setChoosing(true);
    }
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
    say(failed);
    if (Object.keys(failed).length === 0) {
      onBack();
    }
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    // The panel is drawn within the box, whose form this one's isn't.
    event.stopPropagation();
    const found = wrong();
    say(found);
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
      ...(way !== how.value ? [{ type, key: "compact:how", value: way } as const] : []),
      ...(kept !== null && kept !== keep.value
        ? [{ type, key: "compact:keep", value: kept } as const]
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
  /** Whose way it is, under the line, or under the choices, which say themselves what each does. */
  const whose = (
    <>
      <span className="text-muted text-xs">
        {said(
          !choosing && MEANS[way],
          WHOSE[how.source],
          !choosing &&
            keep.source === "chat" &&
            `The newest ${keep.value}% stays as it is, as set for this chat.`,
        )}
      </span>
      {errors["compact:how"] && (
        <p role="alert" className="text-fg text-sm">
          {errors["compact:how"]}
        </p>
      )}
      {follow(how.source, "how it is compacted", { type, key: "compact:how", value: null })}
    </>
  );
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
      <div className="flex flex-col gap-1">
        {/* Folded: one line says the way there is, and few need another. */}
        <parts.Disclosure
          look="block"
          open={choosing}
          onOpenChange={setChoosing}
          triggerClassName="text-fg text-sm"
          summary={
            <span className="flex flex-1 flex-wrap justify-between gap-x-3">
              <span className="font-semibold">How it is compacted</span>
              <span>{WAYS[way]}</span>
            </span>
          }
        >
          <parts.ChoiceList
            label="How it is compacted"
            value={way}
            options={(Object.keys(WAYS) as Way[]).map((each) => ({
              value: each,
              label: WAYS[each],
              line: MEANS[each],
            }))}
            onChange={setWay}
          />
          <div className="flex flex-col gap-1 pt-1">{choosing && whose}</div>
          <div className="flex flex-col gap-1 pt-3">
            <parts.TextField
              label="Newest part, in percent"
              inputMode="numeric"
              autoComplete="off"
              value={newest}
              onChange={(event) => setNewest(event.currentTarget.value)}
              error={errors["compact:keep"] ?? null}
              hint={said("How much of the chat stays as it is.", WHOSE[keep.source])}
            />
            {follow(keep.source, "the newest part", { type, key: "compact:keep", value: null })}
          </div>
        </parts.Disclosure>
        {!choosing && whose}
      </div>
      <parts.Button type="submit" pending={pending} className="self-end">
        Save
      </parts.Button>
    </form>
  );
}
