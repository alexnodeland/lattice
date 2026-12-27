/**
 * The chat: what `client`'s artifactr store holds, rendered, and the commands each part sends,
 * handed to the caller. The components know nothing of the transport (lattice RFC-0002).
 */

import { Field } from "@base-ui/react/field";
import type { Artifactr, ArtifactrV1, Thumb } from "@portalr/client";
import {
  type DragEvent,
  type FormEvent,
  type KeyboardEvent,
  type MouseEvent,
  type ReactElement,
  type ReactNode,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Alert } from "./alert";
import { WhatItHadRead } from "./approval";
import type { Values } from "./artifactr-ui";
import { kindIn } from "./artifacts";
import { Button, ButtonLink } from "./button";
import { cn } from "./cn";
import { begunBy, CommandList, type ComposerCommand, commandIn } from "./composer-commands";
import { CopyButton } from "./copy-button";
import { Disclosure } from "./disclosure";
import { draftKey, store, stored } from "./drafts";
import { endedBy, readAskForm } from "./form-schema";
import { unhidden } from "./hidden";
import { Icon } from "./icon";
import { IconButton } from "./icon-button";
import { glyphs } from "./icons";
import { card } from "./inline-artifact";
import { FeatureOff, useFormLock } from "./integrations";
import { Markdown } from "./markdown";
import { Menu, type MenuItem } from "./menu";
import { useRetrying } from "./on-demand";
import { Questions, type QuestionsAnswer } from "./questions";
import { FOUND, saidAt, useRevealed } from "./reveal";
import { SchemaForm } from "./schema-form";
import { type Segment, SegmentedFilter } from "./segmented-filter";
import { type Sent, Unsent, useSending } from "./sending";
import { FOLDED_LINES, SourceView } from "./source-view";
import { ASKING, FEEDBACK } from "./states";
import { StatusBadge, type Tone } from "./status-badge";
import { TextField } from "./text-field";
import { useCoarsePointer } from "./touch";
import { TYPE } from "./type";

export { unhidden } from "./hidden";

/** A button that sends one command, waits while it is in flight, and says why one wasn't done. */
export function CommandButton({
  onSend,
  variant = "secondary",
  children,
}: {
  onSend: () => Sent;
  variant?: "primary" | "secondary";
  children: ReactNode;
}) {
  const { pending, unsent, send } = useSending();
  return (
    <span className="inline-flex flex-col gap-1">
      <Button variant={variant} pending={pending} onClick={() => send(onSend)}>
        {children}
      </Button>
      <Unsent reason={unsent} />
    </span>
  );
}

/** Give thumbs up or down, and why, if the person says. */
export type GiveThumbs = (up: boolean, comment: string | null) => Sent;

/**
 * Thumbs on something: up or down, then why, if the person wants to say. Each is sent as it is
 * given, and the latest is what shows.
 */
export function Thumbs({ given, onThumbs }: { given: Thumb | null; onThumbs: GiveThumbs }) {
  const { pending, thumb, why } = useThumbs(onThumbs);
  return (
    <fieldset aria-label="Feedback" className="m-0 flex min-w-0 flex-col gap-1 border-0 p-0">
      <span className="flex gap-1">
        <IconButton
          label="Helpful"
          icon={glyphs.thumbsUp}
          aria-pressed={given?.up === true}
          disabled={pending}
          focusableWhenDisabled
          onClick={() => thumb(true)}
        />
        <IconButton
          label="Not helpful"
          icon={glyphs.thumbsDown}
          aria-pressed={given?.up === false}
          disabled={pending}
          focusableWhenDisabled
          onClick={() => thumb(false)}
        />
      </span>
      {why(given)}
    </fieldset>
  );
}

/**
 * A page's actions as a row: its own, then an overflow menu holding thumbs on it as items checked
 * as they stand (portalr ADR-0080). A thumb given opens the "why" under the row, as `Thumbs` does.
 */
