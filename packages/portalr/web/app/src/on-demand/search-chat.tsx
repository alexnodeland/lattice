/**
 * What searching a chat shows (portalr ADR-0120; artifactr ADR-0121), loaded the first time the
 * search is opened: one field, and under it what was said that has all its words, best first, each
 * with who said it, when, what kind of thing it was and an extract with the words marked. It
 * searches as the words are typed, after a short pause, and only ever shows the answer to the words
 * that are there. What was said is anyone's, and a model's: the extract is drawn as text, never as
 * Markdown or a link. It imports nothing of the kit, whose parts the dialog hands it.
 */

import { type ArtifactrV1, useMe, usePeople } from "@portalr/client";
import type { Button, callWords, Dialog, FailureAlert, Reading, TextField } from "@portalr/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useRouteContext } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { author, unnamedPeople } from "../author";
import type { Compacting } from "../chat-standing";
import type { ChatSearch as Held } from "../search-chat";
import { type Entry, type Found, placeOf } from "../thread-log";

/** What the search reads, a page at a time. */
function useFound(tenant: string, workspace: string, thread: string, words: string) {
  const { queries } = useRouteContext({ from: "/_signed" });
  return useInfiniteQuery({
    ...queries.artifactr.search(tenant, workspace, thread, words),
    enabled: words !== "",
  });
}

type Hit = NonNullable<ReturnType<typeof useFound>["data"]>["pages"][number]["hits"][number];

/** Who said it, as the chat names people: the server's own words for the same actor. */
const whoOf = (hit: Hit) => hit.actor as ArtifactrV1.Actor;

/** How long after the last key the words are searched for. */
export const PAUSE = 300;

/** The most characters a search takes, as the server holds it. */
export const LONGEST = 500;

