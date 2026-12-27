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
  Reading,
  retry,
  TextField,
  useLoaded,
} from "@portalr/ui";
import { useRef, useState } from "react";
import type { Compacting } from "./chat-standing";
import type { Entry } from "./thread-log";

const loadSearch = () => import("./on-demand/search-chat");

/** The kit's parts the search draws with: imported there, they would be a chunk every page names. */
const PARTS = { Button, Dialog, FailureAlert, Reading, TextField, callWords };

/** Where a search sent the reader: the place's `seq`, the part's id, and which visit it is. */
interface Visit {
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

/** The most characters a search takes, as artifactr holds it; the part's field takes as many. */
const LONGEST = 500;

/**
 * What has the focus now, for it to go back to when the search closes: the menu's button for what
 * was chosen in a menu, and the message box if nothing has it.
 */
function focusedNow(): HTMLElement | null {
  const focus = document.activeElement;
  const menu = focus?.closest('[role="menu"]')?.getAttribute("aria-labelledby");
  const there = menu ? document.getElementById(menu) : focus;
  return there instanceof HTMLElement && there !== document.body
    ? there
    : document.querySelector<HTMLElement>('textarea[placeholder="Message"]');
}

/** A chat's search: whether it is open, the words in it, and the visit its results sent the reader on. */
export function useChatSearch(thread: string) {
  const [held, hold] = useState<Held>(NOTHING);
  const now = held.thread === thread ? held : { ...NOTHING, thread };
  const change = (next: Partial<Held>) => hold({ ...now, ...next });
  const from = useRef<HTMLElement | null>(null);
  return {
    ...now,
    /** Where the focus goes when it closes: what had it when it opened. */
    from,
    /** Open it, with these words if there are any: what was typed stays otherwise. */
    show: (typed?: string) => {
      from.current = focusedNow();
      change({
        open: true,
        back: false,
        returning: false,
        ...(typed !== undefined && { typed: typed.slice(0, LONGEST) }),
      });
    },
    /** Open it again at the result last gone to, which is where the focus starts. */
    returnTo: () => {
      from.current = focusedNow();
      change({ open: true, back: false, returning: true });
    },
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
    // By the key it types or, on a layout where that isn't an F, by the place of the F.
    (event.key.toLowerCase() === "f" || event.code === "KeyF") &&
    document.querySelector('[role="dialog"], [role="alertdialog"], [role="menu"]') === null
  );
}

/** Where the chat's search is as the page has it: nothing of it is loaded until it is opened. */
export type ChatSearch = ReturnType<typeof useChatSearch>;

/**
 * The search's dialog, and the way back to it once a result was gone to, which are one part that
 * loads when either is wanted: the first page holds this and what the page keeps of the search.
 */
export function SearchChat({
  search,
  tenant,
  workspace,
  thread,
  log,
  compacting,
  allowed,
  onDenied,
}: {
  search: ChatSearch;
  tenant: string;
  workspace: string;
  thread: string;
  log: readonly Entry[];
  compacting: Compacting | null;
  /** Whether grantr says the reader may read what was said. */
  allowed: boolean;
  onDenied: () => void;
}) {
  const { module: host, failed, error } = useLoaded(loadSearch, search.open || search.back);
  if (failed) {
    return (
      <Dialog
        open={search.open}
        onOpenChange={(next) => (next ? search.show() : search.hide())}
        title="Search this chat"
        finalFocus={search.from}
      >
        <div className="flex flex-col items-start gap-2">
          <FailureAlert error={error} />
          <Button variant="secondary" size="sm" onClick={() => retry(loadSearch)}>
            Try again
          </Button>
        </div>
      </Dialog>
    );
  }
  return (
    host && (
      <host.SearchHost
        {...{ search, tenant, workspace, thread, log, compacting, allowed, onDenied }}
        parts={PARTS}
      />
    )
  );
}
