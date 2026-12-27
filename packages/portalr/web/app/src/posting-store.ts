/**
 * The messages being posted to a workspace's chats, kept above the pages of its chats so that one
 * outlives its page: leaving a chat for the list and coming back draws what is on its way, or is
 * not known to have been posted, and a reload keeps the ones whose outcome is unknown, in the
 * tab's storage, until it is.
 */

import type { Artifactr } from "@portalr/client";

/** A message the reader sent, by the id it was sent with, as its chat will have it. */
export interface Posting {
  readonly id: string;
  /** The chat it is for: a message that failed in one chat is not shown in another, or sent to it. */
  readonly thread: string;
  readonly content: string;
  /** The command it is posted by, the same until there is an answer. */
  readonly command: string;
  /** Whether its outcome is unknown: its answer never came, and the server may have it. */
  readonly unsent: boolean;
  /** Whether the server answered that it did it, and its chat does not show it yet. */
  readonly done: boolean;
}

/** What the store holds: replaced, never changed, as it changes. */
export interface Postings {
  readonly entries: readonly Posting[];
  /** The ids of messages learned to be posted, which an alert that said otherwise is tied to. */
  readonly known: ReadonlySet<string>;
}

/** Where the entries whose outcome is unknown are kept, under a key `forgetDrafts` lets go of. */
const KEPT = "portalr:draft:posting/";

/** What a store needs of artifactr's stream, to see a message arrive in its chat. */
export interface Hears {
  subscribe(listener: () => void): () => void;
  snapshot(): { readonly state: { readonly threads: Readonly<Record<string, Artifactr.Thread>> } };
}

export class PostingStore {
  #now: Postings;
  readonly #listeners = new Set<() => void>();
  readonly #key: string;
  readonly #forget: (thread: string, words: string) => void;
  #hears: Hears | null = null;

  /**
   * Args:
   *     where: The tenant and the workspace it is for, by which the tab keeps its entries.
   *     forget: Let go of the words stored in a chat's box, where they are these: said once the
   *         message they were is posted.
   */
  constructor(where: string, forget: (thread: string, words: string) => void) {
    this.#key = `${KEPT}${where}`;
    this.#forget = forget;
    this.#now = { entries: this.#load(), known: new Set() };
  }

  readonly subscribe = (listener: () => void) => {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  };

  readonly snapshot = () => this.#now;

  /** Watch artifactr's stream, and let an entry go as its message arrives. */
  attach(hears: Hears): () => void {
    this.#hears = hears;
    this.#sweep();
    return hears.subscribe(() => {
      this.#sweep();
    });
  }

  /** Add an entry, or replace the one with its id. */
  put(entry: Posting): void {
    this.#set((all) => [...all.filter((each) => each.id !== entry.id), entry]);
  }

  /** Change an entry, or with `null` let it go. */
  change(id: string, change: Partial<Posting> | null): void {
    this.#set((all) =>
      change === null
        ? all.filter((each) => each.id !== id)
        : all.map((each) => (each.id === id ? { ...each, ...change } : each)),
    );
  }

  /** Note that a message is known to be posted, which ends the doubt about it. */
  learn(id: string): void {
    this.#now = { ...this.#now, known: new Set(this.#now.known).add(id) };
    this.#changed();
  }

  #set(change: (all: readonly Posting[]) => readonly Posting[]) {
    this.#now = { ...this.#now, entries: change(this.#now.entries) };
    this.#keep();
    this.#changed();
    this.#sweep();
  }

  #changed() {
    for (const listener of this.#listeners) {
      listener();
    }
  }

  /** An entry whose message the chat has is its message now: it is known, and its words go. */
  #sweep() {
    const threads = this.#hears?.snapshot().state.threads ?? {};
    const seen = this.#now.entries.filter((entry) =>
      threads[entry.thread]?.messages.some((message) => message.id === entry.id),
    );
    if (seen.length === 0) {
      return;
    }
    const gone = new Set(seen.map((entry) => entry.id));
    this.#now = {
      entries: this.#now.entries.filter((entry) => !gone.has(entry.id)),
      known: new Set([...this.#now.known, ...gone]),
    };
    for (const entry of seen) {
      this.#forget(entry.thread, entry.content);
    }
    this.#keep();
    this.#changed();
  }

  #keep() {
    const unsure = this.#now.entries.filter((entry) => !entry.done);
    try {
      if (unsure.length === 0) {
        sessionStorage.removeItem(this.#key);
      } else {
        sessionStorage.setItem(this.#key, JSON.stringify(unsure));
      }
    } catch {
      // storage refused: they live as long as the page
    }
  }

  /** What an earlier page of this tab left: each is unsure now, whatever it was. */
  #load(): readonly Posting[] {
    try {
      const read: unknown = JSON.parse(sessionStorage.getItem(this.#key) ?? "[]");
      return Array.isArray(read)
        ? read.flatMap((each: Partial<Posting>) =>
            typeof each.id === "string" &&
            typeof each.thread === "string" &&
            typeof each.content === "string" &&
            typeof each.command === "string"
              ? [{ ...(each as Posting), unsent: true, done: false }]
              : [],
          )
        : [];
    } catch {
      return [];
    }
  }
}