export function ActionsMenu({
  label,
  given,
  onThumbs,
  items = [],
  open,
  onOpenChange,
  unseen = false,
}: {
  /** Whether its button is for a screen reader alone, as where a long press opens it. */
  unseen?: boolean;
  /** The menu's name, such as "File actions". */
  label: string;
  given: Thumb | null;
  /** Give thumbs; without it, the menu holds the actions alone. */
  onThumbs?: GiveThumbs;
  /** The actions before the thumbs, if any. */
  items?: readonly MenuItem[];
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const thumbs = useThumbItems(given, onThumbs);
  return (
    <div className="flex min-w-0 flex-col items-end gap-1">
      {/* Unseen, it shows once the keyboard reaches it, never as an invisible stop. */}
      <span className={unseen ? "sr-only start-0 has-focus-visible:not-sr-only" : "contents"}>
        <Menu
          label={label}
          icon={glyphs.more}
          {...(open !== undefined && { open })}
          {...(onOpenChange && { onOpenChange })}
          items={[...items, ...thumbs.items]}
        />
      </span>
      {thumbs.why}
    </div>
  );
}

/**
 * Thumbs on something as items of a menu, checked as they stand, and what is said under it: the
 * "why" once one is given. Neither, where the reader may give none. For a menu that is the page's
 * own, such as its title's (`BarTitle`); a row of actions has `ActionsMenu`.
 */
export function useThumbItems(
  given: Thumb | null,
  onThumbs: GiveThumbs | undefined,
): { readonly items: readonly MenuItem[]; readonly why: ReactNode } {
  const { pending, thumb, why } = useThumbs(onThumbs ?? NO_THUMBS);
  if (!onThumbs) {
    return { items: [], why: null };
  }
  const item = (label: string, up: boolean): MenuItem => ({
    label,
    checked: given?.up === up,
    disabled: pending,
    // The one already given is given: choosing it again sends nothing.
    onSelect: () => {
      if (given?.up !== up) {
        void thumb(up);
      }
    },
  });
  return { items: [item("Helpful", true), item("Not helpful", false)], why: why(given) };
}

const NO_THUMBS: GiveThumbs = async () => ({ outcome: "done" });

/** How long a press is held before it opens a message's actions, where the pointer can't hover. */
const LONG_PRESS_MS = 500;

/** Thumbs sent as given, then why, if the person wants to say: what `Thumbs` and `ActionsMenu` share. */
function useThumbs(onThumbs: GiveThumbs) {
  const { pending, unsent, send } = useSending();
  const [chosen, setChosen] = useState<boolean | null>(null);
  async function thumb(up: boolean) {
    if (await send(() => onThumbs(up, null))) {
      setChosen(up);
    }
  }
  async function explain(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const comment = String(new FormData(event.currentTarget).get("comment")).trim();
    if (chosen !== null && (await send(() => onThumbs(chosen, comment || null)))) {
      setChosen(null);
    }
  }
  const why = (given: Thumb | null) => (
    <>
      {given?.comment && <p className="text-muted text-xs">You said: {given.comment}</p>}
      {chosen !== null && (
        <form className="flex items-end gap-2" onSubmit={explain}>
          <TextField label="Why? (optional)" name="comment" className="flex-1" />
          <Button type="submit" variant="secondary" pending={pending}>
            Add
          </Button>
        </form>
      )}
      <Unsent reason={unsent} />
    </>
  );
  return { pending, thumb, why } as const;
}

type MessageProps = {
  message: Artifactr.Message;
  /** How to name who posted it, which names the message too. */
  author: string;
  /** Whether the reader posted it, which sets it at the end of the line, as theirs. */
  mine?: boolean;
  /** Whether it is on its way: shown as the reader wrote it until the thread has it. */
  sending?: boolean;
  /** Send it again, under its id, where its answer never came: it says so, with a button. */
  onSendAgain?: () => Sent;
  /** The reader's thumbs on it, as `client`'s `thumbs` reads them. */
  thumbs?: Thumb | null;
  /**
   * Whether the pointer can't hover, as a finger can't: then the actions are a menu, which a long
   * press on the message opens too. Read from the pointer unless a test says.
   */
  coarse?: boolean;
  /** Give thumbs; without it, there are none. */
  onThumbs?: GiveThumbs;
};

/** The room of a message's row of actions, where the pointer hovers and the row is always there. */
const ACTIONS_ROW = "min-h-7";

/** What the reader can reach inside a message, which its fold takes out of the tab order. */
const REACHABLE = "a[href], button, input, select, textarea, [tabindex]";

/**
 * The message grammar (portalr ADR-0081): the reader's words sit on the quiet wash at the end of
 * the line, the agent's unboxed on the page at its start, with the name above each.
 */
const bubble = (mine: boolean) =>
  mine
    ? "min-w-0 max-w-full break-words text-start rounded-(--bubble-radius) rounded-ee-(--radius-2) bg-bubble px-(--bubble-pad-x) py-(--bubble-pad-y)"
    : "min-w-0 max-w-full break-words";

/**
 * One message, named for who posted it: their name, its Markdown in a bubble, a way to copy it as
 * the Markdown it was written in, and the reader's thumbs. The reader's own are at the end of the
 * line, the agent's and others' at its start, in either direction of writing. A notice is set
 * apart, without a bubble.
 */
export function Message({
  message,
  author,
  mine = false,
  sending = false,
  onSendAgain,
  thumbs = null,
  coarse,
  onThumbs,
}: MessageProps) {
  const name = useId();
  const notice = message.kind === "notice";
  // A long message is folded past the code block's height, measured as it is drawn, with a way to
  // the whole (portalr ADR-0080): a few long lines fold as many short ones do. What the fold hides
  // is out of the tab order, so the keyboard never lands on what can't be seen.
  const body = useRef<HTMLDivElement>(null);
  const [long, setLong] = useState(false);
  const [whole, setWhole] = useState(false);
  // A search that found words in it, past the fold, shows all of it.
  const sought = useRevealed(sending ? undefined : message.seq);
  useEffect(() => {
    if (sought !== null) {
      setWhole(true);
    }
  }, [sought]);
  useLayoutEffect(() => {
    const box = body.current;
    if (!box || whole) {
      return;
    }
    const measure = () => {
      const folded = box.scrollHeight > box.clientHeight;
      setLong(folded);
      const bottom = box.getBoundingClientRect().bottom;
      for (const each of box.querySelectorAll<HTMLElement>(REACHABLE)) {
        const away = folded && each.getBoundingClientRect().top >= bottom;
        if (away && each.dataset.folded === undefined) {
          each.dataset.folded = each.getAttribute("tabindex") ?? "";
          each.tabIndex = -1;
        } else if (!away && each.dataset.folded !== undefined) {
          const was = each.dataset.folded;
          delete each.dataset.folded;
          was ? each.setAttribute("tabindex", was) : each.removeAttribute("tabindex");
        }
      }
    };
    measure();
    const resized = new ResizeObserver(measure);
    resized.observe(box);
    resized.observe(box.firstElementChild ?? box);
    return () => {
      resized.disconnect();
      // Whole, everything in it is reachable again.
      for (const each of box.querySelectorAll<HTMLElement>("[data-folded]")) {
        const was = each.dataset.folded;
        delete each.dataset.folded;
        was ? each.setAttribute("tabindex", was) : each.removeAttribute("tabindex");
      }
    };
  }, [whole]);
  // Where the pointer can't hover, the actions are a menu (portalr ADR-0080), opened by its button
  // or by a long press on the message; what it copied is said for a screen reader.
  const fingers = useCoarsePointer();
  const menu = coarse ?? fingers;
  const [opened, setOpened] = useState(false);
  const [said, setSaid] = useState("");
  const press = useRef<ReturnType<typeof setTimeout> | null>(null);
  const release = () => {
    if (press.current !== null) {
      clearTimeout(press.current);
      press.current = null;
    }
  };
  const copy = () =>
    Promise.resolve()
      .then(() => navigator.clipboard.writeText(message.content))
      .then(
        () => setSaid("Copied as Markdown"),
        () => setSaid("Couldn't copy"),
      );
  return (
    <li
      aria-labelledby={name}
      aria-busy={sending || undefined}
      // Where a search takes the reader to, which it focuses for a screen reader.
      {...(!sending && { id: saidAt(message.seq), tabIndex: -1 })}
      className={cn(
        "group flex flex-col gap-1",
        FOUND,
        // The reader's own sit at the end of the line, in at most 85% of it; the rest at its start
        // (portalr ADR-0081, as amended), in either direction of writing.
        mine
          ? "max-w-[min(85%,var(--bubble-max-width))] items-end self-end"
          : "max-w-[min(100%,var(--bubble-max-width))] items-start self-start",
        notice && "text-muted italic",
      )}
    >
      <span id={name} className={cn("font-semibold text-xs", mine ? "text-fg" : "text-muted")}>
        {author}
      </span>
      <div
        className={notice ? "min-w-0 max-w-full" : bubble(mine)}
        {...(menu &&
          !sending && {
            onPointerDown: () => {
              release();
              press.current = setTimeout(() => setOpened(true), LONG_PRESS_MS);
            },
            onPointerUp: release,
            onPointerCancel: release,
            onPointerMove: release,
            // The browser's own menu on a long press would come over the message's.
            onContextMenu: (event: MouseEvent<HTMLDivElement>) => event.preventDefault(),
          })}
      >
        <div
          ref={body}
          className={cn(
            !whole && "relative max-h-(--code-block-max-height)",
            long && !whole && "overflow-hidden",
          )}
        >
          <Markdown>{message.content}</Markdown>
          {long && !whole && (
            <div
              aria-hidden="true"
              className="absolute inset-x-0 bottom-0 h-16 bg-linear-to-t from-surface to-transparent"
            />
          )}
        </div>
        {long && (
          // One button, kept, so the focus has somewhere to stay as it is pressed.
          <Button
            variant="secondary"
            size="sm"
            className="mt-2"
            aria-expanded={whole}
            onClick={() => setWhole((was) => !was)}
          >
            {whole ? "Show less" : "Show the whole message"}
          </Button>
        )}
      </div>
      <div
        className={cn(
          "flex flex-wrap items-start gap-1",
          !menu && ACTIONS_ROW,
          // Where the pointer hovers, the actions show as it rests on the message, or the keyboard
          // reaches them; the row keeps its height, so nothing moves. What was said stays shown.
          !sending &&
            !menu &&
            !thumbs?.comment &&
            `fine:opacity-0 fine:group-focus-within:opacity-100 fine:group-hover:opacity-100 ${FEEDBACK}`,
        )}
      >
        {sending && onSendAgain ? (
          <span className="flex items-center gap-2">
            <span className={TYPE.note}>It may not have been sent.</span>
            <CommandButton onSend={onSendAgain}>Send again</CommandButton>
          </span>
        ) : sending ? (
          <span className={TYPE.note}>Sending…</span>
        ) : menu ? (
          <>
            {/* No glyph under every message (portalr ADR-0085): a long press opens the sheet;
                the trigger is there for a screen reader alone. */}
            <ActionsMenu
              label="Message actions"
              unseen
              given={thumbs}
              {...(onThumbs && { onThumbs })}
              items={[{ label: "Copy as Markdown", onSelect: copy }]}
              open={opened}
              onOpenChange={setOpened}
            />
            <span role="status" className="sr-only">
              {said}
            </span>
          </>
        ) : (
          <>
            <CopyButton text={message.content} what="as Markdown" />
            {onThumbs && <Thumbs given={thumbs} onThumbs={onThumbs} />}
          </>
        )}
      </div>
    </li>
  );
}

/** What a turn shows beyond its words, loaded as the first run streams (portalr ADR-0083). */
const loadStreaming = () => import("./on-demand/streaming");

/**
 * Load what a turn shows beyond its words ahead of the first run: a thread's page calls it as it
 * opens, so a turn's first phase doesn't wait on a round trip.
 */
export function prefetchStreaming(): void {
  loadStreaming().catch(() => {}); // a failure here is heard, and tried again, by the strip
}

/**
 * What a run is streaming, as it arrives, in the bubble its message will have, so nothing moves
 * when the message replaces it: its thinking, folded, then its words; before either, nothing, as
 * the turn's strip says it works (portalr ADR-0083). Nothing of it is announced as it grows
 * (`aria-live="off"` in the log): the posted message is. Its words are read as any message's are,
 * though the model wrote them before a tool call, or the run ended. A run that failed, or was
 * stopped, keeps what it had streamed, as `ended` says; the thread says a stop as a line of the
 * log, which announces it.
 */
export function Streaming({
  text,
  author,
  live,
  ended,
}: {
  text: string;
  author: string;
  /** The run's live state, for its thinking; without it, the words alone. */
  live?: Artifactr.Live;
  /** How the run ended, where it did before its reply: what it streamed is left as it was. */
  ended?: "failed" | "stopped";
}) {
  const thinking = live?.thinking ?? "";
  // How long it thought, in the add-on's words, loaded ahead as the thread opens.
  const addon = useRetrying(loadStreaming, thinking !== "", live?.phase);
  const state = ended ? "didn't finish" : text ? "is writing" : "is thinking";
  const fingers = useCoarsePointer();
  // The start of what streamed may be missing: cut to its cap, or lost to a reconnect.
  const words = live?.truncated ? `…${text}` : text;
  if (!text && !thinking) {
    return null;
  }
  return (
    <li
      className="flex max-w-[min(100%,var(--bubble-max-width))] flex-col items-start gap-1 self-start"
      aria-live="off"
      aria-busy={ended ? undefined : "true"}
      aria-label={`${author} ${state}`}
    >
      <span className="font-semibold text-muted text-xs">{author}</span>
      {thinking !== "" && (
        // The thinking, folded under a line that says it is thinking, or for how long it
        // thought: live only, never kept, which the panel says. Nothing of it is announced.
        <Disclosure
          summary={
            live && addon ? (
              <addon.Thought live={live} ended={ended} />
            ) : live?.phase === "thinking" && !ended ? (
              "Thinking…"
            ) : (
              "Thought" // how long, once the add-on has loaded
            )
          }
          className={TYPE.note}
        >
          <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">
            <bdi>{thinking}</bdi>
          </pre>
          <p className="mt-1">Thinking isn't kept: it goes when the page does.</p>
        </Disclosure>
      )}
      {text && (
        <div className={bubble(false)}>
          <Markdown streaming={!ended}>{words}</Markdown>
        </div>
      )}
      {/* Where a message has that row, its room, so nothing moves when it replaces this. */}
      {!fingers && <div aria-hidden="true" className={ACTIONS_ROW} />}
    </li>
  );
}

/** A thread's messages, oldest first, and what is streaming after them, announced as they come. */
export function Messages({ children, className }: { children: ReactNode; className?: string }) {
  const list = useRef<HTMLOListElement>(null);
  const end = useRef<HTMLDivElement>(null);
  // Away from the end, and more arrived since (portalr ADR-0080): the way back to the latest is
  // offered, and never while the end is in view, where the page follows what arrives on its own.
  const [away, setAway] = useState(false);
  const [arrived, setArrived] = useState(false);
  useEffect(() => {
    if (end.current === null || list.current === null) {
      return;
    }
    const seeing = new IntersectionObserver(([entry]) => {
      const visible = entry?.isIntersecting ?? true;
      setAway(!visible);
      if (visible) {
        setArrived(false);
      }
    });
    seeing.observe(end.current);
    const growing = new MutationObserver(() => setArrived(true));
    growing.observe(list.current, { childList: true });
    return () => {
      seeing.disconnect();
      growing.disconnect();
    };
  }, []);
  const toLatest = () => {
    const last = list.current?.lastElementChild;
    if (last instanceof HTMLElement) {
      if (!last.hasAttribute("tabindex")) {
        last.tabIndex = -1;
      }
      last.focus({ preventScroll: true });
    }
    end.current?.scrollIntoView({
      block: "end",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  };
  return (
    <div className="relative">
      <div role="log" aria-label="Messages">
        <ol ref={list} className={cn("flex flex-col gap-4 phone:gap-2", className)}>
          {children}
        </ol>
      </div>
      <div ref={end} aria-hidden="true" className="h-px" />
      {away && arrived && (
        <div className="pointer-events-none sticky bottom-(--composer-clearance,0px) flex justify-center pb-2">
          <Button
            variant="secondary"
            size="sm"
            className="as-afloat pointer-events-auto"
            onClick={toLatest}
          >
            <Icon icon={glyphs.arrowDown} className="size-3.5" />
            Jump to latest
          </Button>
        </div>
      )}
    </div>
  );
}

/** Whether what is written takes more than a line of the box it is in. */
function wraps(box: HTMLTextAreaElement): boolean {
  const { lineHeight, paddingTop, paddingBottom } = getComputedStyle(box);
  const words = box.scrollHeight - Number.parseFloat(paddingTop) - Number.parseFloat(paddingBottom);
  return words > 1.5 * Number.parseFloat(lineHeight);
}

/** A box that does nothing itself: one list, so that it is the same from one drawing to the next. */
const NO_COMMANDS: readonly ComposerCommand[] = [];

/**
 * Write a message: Enter sends it, Shift+Enter starts a new line, and composing text waits. It is
 * one line, what it adds at its start and its options and Send at its end, the same at every width
 * (portalr ADR-0106); words that need more than that line take the box's whole width, over the
 * controls, and it grows with them, to a height, then scrolls (portalr ADR-0079). It clears as it
 * sends, as the thread shows the message at once; one refused comes back. Given `commands`, a slash
 * first lists them, and a line that is one is run, never sent (portalr ADR-0116).
 */
export function Composer({
  onSend,
  disabled = false,
  placeholder = "Message",
  attach,
  options,
  commands = NO_COMMANDS,
  onFiles,
  keep = false,
  known,
  held,
  draft,
}: {
  /**
   * Post the message; the text is cleared as it is sent, and comes back if the server refused
   * it. One whose answer never came may have been posted: the thread offers to send it again.
   */
  onSend: (text: string) => Sent;
  disabled?: boolean;
  /** What the empty box says. */
  placeholder?: string;
  /**
   * A way to attach files, such as the page's uploader, at the start of the row (portalr
   * ADR-0080). Each of its parts is an item of the row; one that is `order-first basis-full`, such
   * as the files going, has a row of its own over the words.
   */
  attach?: ReactNode;
  /** What the message is sent with, such as the chat's options, before Send. */
  options?: ReactNode;
  /** What the box does itself, in the order to list it. */
  commands?: readonly ComposerCommand[];
  /** Files dropped on the composer, where the page takes them. */
  onFiles?: (files: FileList) => void;
  /**
   * Keep the words on any failure, the connection closing included: for a page with no other way
   * to send them again, as the Threads page, which starts a thread from them, has none.
   */
  keep?: boolean;
  /**
   * The ids of the messages known to be posted: what the box said of one that was not known to be
   * sent ("we don't know whether that was sent") goes when it is, and what it said of another
   * message does not.
   */
  known?: ReadonlySet<string>;
  /**
   * The words of messages the chat already shows, on their way or not known to be sent: where the
   * kept draft is the same (as a phone's keyboard leaves it, with a space after), the box starts
   * empty, and the chat has them, in one place.
   */
  held?: readonly string[];
  /**
   * Where the unsent words are kept for this tab, such as the tenant, the person and the thread:
   * they come back after a reload, as the one a new version asks for, and go as the person signs
   * out (portalr ADR-0058).
   */
  draft?: string;
}) {
  const kept = draft && draftKey(draft);
  const [text, setText] = useState(() => {
    const was = (kept && stored(kept)) || "";
    return held?.some((words) => words.trim() === was.trim()) ? "" : was;
  });
  const hint = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  const { pending, unsent, subject, send: sending, forget } = useSending();
  const knownNow = subject !== undefined && known?.has(subject) === true;
  useEffect(() => {
    if (knownNow) {
      forget();
    }
  }, [knownNow, forget]);
  // Whether the words have a row of their own: from when they first take more than their line, and
  // until they are shorter than they were then, as a row of their own is wider than that line.
  const [tall, setTall] = useState(false);
  const turned = useRef(0);
  useLayoutEffect(() => {
    if (tall) {
      setTall(text.length >= turned.current);
    } else if (wraps(box.current as HTMLTextAreaElement)) {
      turned.current = text.length;
      setTall(true);
    }
  }, [text, tall]);
  // A message on its way, or a command, is kept until it is answered: a reload meanwhile, or a
  // connection that closes, brings its words back.
  const [doing, setDoing] = useState(false);
  // Where a message is unposted and the box is empty, its words are kept instead, in the person's
  // own draft: a reload, or another workspace and back, doesn't lose them.
  const unposted = held?.at(-1) ?? "";
  useEffect(() => {
    if (kept && (text || !(pending || doing))) {
      store(kept, text || unposted);
    }
  }, [kept, text, unposted, pending, doing]);
  // A draft not yet sent: leaving the page, or reloading it, asks first.
  const drafted = text.trim() !== "";
  useEffect(() => {
    if (!drafted) {
      return;
    }
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", ask);
    // Reload, chosen in a new version's offer, keeps a kept draft: the page goes without asking.
    const reloading = () => removeEventListener("beforeunload", ask);
    if (kept) {
      addEventListener("portalr:reload", reloading);
    }
    return () => {
      removeEventListener("beforeunload", ask);
      removeEventListener("portalr:reload", reloading);
    };
  }, [drafted, kept]);
  // The commands its words begin, and which is chosen: the first, once a letter says which is
  // meant; none for a slash alone, where Enter chooses the first and runs nothing yet.
  const list = useId();
  const [at, setAt] = useState<number | null>(null);
  const [shut, setShut] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const begun = shut ? NO_COMMANDS : begunBy(text, commands);
  const chosen = at ?? (text.length > 1 ? 0 : -1);
  const write = (words: string) => {
    setText(words);
    setAt(null);
    setShut(false);
    setSaid(null);
  };
  /** Finish a command's name, for what may follow it to be written, which is said until it is. */
  function finish({ name, takes }: ComposerCommand) {
    write(`/${name} `);
    setSaid(takes ? `Add ${takes}, or send it as it is.` : null);
  }
  async function run({ name, run: does }: ComposerCommand, rest: string) {
    write("");
    setDoing(true);
    // Run with the button, which is then disabled, the focus comes back to the words.
    box.current?.focus();
    const ran = (await does?.(rest)) ?? {
      kept: true,
      said: `You can't use /${name} in this chat.`,
    };
    if (ran.kept) {
      setText((written) => written || `/${name} ${rest}`.trim());
      setShut(true);
    }
    setDoing(false);
    // It may have taken minutes: what was said since stays, where this has nothing to say.
    if (ran.said) {
      setSaid(ran.said);
    }
  }
  async function send() {
    const message = text.trim();
    const command = commandIn(message, commands);
    if (command) {
      await run(command.command, command.rest);
    } else if (message && !pending) {
      setSaid(null);
      setText("");
      // Sent with the button, the focus comes back to the words: with nothing left to send the
      // button is disabled, and a disabled button would drop it (portalr ADR-0079).
      box.current?.focus();
      let refused = false;
      const told = (settled: { outcome: string }) => {
        refused = settled.outcome === "refused";
        return false; // the composer says why, whatever it was
      };
      if (!(await sending(() => onSend(message), told)) && (refused || keep)) {
        setText((written) => written || message); // back, unless something new was written
      }
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void send();
  }
  function key(event: KeyboardEvent<HTMLElement>) {
    // An input method's Enter chooses its candidate; it doesn't send.
    if (event.nativeEvent.isComposing) {
      return;
    }
    const one = begun[chosen];
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (begun.length > 0 && !one) {
        setAt(0);
      } else {
        void (one ? run(one, "") : send());
      }
    } else if (begun.length > 0 && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setAt(Math.max(0, Math.min(begun.length - 1, chosen + step)));
    } else if (one && event.key === "Tab" && !event.shiftKey) {
      event.preventDefault();
      finish(one);
    } else if (begun.length > 0 && event.key === "Escape") {
      event.preventDefault();
      setShut(true);
    }
  }
  const form = (
    <form
      className="flex flex-wrap items-center gap-1 as-glass-thick rounded-(--composer-radius) p-(--composer-pad) outline-offset-(--focus-offset) has-[textarea:focus-visible]:outline-(length:--focus-width) has-[textarea:focus-visible]:outline-focus data-over:outline-(length:--focus-width) data-over:outline-accent"
      onSubmit={submit}
      {...(onFiles && {
        onDragOver: (event: DragEvent<HTMLFormElement>) => {
          // Files alone: text dragged over the composer is the browser's to drop as text.
          if (!event.dataTransfer.types.includes("Files")) {
            return;
          }
          event.preventDefault();
          event.currentTarget.dataset.over = "";
        },
        onDragLeave: (event: DragEvent<HTMLFormElement>) => {
          delete event.currentTarget.dataset.over;
        },
        onDrop: (event: DragEvent<HTMLFormElement>) => {
          delete event.currentTarget.dataset.over;
          if (!event.dataTransfer.types.includes("Files")) {
            return;
          }
          event.preventDefault();
          onFiles(event.dataTransfer.files);
        },
      })}
    >
      {/* First to the keyboard and a screen reader, wherever it is drawn: the controls follow it. */}
      <Field.Root
        className={cn("flex min-w-24 flex-1 flex-col", tall ? "-order-1 basis-full" : "order-1")}
        disabled={disabled}
      >
        <Field.Label className="sr-only">Message</Field.Label>
        <Field.Control
          ref={box}
          // The rows are for a browser that doesn't size a field by its content.
          render={<textarea rows={tall ? 3 : 1} enterKeyHint="send" aria-describedby={hint} />}
          value={text}
          placeholder={placeholder}
          onValueChange={(value) => write(String(value))}
          onKeyDown={key}
          {...(begun.length > 0 && {
            "aria-autocomplete": "list",
            "aria-controls": list,
            "aria-activedescendant": begun[chosen] && `${list}-${begun[chosen].name}`,
          })}
          className="field-sizing-content max-h-64 min-h-10 resize-none bg-transparent px-2.5 py-2 text-base text-fg outline-none placeholder:text-muted data-disabled:cursor-not-allowed data-disabled:text-muted"
        />
        <span id={hint} className="sr-only">
          Enter sends, Shift+Enter starts a new line
          {commands.length > 0 && ", a slash lists what this box can do"}
        </span>
      </Field.Root>
      {attach}
      <div className="order-2 ms-auto flex min-w-0 items-center gap-1">
        {options}
        <Button
          type="submit"
          data-send=""
          className="size-(--icon-button-size) shrink-0 p-0"
          disabled={disabled || !text.trim()}
          pending={pending}
        >
          <span className="sr-only">Send</span>
          <Icon icon={glyphs.arrowUp} className="size-(--icon-button-icon)" />
        </Button>
      </div>
      {unsent !== null && (
        <div className="order-last basis-full">
          <Unsent reason={unsent} />
        </div>
      )}
      {commands.length > 0 && (
        <p
          role="status"
          className={
            said === null ? "sr-only" : "order-last basis-full px-2.5 pb-1 text-muted text-xs"
          }
        >
          {said ??
            (begun.length > 0 && (begun.length === 1 ? "1 command" : `${begun.length} commands`))}
        </p>
      )}
    </form>
  );
  // Over the box and out of it: glass within glass would show the box's own colour, not the page's.
  return commands.length === 0 ? (
    form
  ) : (
    <div className="relative">
      {begun.length > 0 && (
        <CommandList
          id={list}
          commands={begun}
          chosen={chosen}
          onPress={(one) => (one.takes ? finish(one) : run(one, ""))}
        />
      )}
      {form}
    </div>
  );
}

/** The deferred tool that asks a form, whose answer is the form's values (lattice RFC-0005). */
export const ASK_FORM = "ask_form";

/** The deferred tool that asks questions with options, answered per question (artifactr ADR-0083). */
export const ASK_USER = "ask_user";

type Answer =
  | { approved: boolean }
  | { answer: string }
  | { answer: Values }
  | { answer: QuestionsAnswer };

/**
 * A form the agent asks through `ask_form`, its fields from the request's arguments, answered
 * once with its values. Once anyone has answered it, it says who, in place of its fields ("You",
 * or a name, as the thread names people), until its run ends; and if the reader's answer comes
 * after another's, it says it was answered already.
 */
function FormRequest({
  request,
  answeredBy,
  focus,
  onAnswer,
}: {
  request: ArtifactrV1.DeferredRequest;
  answeredBy: string | null | undefined;
  focus: boolean;
  onAnswer: (values: Values) => Sent;
}) {
  const asked = useMemo(() => readAskForm(request.args), [request.args]);
  const [late, setLate] = useState(false);
  // Off in the workspace, or refused as off by the server: the form stays, and can't be sent.
  const { off, refused: refusedAsOff } = useFormLock();
  async function answer(values: Values) {
    const settled = await onAnswer(values);
    const ended = settled.outcome === "refused" ? endedBy(settled.result?.rejection) : null;
    if (ended?.reason === "answered") {
      setLate(true);
    } else if (ended?.reason === "off") {
      refusedAsOff(ended.integration);
    }
    return settled;
  }
  const ended =
    late || answeredBy !== undefined ? (
      <Alert>
        {late ? "Already answered" : "Answered"}
        {answeredBy && `: ${answeredBy} ${late ? "answered it first" : "answered it"}`}.
      </Alert>
    ) : undefined;
  return (
    <div
      className={cn(
        card,
        "gap-3 phone:p-(--question-pad)",
        ended === undefined && off === null && ASKING,
      )}
    >
      <p className={cn(TYPE.note, "inline-flex items-center gap-1.5")}>
        <Icon icon={glyphs.bot} className="size-3.5" />
        The agent asks
      </p>
      {asked === null ? (
        <Alert tone="warn">
          This form can't be shown here: its fields aren't ones portalr can show.
        </Alert>
      ) : (
        <SchemaForm
          {...(asked.title !== "" && { title: asked.title })}
          schema={asked.schema}
          ui={asked.ui}
          onSubmit={answer}
          ended={ended}
          {...(off !== null && { locked: <FeatureOff integration={off} /> })}
          autoFocus={focus && answeredBy === undefined}
        />
      )}
    </div>
  );
}

/**
 * What a paused run waits on: a call to approve or deny, questions to answer (`ask_user`'s
 * options, or another tool's in a line), or a form to fill in. It takes the focus when it appears, unless `focus` says another should, and answers once,
 * with `answer_deferred`. A form, asked through `ask_form`, stays once it is answered, until its
 * run ends, and says by whom: `answeredBy`, or null where who isn't known.
 */
export function Request({
  request,
  onAnswer,
  answeredBy,
  focus = true,
  approval,
}: {
  request: ArtifactrV1.DeferredRequest;
  onAnswer: (answer: Answer) => Sent;
  answeredBy?: string | null;
  /** Take the focus as it appears: the newest of a run's forms does, and an answered one never. */
  focus?: boolean;
  /**
   * The link to the approval's own page, such as the router's, for a call lattice's enforcer
   * deferred, which names it (artifactr ADR-0101): drawn as the card's "Who may answer it", where
   * the page says who may, and by when (portalr ADR-0095).
   */
  approval?: ReactElement | undefined;
}) {
  switch (request.tool_name) {
    case ASK_FORM:
      return (
        <FormRequest
          request={request}
          answeredBy={answeredBy}
          focus={focus}
          onAnswer={(values) => onAnswer({ answer: values })}
        />
      );
    case ASK_USER:
      return (
        <Questions request={request} focus={focus} onAnswer={(answer) => onAnswer({ answer })} />
      );
    default:
      return (
        <Question
          request={request}
          focus={focus}
          onAnswer={onAnswer}
          {...(approval !== undefined && { approval })}
        />
      );
  }
}

/**
 * How many of what the agent had read the approval card lists: the approval's page has them all, and
 * Approve and Deny stay in the window (portalr ADR-0087, ADR-0100).
 */
const READ_ON_CARD = 3;

/** A call to approve or deny, or another tool's question to answer in a line. */
function Question({
  request,
  focus,
  onAnswer,
  approval,
}: {
  request: ArtifactrV1.DeferredRequest;
  focus: boolean;
  onAnswer: (answer: Answer) => Sent;
  approval?: ReactElement;
}) {
  const [answered, setAnswered] = useState(false);
  const { pending, unsent, send } = useSending();
  const first = useRef<HTMLButtonElement & HTMLInputElement>(null);
  useEffect(() => {
    if (focus) {
      first.current?.focus();
    }
  }, [focus]);
  async function answer(given: Answer) {
    setAnswered(await send(() => onAnswer(given)));
  }
  const closed = answered || pending;
  const readId = useId();
  if (request.kind === "approval") {
    const args = Object.keys(request.args ?? {}).length > 0;
    // A phone's thumb bar mirrors Approve (portalr ADR-0082) only where there is nothing to
    // review: an approval with a review, or with something the agent had read, is read before it
    // is given, never a press away on the bar.
    const read = request.read ?? [];
    const described = read.length > 0 ? readId : undefined;
    const plain = Object.keys(request.review ?? {}).length === 0 && read.length === 0;
    // About something hidden from who reads it: the server sent no more than the tool's name, and
    // refuses their approval, so only Deny is offered (artifactr ADR-0062).
    const withheld = request.withheld === true;
    return (
      <section
        className={cn(card, "gap-3 phone:p-(--question-pad)", ASKING)}
        aria-label={`Approve ${request.tool_name}?`}
      >
        {/* A head line, as a question's (portalr ADR-0085): what is asked, then what it does. */}
        <p className={TYPE.subsection}>
          Approve <code className="font-mono">{request.tool_name}</code>?
        </p>
        {/* What the agent had read comes first, and is the buttons' description: whoever lands on
            Approve is told it (portalr ADR-0100). */}
        <WhatItHadRead
          id={readId}
          read={read}
          limit={approval === undefined ? undefined : READ_ON_CARD}
        />
        {withheld && (
          <p>
            This is about something you don't have access to, so you can't approve it. Someone with
            access can. You may still deny it.
          </p>
        )}
        <Review review={request.review ?? {}} />
        {args && (
          <pre className="overflow-x-auto rounded-(--code-block-radius) border border-line bg-paper p-(--code-panel-pad) font-mono text-xs">
            {unhidden(JSON.stringify(request.args, null, 2))}
          </pre>
        )}
        {/* The approval's own page isn't there for someone it is withheld from (grantr ADR-0040). */}
        {approval && !withheld && (
          <ButtonLink size="sm" variant="ghost" render={approval} className="self-start">
            Who may answer it
          </ButtonLink>
        )}
        <span className="flex gap-2 sm:justify-end">
          {!withheld && (
            <Button
              ref={first}
              disabled={answered}
              pending={pending}
              onClick={() => void answer({ approved: true })}
              aria-describedby={described}
              {...(plain && { "data-thumb-action": "" })}
            >
              Approve
            </Button>
          )}
          <Button
            ref={withheld ? first : undefined}
            variant="secondary"
            disabled={answered}
            pending={pending}
            onClick={() => void answer({ approved: false })}
            aria-describedby={described}
          >
            Deny
          </Button>
        </span>
        <Unsent reason={unsent} />
      </section>
    );
  }
  const asked = request.args?.question;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void answer({ answer: String(new FormData(event.currentTarget).get("answer")) });
  }
  return (
    <form className={card} aria-label="The agent asks" onSubmit={submit}>
      <p>{typeof asked === "string" ? asked : `The agent asks, through ${request.tool_name}.`}</p>
      {/* Read-only once sent, not disabled: Enter in it doesn't drop the focus (portalr ADR-0079). */}
      <TextField label="Answer" name="answer" ref={first} readOnly={closed} required />
      <Button type="submit" disabled={answered} pending={pending}>
        Answer
      </Button>
      <Unsent reason={unsent} />
    </form>
  );
}

/**
 * What a connected app's call does, beside its arguments (artifactr ADR-0085): that it runs code,
 * fetches, or makes an edit that waits for a person, in the operator's own app, with their
 * privileges, and from where; the code itself, whole, to read and copy; what a scan found in it, which is advisory: the person reading is the
 * gate; and how many of the workspace's calls an hour this one is.
 */
function Review({ review }: { review: Record<string, unknown> }) {
  const { app, risk, runs, reaches, holds, hour, code, findings } = review;
  if (typeof app !== "string" || typeof runs !== "string") {
    return null;
  }
  const found = Array.isArray(findings) ? findings.filter((f) => typeof f === "string") : [];
  const lines = typeof code === "string" ? code.split("\n").length : 0;
  return (
    <div className="flex flex-col gap-2">
      <StatusBadge tone="retrying" className="self-start">
        {risk === "network"
          ? `Downloads from the internet into your ${app}`
          : risk === "edit"
            ? `Changes your ${app}, and can't be undone from here`
            : `Runs code in your ${app}`}
      </StatusBadge>
      <p>{runs}</p>
      {typeof reaches === "string" && <p>{`It reaches ${reaches}.`}</p>}
      {typeof holds === "string" && <p>{holds}</p>}
      {typeof hour === "string" && <p>{hour}</p>}
      {typeof code === "string" && (
        <>
          {lines > FOLDED_LINES && (
            <p>{`It is ${lines} lines long: show all of it, and read to the end.`}</p>
          )}
          <SourceView code={unhidden(code)} language="python" name="code" />
          {found.length > 0 ? (
            <div>
              <p>A quick scan found these. It can't find everything: read the code.</p>
              <ul className="list-disc ps-5">
                {found.map((finding) => (
                  <li key={finding}>{finding}</li>
                ))}
              </ul>
            </div>
          ) : (
            <p>A quick scan found nothing; it can't find everything.</p>
          )}
        </>
      )}
    </div>
  );
}

/** The artifact a proposal would change, if it names one: a new one's is chosen when accepted. */
export function proposedOn(proposal: Artifactr.Proposal): string | null {
  const { change } = proposal;
  return change !== null && "artifact_id" in change ? (change.artifact_id ?? null) : null;
}

/** What a change would do, in words. */
function describe(change: NonNullable<Artifactr.Proposal["change"]>): string {
  switch (change.type) {
    case "create_artifact":
      return `Create ${/^[aeiou]/i.test(kindIn(change.kind)) ? "an" : "a"} ${kindIn(change.kind)}${change.artifact_id ? `, ${change.artifact_id}` : ""}`;
    case "edit_artifact":
      return change.summary ?? `Edit ${change.artifact_id}`;
    case "archive_artifact":
      return `Archive ${change.artifact_id}`;
    default:
      return change satisfies never;
  }
}

/** What a proposal would do, in a few words: the title of its card and of its line. */
export function proposalTitle(proposal: Artifactr.Proposal): string {
  return proposal.change ? describe(proposal.change) : "A change";
}

/**
 * A proposed change, with accept and reject while it is open, and what its caller adds. Where its
 * caller knows it can't be accepted, such as one made against a version of a file since replaced,
 * Accept is disabled and the reason is said beside it; it can still be rejected.
 */
export function ProposalCard({
  proposal,
  onRespond,
  blocked = null,
  id,
  children,
}: {
  proposal: Artifactr.Proposal;
  /** Its id in the page, to link to: focused when followed, and shown so. */
  id?: string | undefined;
  onRespond?: (decision: "accept" | "reject") => Sent;
  /** Why it can't be accepted, or null where it can. */
  blocked?: string | null;
  /** More about it, such as a link to the artifact it would change. */
  children?: ReactNode;
}) {
  const what = proposalTitle(proposal);
  const { pending, unsent, send } = useSending();
  const why = useId();
  return (
    <section
      id={id}
      tabIndex={id === undefined ? undefined : -1}
      className={cn(card, "focus:outline-(length:--focus-width) focus:outline-focus")}
      aria-label={`Proposal: ${what}`}
    >
      <p className="font-semibold">{what}</p>
      {proposal.rationale && <p className="text-muted">{proposal.rationale}</p>}
      {children}
      {proposal.status === "open" && blocked !== null && (
        <p id={why} className="text-muted text-sm">
          {blocked}
        </p>
      )}
      {proposal.status === "open" ? (
        onRespond && (
          <span className="flex gap-2">
            <Button
              disabled={blocked !== null}
              focusableWhenDisabled={blocked !== null}
              pending={pending}
              aria-describedby={blocked === null ? undefined : why}
              onClick={() => send(() => onRespond("accept"))}
            >
              Accept
            </Button>
            <Button
              variant="secondary"
              pending={pending}
              onClick={() => send(() => onRespond("reject"))}
            >
              Reject
            </Button>
          </span>
        )
      ) : (
        <StatusBadge
          tone={proposal.status === "accept" ? "done" : "stopped"}
          className="self-start"
        >
          {proposal.status === "accept" ? "Accepted" : "Rejected"}
        </StatusBadge>
      )}
      <Unsent reason={unsent} />
    </section>
  );
}

/** How a run is going, in words and a shape: one wording wherever a run is shown. */
const RUN_STATUS: Record<Artifactr.Run["status"], readonly [Tone, string]> = {
  running: ["working", "Working"],
  paused: ["waiting", "Waiting for you"],
  completed: ["done", "Done"],
  failed: ["failed", "Failed"],
  stopped: ["stopped", "Stopped"],
};

/**
 * How long since `from`, once the run has said when it started: "1:05" under an hour, "2:03:40"
 * under a day, "3 d 2 h" past it; nothing for a moment that can't be read.
 */
function elapsed(from: string | undefined, now: Date): string | null {
  const started = from === undefined ? Number.NaN : new Date(from).getTime();
  if (Number.isNaN(started)) {
    return null;
  }
  const seconds = Math.max(0, Math.floor((now.getTime() - started) / 1000));
  const two = (n: number) => String(n).padStart(2, "0");
  if (seconds >= 86_400) {
    return `${Math.floor(seconds / 86_400)} d ${Math.floor((seconds % 86_400) / 3600)} h`;
  }
  if (seconds >= 3600) {
    return `${Math.floor(seconds / 3600)}:${two(Math.floor((seconds % 3600) / 60))}:${two(seconds % 60)}`;
  }
  return `${Math.floor(seconds / 60)}:${two(seconds % 60)}`;
}

/**
 * A turn at work: a dot that breathes, slowly, and, where motion is reduced, stands still. A shape
 * and the word beside it, never colour alone.
 */
function Working({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-2 font-medium text-sm">
      <span
        aria-hidden="true"
        className="size-2 rounded-full bg-accent [animation-play-state:var(--motion-loop)] motion-safe:animate-pulse forced-color-adjust-none forced-colors:bg-system-text"
      />
      {children}
    </span>
  );
}

/**
 * The strip over a turn under way (portalr ADR-0080, ADR-0092): how it is going, what it is doing
 * and for how long (portalr ADR-0083), and what can be done about it, in one line, with its
 * tokens in a quiet one beneath: Stop while it works, where the reader may; and the way to its
 * question while it waits. One status announces how it goes and, once the add-on that words it has
 * loaded, what it does, as that changes; the clock, the idle count and the tokens are never
 * announced; how the turn ended, the log says: its reply, its failure's notice, or that it was
 * stopped. It is the thread's one sign that the agent works.
 */
export function RunStrip({
  run,
  onStop,
  onQuestion,
  now,
  history,
}: {
  run: Artifactr.Run;
  /** Stop it, where the reader may; none hides Stop. */
  onStop?: () => Sent;
  /** Go to the question it waits on; none hides the way. */
  onQuestion?: () => void;
  /** The moment the elapsed time is counted to, pinned by a test; the strip's own clock otherwise. */
  now?: Date;
  /** The characters of the thread's history the turn was sent, for the estimate; null if unknown. */
  history?: number | null;
}) {
  const active = run.status === "running" || run.status === "paused";
  const [tick, setTick] = useState(() => new Date());
  useEffect(() => {
    if (!active || now !== undefined) {
      return;
    }
    const timer = setInterval(() => setTick(new Date()), 1000);
    return () => clearInterval(timer);
  }, [active, now]);
  const at = now ?? tick;
  const since = elapsed(run.startedAt, at);
  const [tone, status] = RUN_STATUS[run.status];
  const working = run.status === "running";
  // An add-on that failed to load, as offline, is tried again as the next run starts.
  const addon = useRetrying(loadStreaming, working, run.id);
  return (
    // `min-w-0`: a fieldset is otherwise never narrower than its content, as at 200% text.
    <fieldset
      aria-label="This turn"
      // While it waits, the request under it is the surface; the strip is a quiet line above it.
      // It fades in, and so do the words that say what it does, as they change.
      className={cn(
        "m-0 flex min-w-0 flex-col gap-0.5 rounded-(--card-radius) as-card px-3 py-1 transition-opacity duration-(--dialog-duration) starting:opacity-0 motion-reduce:transition-none",
        run.status === "paused" && "border-transparent bg-transparent",
      )}
    >
      <span className="flex min-h-9 flex-wrap items-center gap-2 phone:min-h-11">
        {working ? <Working>{status}</Working> : <StatusBadge tone={tone}>{status}</StatusBadge>}
        {/* One status, kept through the add-on's loading, so what it says changes in place. */}
        <span role="status" className="sr-only">
          {working && addon ? <addon.Said run={run} status={status} now={at} /> : status}
        </span>
        {/* What it does, however long, gives way to the clock and the buttons; new words, as the phase
            changes, are a new box, which fades in. */}
        {working && addon && (
          <span
            key={run.live.phase}
            className={`${TYPE.note} min-w-0 flex-1 truncate transition-opacity duration-(--dialog-duration) starting:opacity-0 motion-reduce:transition-none`}
          >
            <addon.Phase run={run} now={at} />
          </span>
        )}
        {active && since !== null && (
          // Its width kept as the digits tick, and a minute's carry, from 9:59 to 10:00; the digits
          // tabular, the colon its own width (as `Num` sets them), so it reads "2:52", not "2 : 52".
          <span className={`${TYPE.note} ms-auto min-w-9 shrink-0 text-end`}>
            {run.status === "paused" ? "waiting " : <span className="sr-only">for </span>}
            {since.split(":").map((part, at) => (
              <span key={at}>
                {at > 0 && ":"}
                <span className="tabular-nums">{part}</span>
              </span>
            ))}
          </span>
        )}
        {run.status === "paused" && onQuestion && (
          <Button variant="secondary" size="sm" onClick={onQuestion}>
            Go to the question
          </Button>
        )}
        {working && onStop && <CommandButton onSend={onStop}>Stop</CommandButton>}
      </span>
      {/* Its counts, in one line that is cut where it is long, never wrapped (portalr ADR-0092). */}
      {working && addon && (
        <span className={`${TYPE.note} pb-1`}>
          <addon.Tokens run={run} history={history ?? null} />
        </span>
      )}
    </fieldset>
  );
}

/**
 * Whether the agent asks before it changes something (portalr ADR-0080, ADR-0106): it proposes its
 * changes for someone to accept, or makes them itself; a radio group, with what the choice means
 * under it, switched where the reader may.
 */
export function ModeSwitch({
  mode,
  onChange,
  disabled = false,
}: {
  mode: Artifactr.Thread["mode"];
  /** Change it; without one it is shown as it is, and not to be changed. */
  onChange?: ((mode: Artifactr.Thread["mode"]) => Sent) | undefined;
  disabled?: boolean;
}) {
  const { pending, unsent, send } = useSending();
  return (
    <div className="flex flex-col gap-1">
      <SegmentedFilter
        showLabel
        fill
        label={<span className={TYPE.labelQuiet}>Before it changes something</span>}
        hint={MEANS[mode]}
        value={mode}
        disabled={disabled || pending || !onChange}
        segments={MODES}
        onValueChange={(chosen) => onChange && void send(() => onChange(chosen))}
      />
      <Unsent reason={unsent} />
    </div>
  );
}

const MODES: readonly Segment<Artifactr.Thread["mode"]>[] = [
  { value: "suggest", label: "Ask me" },
  { value: "edit", label: "Go ahead" },
];

/** What each mode means, in a line. */
const MEANS: Readonly<Record<Artifactr.Thread["mode"], string>> = {
  suggest: "It proposes its changes, for someone to accept.",
  edit: "It makes its changes itself, unless review is required.",
};

/**
 * How a run is going, announced as it changes. A turn stopped at its limit of requests says so,
 * not "Stopped", which a person's stop is (artifactr ADR-0119).
 */
export function RunStatus({
  status,
  limited = false,
}: {
  status: Artifactr.Run["status"];
  /** Whether it stopped at its limit of requests (the run's reason is `turn_requests`). */
  limited?: boolean;
}) {
  const [tone, words] =
    status === "stopped" && limited
      ? (["stopped", "Reached its limit"] as const)
      : RUN_STATUS[status];
  return (
    <StatusBadge tone={tone} live className="self-start">
      {words}
    </StatusBadge>
  );
}