/** Paired emphasis (`*a*`, `**a**`, `_a_`, `__a__`) and code (`` `a` ``), opener and closer. */
const PAIRED =
  /(?<![\w*])(\*{1,3})(?=\S)([\s\S]+?)(?<=\S)\1(?!\*)|(?<![\w_])(_{1,3})(?=\S)([\s\S]+?)(?<=\S)\3(?![\w_])|(`+)([\s\S]+?)\5/gu;

/** A heading's marks at the start of a line. */
const HEADING = /^#{1,6}[ \t]+/gmu;

/**
 * Which UTF-16 units of an extract are Markdown's marks and not words: a heading's `#`s, and the
 * marks of emphasis and code that come in pairs, however nested. A mark with no pair (`2 ** 3`, a
 * lone `*`, one the extract's end cut off) is text, and stays. The text is still drawn as text.
 */
function marksOf(text: string): readonly boolean[] {
  const marks = text.split("").map(() => false);
  for (const heading of text.matchAll(HEADING)) {
    marks.fill(true, heading.index, heading.index + heading[0].length);
  }
  const within = (from: number, to: number) => {
    for (const pair of text.slice(from, to).matchAll(PAIRED)) {
      const open = pair[1] ?? pair[3] ?? pair[5] ?? "";
      const inner = pair[2] ?? pair[4] ?? pair[6] ?? "";
      const at = from + pair.index;
      marks.fill(true, at, at + open.length);
      marks.fill(true, at + open.length + inner.length, at + 2 * open.length + inner.length);
      // Code holds its marks as text; the rest is read again for pairs inside it.
      if (pair[5] === undefined) {
        within(at + open.length, at + open.length + inner.length);
      }
    }
  };
  within(0, text.length);
  return marks;
}

/**
 * An extract in pieces, each said to be a match or not, without Markdown's marks of emphasis, code
 * and headings. The server counts code points, as Python does, and a string here counts UTF-16
 * units: an emoji is one and two. A span that isn't within the extract, or runs backwards, is left
 * out; one that overlaps another is joined to it. What is marked stays where it is in the words
 * when marks around them are left out.
 */
export function piecesOf(
  source: string,
  matches: readonly (readonly number[])[],
): readonly { readonly text: string; readonly found: boolean }[] {
  const marks = marksOf(source);
  // Where each unit of the source is in what is left of it.
  const left: number[] = [];
  let kept = 0;
  for (const mark of marks) {
    left.push(kept);
    kept += mark ? 0 : 1;
  }
  left.push(kept);
  const extract = source
    .split("")
    .filter((_, at) => !marks[at])
    .join("");
  // Where each code point starts, and then where the extract ends.
  const starts: number[] = [];
  let unit = 0;
  for (const point of source) {
    starts.push(left[unit] ?? kept);
    unit += point.length;
  }
  starts.push(kept);
  const last = starts.length - 1;
  const spans = matches
    .map(([from = -1, to = -1]) => [from, to] as const)
    .filter(
      ([from, to]) => Number.isInteger(from) && Number.isInteger(to) && 0 <= from && from < to,
    )
    .map(
      ([from, to]) => [starts[Math.min(from, last)] ?? 0, starts[Math.min(to, last)] ?? 0] as const,
    )
    .sort((a, b) => a[0] - b[0]);
  const pieces: { text: string; found: boolean }[] = [];
  let at = 0;
  for (const [from, to] of spans) {
    const begin = Math.max(from, at);
    if (to > begin) {
      if (begin > at) {
        pieces.push({ text: extract.slice(at, begin), found: false });
      }
      const before = pieces.at(-1);
      if (before?.found) {
        // Joined to the one it overlaps or touches.
        before.text += extract.slice(begin, to);
      } else {
        pieces.push({ text: extract.slice(begin, to), found: true });
      }
      at = to;
    }
  }
  return at < extract.length ? [...pieces, { text: extract.slice(at), found: false }] : pieces;
}

/** What kind of thing a hit is, in words, if it isn't a message; a result by the tool that returned it. */
function kindOf(hit: Hit, words: typeof callWords): string | null {
  switch (hit.kind) {
    case "message":
      return null;
    case "notice":
      return "Notice";
    case "answer":
      return "Answer";
    default:
      return hit.tool ? `Result · ${words(hit.tool)}` : "Result";
  }
}

/** Where a hit is drawn, if it is: the chat's to say. */
type Where = (hit: Found) => ReturnType<typeof placeOf>;

/** How long what a search took the reader to is marked. */
const MARKED = 2500;

/**
 * Takes the reader to a visit once what holds it is drawn and the dialog has closed: scrolls to it,
 * focuses it for a screen reader, and marks it for a moment.
 */
function useGoing(visit: Held["visit"]) {
  useEffect(() => {
    if (visit === null) {
      return;
    }
    let frame = 0;
    let unmark: ReturnType<typeof setTimeout> | undefined;
    let part: HTMLElement | null = null;
    let tries = 0;
    const look = () => {
      part = document.getElementById(visit.id);
      // The dialog gives the focus back as it closes: only after that is the part's to take.
      if (part !== null && document.querySelector('[role="dialog"]') === null) {
        part.scrollIntoView({
          block: "center",
          behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        });
        part.focus({ preventScroll: true });
        part.dataset.found = "";
        unmark = setTimeout(() => part && delete part.dataset.found, MARKED);
      } else if (tries++ < 120) {
        frame = requestAnimationFrame(look);
      }
    };
    frame = requestAnimationFrame(look);
    return () => {
      cancelAnimationFrame(frame);
      clearTimeout(unmark);
      if (part) {
        delete part.dataset.found;
      }
    };
  }, [visit]);
}

/** The dialog, and the way back to it once a result was gone to. */
export function SearchHost({
  search,
  tenant,
  workspace,
  thread,
  log,
  compacting,
  onDenied,
  parts,
}: {
  search: Held;
  tenant: string;
  workspace: string;
  thread: string;
  log: readonly Entry[];
  compacting: Compacting | null;
  onDenied: () => void;
  parts: SearchParts & { readonly Dialog: typeof Dialog };
}) {
  useGoing(search.visit);
  return (
    <>
      {search.back && (
        <div className="pointer-events-none sticky top-16 z-10 -mb-3 flex justify-center">
          <parts.Button
            variant="secondary"
            size="sm"
            className="as-afloat pointer-events-auto"
            onClick={search.returnTo}
          >
            Back to the search
          </parts.Button>
        </div>
      )}
      <parts.Dialog
        open={search.open}
        onOpenChange={(next) => (next ? search.show() : search.hide())}
        title="Search this chat"
      >
        <ChatSearch
          {...{ tenant, workspace, thread, compacting, parts, onDenied }}
          where={(hit) => placeOf(log, hit)}
          typed={search.typed}
          onTyped={search.type}
          onGo={(hit, id) => search.visitTo(hit.seq, id)}
          back={search.returning ? (search.visit?.seq ?? null) : null}
        />
      </parts.Dialog>
    </>
  );
}

interface SearchParts {
  readonly Button: typeof Button;
  readonly FailureAlert: typeof FailureAlert;
  readonly Reading: typeof Reading;
  readonly TextField: typeof TextField;
  readonly callWords: typeof callWords;
}

function ChatSearch({
  tenant,
  workspace,
  thread,
  typed,
  onTyped,
  where,
  onGo,
  onDenied,
  compacting,
  back,
  parts,
}: {
  tenant: string;
  workspace: string;
  thread: string;
  /** The words as typed, kept by the chat, so that a visit to a result and back finds them. */
  typed: string;
  onTyped: (typed: string) => void;
  where: Where;
  /** Go to what was found, where the chat draws it. */
  onGo: (hit: Found, id: string) => void;
  /** The server says the reader may no longer read the chat: it asks what they may do again. */
  onDenied: () => void;
  /** Whether the chat is being compacted as someone here asked. */
  compacting: Compacting | null;
  /** The `seq` of the result last gone to: the focus goes back to it. */
  back: number | null;
  parts: SearchParts;
}) {
  const { queries, config, user } = useRouteContext({ from: "/_signed" });
  const me = useMe(queries, user, tenant);
  const words = useSettled(typed.trim());
  const search = useFound(tenant, workspace, thread, words);
  const hits = search.data?.pages.flatMap((page) => page.hits) ?? [];
  const names = usePeople(
    queries,
    config.people,
    tenant,
    unnamedPeople(
      hits.map((hit) => ({ actor: whoOf(hit) })),
      me,
    ),
  );
  const status = (search.error as { status?: number } | null)?.status;
  const denied = search.isError && (status === 401 || status === 403);
  useEffect(() => {
    if (denied) {
      onDenied();
    }
  }, [denied, onDenied]);
  // A hit that the chat doesn't draw says so where it is chosen, and the dialog stays.
  const [nowhere, setNowhere] = useState<number | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const rows = () => [...(list.current?.querySelectorAll<HTMLElement>("button[data-hit]") ?? [])];
  // Back from a result, the focus is on it; otherwise in the field.
  useEffect(() => {
    if (back !== null) {
      const row = rows().find((each) => each.dataset.hit === String(back));
      row?.focus();
      row?.scrollIntoView({ block: "center" });
    }
  }, [back, hits.length]);
  const frame = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = frame.current;
    box?.addEventListener("keydown", move);
    return () => box?.removeEventListener("keydown", move);
  });
  function move(event: globalThis.KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step === undefined) {
      return;
    }
    const all = rows();
    const at = all.indexOf(document.activeElement as HTMLElement);
    if (at === -1 && step === -1) {
      return;
    }
    event.preventDefault();
    const next = at + step;
    (all[next] ?? (next < 0 ? field.current : undefined))?.focus();
  }
  const choose = (hit: Hit) => {
    const place = where(hit);
    if (place === null) {
      setNowhere(hit.seq);
    } else {
      setNowhere(null);
      onGo(hit, place.id);
    }
  };
  const wrong = search.error !== null && !denied;
  return (
    // The arrows move among the rows, each a button that Tab reaches too.
    <div ref={frame} className="flex flex-col gap-3">
      <parts.TextField
        ref={field}
        label={<span className="sr-only">Search this chat</span>}
        type="search"
        value={typed}
        maxLength={LONGEST}
        autoComplete="off"
        autoFocus={back === null}
        placeholder="Words that were said"
        className="max-w-none"
        onChange={(event) => {
          setNowhere(null);
          onTyped(event.currentTarget.value);
        }}
      />
      {compacting === "doing" && (
        <p role="status" className="text-muted text-sm">
          This chat is being compacted. Everything said in it can still be searched.
        </p>
      )}
      {typed.trim() === "" ? (
        <p className="text-muted text-sm">
          Searches everything said in this chat, including what its summaries left out.
        </p>
      ) : denied ? (
        <p role="alert" className="text-sm">
          You can't read this chat any more, so it can't be searched.
        </p>
      ) : search.fetchStatus === "paused" ? (
        <p role="status" className="text-sm">
          You're offline. The search will go on when you're back.
        </p>
      ) : wrong ? (
        <div className="flex flex-col items-start gap-2">
          <parts.FailureAlert error={search.error} lead="The search didn't work." />
          <parts.Button variant="secondary" size="sm" onClick={() => void search.refetch()}>
            Try again
          </parts.Button>
        </div>
      ) : words !== typed.trim() || search.isPending ? (
        <parts.Reading>Searching…</parts.Reading>
      ) : hits.length === 0 ? (
        <p role="status" className="text-muted text-sm">
          Nothing found for "{words}". Every word has to be in it; the last may be a beginning.
        </p>
      ) : (
        <>
          <p role="status" className="sr-only">
            {hits.length} found{search.hasNextPage ? ", with more to show" : ""}
          </p>
          {nowhere !== null && (
            <p role="status" className="text-sm">
              That isn't shown in the chat, so there is nowhere to go to.
            </p>
          )}
          <ul ref={list} aria-label="What was found" className="flex flex-col gap-1.5">
            {hits.map((hit) => (
              <li key={hit.seq} className="flex flex-col">
                <parts.Button
                  variant="ghost"
                  data-hit={hit.seq}
                  onClick={() => choose(hit)}
                  className="h-auto w-full flex-col items-start justify-start gap-1 whitespace-normal rounded-(--radius-4) px-3 py-2 text-start font-normal"
                >
                  <span className="flex flex-wrap items-center gap-x-1.5 text-muted text-xs">
                    <span className="font-semibold text-fg">{author(whoOf(hit), me, names)}</span>
                    <span aria-hidden="true">·</span>
                    <When at={hit.ts} />
                    {kindOf(hit, parts.callWords) !== null && (
                      <>
                        <span aria-hidden="true">·</span>
                        <span className="whitespace-nowrap">{kindOf(hit, parts.callWords)}</span>
                      </>
                    )}
                  </span>
                  <span className="whitespace-pre-wrap break-words text-fg text-sm">
                    {piecesOf(hit.extract, hit.matches).map(({ text, found }, at) =>
                      found ? (
                        <mark
                          key={`${at}:${text}`}
                          className="rounded-(--radius-2) bg-wash px-0.5 font-semibold text-fg underline decoration-2 decoration-accent underline-offset-3"
                        >
                          {text}
                        </mark>
                      ) : (
                        <span key={`${at}:${text}`}>{text}</span>
                      ),
                    )}
                  </span>
                  <Aside hit={hit} where={where} />
                </parts.Button>
              </li>
            ))}
          </ul>
          {search.isFetchNextPageError && (
            <parts.FailureAlert error={search.error} lead="More couldn't be read." />
          )}
          {search.hasNextPage && (
            <parts.Button
              variant="secondary"
              size="sm"
              className="self-start"
              pending={search.isFetchingNextPage}
              onClick={() => void search.fetchNextPage()}
            >
              Show more
            </parts.Button>
          )}
        </>
      )}
    </div>
  );
}

/**
 * When it was said, as the chat gives times: the time alone if it was today, the date before that.
 * The whole moment is the title for a pointer, and the words for a screen reader.
 */
function When({ at }: { at: string }) {
  const moment = new Date(at);
  const today = moment.toDateString() === new Date().toDateString();
  const whole = moment.toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" });
  return (
    <time dateTime={at} title={whole}>
      <span aria-hidden="true">
        {today
          ? moment.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
          : moment.toLocaleDateString(undefined, { dateStyle: "medium" })}
      </span>
      <span className="sr-only">{whole}</span>
    </time>
  );
}

/** What a hit has to say of where it is, if not simply "in the chat". */
function Aside({ hit, where }: { hit: Hit; where: Where }) {
  const place = where(hit);
  const words =
    place === null
      ? "This isn't shown in the chat."
      : place.past
        ? "The chat keeps only the start of this result. What was found is past it."
        : null;
  return words && <span className="text-muted text-xs">{words}</span>;
}

/** `typed` once it has stood still for a moment; the first words at once. */
function useSettled(typed: string): string {
  const [settled, setSettled] = useState(typed);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(typed), PAUSE);
    return () => clearTimeout(timer);
  }, [typed]);
  return settled;
}
