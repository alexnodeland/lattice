/**
 * Searching what was said in a chat (portalr ADR-0120): a dialog, a sheet on a phone, opened by the
 * chat's menu, by Ctrl+Shift+F, or by `/search` in the message box. Its words, and the part that
 * draws them, are loaded the first time it is opened, so the first page's bytes hold only this
 * shell. Choosing a result closes it and takes the reader to where that was said, which opens what
 * holds it; the way back to the results, where they were, stays beside the chat until it is used.
 */

import {
  Button,
  callWords,
  Dialog,
  FailureAlert,
  Minute,
  Reading,
  retry,
  TextField,
  useLoaded,
} from "@portalr/ui";
import { type RefObject, useCallback, useEffect, useState } from "react";
import type { Compacting } from "./chat-standing";
import type { Where } from "./on-demand/search-chat";

const loadSearch = () => import("./on-demand/search-chat");

/** The kit's parts the search draws with: imported there, they would be a chunk every page names. */
const PARTS = { Button, FailureAlert, Minute, Reading, TextField, callWords };

/** How long what a search took the reader to is marked. */
const MARKED = 2500;

/** Where a search sent the reader: the place's `seq`, the part's id, and which visit it is. */
export interface Visit {
  readonly seq: number;
  readonly id: string;
  readonly nonce: number;
}

/** What a chat's search holds between its openings, for the chat it was opened in alone. */
interface Held {
  readonly thread: string;
  readonly open: boolean;
  readonly typed: string;
  /** The last result gone to, while the way back to it is offered. */
  readonly visit: Visit | null;
  /** Whether the way back to it is offered. */
  readonly back: boolean;
  /** Whether it is open to go back to that result, whose row then has the focus. */
  readonly returning: boolean;
}

const NOTHING: Held = {
  thread: "",
  open: false,
  typed: "",
  visit: null,
  back: false,
  returning: false,
};

/** A chat's search: whether it is open, the words in it, and the visit its results sent the reader on. */
export function useChatSearch(thread: string) {
  const [held, hold] = useState<Held>(NOTHING);
  const now = held.thread === thread ? held : { ...NOTHING, thread };
  const change = (next: Partial<Held>) => hold({ ...now, ...next });
  return {
    ...now,
    /** Open it, with these words if there are any: what was typed stays otherwise. */
    show: (typed?: string) =>
      change({
        open: true,
        back: false,
        returning: false,
        ...(typed !== undefined && { typed }),
      }),
    /** Open it again at the result last gone to, which is where the focus starts. */
    returnTo: () => change({ open: true, back: false, returning: true }),
    hide: () => change({ open: false }),
    type: (typed: string) => change({ typed }),
    /** Take the reader to a result: it closes, and the way back to it is offered. */
    visitTo: (seq: number, id: string) =>
      change({ open: false, back: true, visit: { seq, id, nonce: (now.visit?.nonce ?? 0) + 1 } }),
    /** The way back is used, or isn't wanted. */
    dismiss: () => change({ back: false }),
  };
}

/** Whether a key opens the search: Ctrl+Shift+F, which is no browser's own, outside any dialog. */
export function opensSearch(event: KeyboardEvent): boolean {
  return (
    !(event.defaultPrevented || event.isComposing) &&
    event.ctrlKey &&
    event.shiftKey &&
    !(event.metaKey || event.altKey) &&
    event.key.toLowerCase() === "f" &&
    document.querySelector('[role="dialog"], [role="alertdialog"], [role="menu"]') === null
  );
}

/**
 * Takes the reader to a visit once what holds it is drawn and the dialog has closed: scrolls to it,
 * focuses it for a screen reader, and marks it for a moment.
 */
export function useGoing(visit: Visit | null) {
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

export function SearchChat({
  search,
  tenant,
  workspace,
  thread,
  where,
  compacting,
  onDenied,
  finalFocus,
}: {
  search: ReturnType<typeof useChatSearch>;
  tenant: string;
  workspace: string;
  thread: string;
  where: Where;
  compacting: Compacting | null;
  onDenied: () => void;
  /** Where the focus goes back to when it closes without taking the reader to a result. */
  finalFocus?: RefObject<HTMLElement | null>;
}) {
  const { module: found, failed, error } = useLoaded(loadSearch, search.open);
  const denied = useCallback(onDenied, [onDenied]);
  return (
    <Dialog
      open={search.open}
      onOpenChange={(next) => (next ? search.show() : search.hide())}
      title="Search this chat"
      {...(finalFocus && { finalFocus })}
    >
      {failed ? (
        <div className="flex flex-col items-start gap-2">
          <FailureAlert error={error} />
          <Button variant="secondary" size="sm" onClick={() => retry(loadSearch)}>
            Try again
          </Button>
        </div>
      ) : (
        found && (
          <found.ChatSearch
            {...{ tenant, workspace, thread, where, compacting }}
            typed={search.typed}
            onTyped={search.type}
            onGo={(hit, id) => search.visitTo(hit.seq, id)}
            onDenied={denied}
            back={search.returning ? (search.visit?.seq ?? null) : null}
            parts={PARTS}
          />
        )
      )}
    </Dialog>
  );
}
