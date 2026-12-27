/**
 * The messages being posted to a workspace's chats, kept in memory above the pages of its chats,
 * so that one outlives its page: leaving a chat for the list and coming back draws what is on its
 * way or is not known to have been posted. Nothing of it is kept in storage: it ends with the
 * workspace's provider, or sooner, as the session does, and takes nothing more. After a reload the
 * chat is read afresh, which says whether the message arrived.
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

/** What a store needs of artifactr's stream, to see a message arrive in its chat. */
export interface Hears {
  subscribe(listener: () => void): () => void;
  snapshot(): { readonly state: { readonly threads: Readonly<Record<string, Artifactr.Thread>> } };
}

export class PostingStore {
  #now: Postings = { entries: [], known: new Set() };
  #ended = false;
  readonly #listeners = new Set<() => void>();
  readonly #forget: (thread: string, words: string) => void;
  #hears: Hears | null = null;

  /**
   * Args:
   *     forget: Let go of the words stored in a chat's box, where they are these: said once the
   *         message they were is posted.
   */
  constructor(forget: (thread: string, words: string) => void) {
    this.#forget = forget;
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
    return hears.subscribe(() => {
      this.#sweep();
    });
  }

  /**
   * End it, as the session ends and before the streams close, which settles what waits: nothing
   * is held or kept from then on, so no late answer shows a person another's words.
   */
  end(): void {
    this.#ended = true;
    this.#now = { entries: [], known: new Set() };
    this.#changed();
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
    if (!this.#ended) {
      this.#now = { ...this.#now, known: new Set(this.#now.known).add(id) };
      this.#changed();
    }
  }

  #set(change: (all: readonly Posting[]) => readonly Posting[]) {
    if (!this.#ended) {
      this.#now = { ...this.#now, entries: change(this.#now.entries) };
      this.#changed();
      this.#sweep();
    }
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
    this.#changed();
  }
}
