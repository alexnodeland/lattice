import { afterEach, expect, test, vi } from "vitest";
import { type Hears, type Posting, PostingStore } from "./posting-store";

const entry = (id: string, over: Partial<Posting> = {}): Posting => ({
  id,
  thread: "thr_1",
  content: `words of ${id}`,
  command: `cmd_${id}`,
  unsent: false,
  done: false,
  ...over,
});

/** A stream that says what each chat has, and tells its listeners when that changes. */
function stream() {
  const listeners = new Set<() => void>();
  let threads: Record<string, { messages: { id: string }[] }> = {};
  const hears = {
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    snapshot: () => ({ state: { threads } }),
  } as unknown as Hears;
  const has = (thread: string, id: string) => {
    threads = { ...threads, [thread]: { messages: [{ id }] } };
    for (const listener of listeners) {
      listener();
    }
  };
  return { hears, has };
}

afterEach(() => {
  sessionStorage.clear();
  vi.restoreAllMocks();
});

test("what is on its way, or not known to be posted, is kept for a reload, each as unsure, and a done one is not", () => {
  const first = new PostingStore("acme/notes", () => undefined);
  first.put(entry("a", { unsent: true }));
  first.put(entry("b"));
  first.put(entry("c", { done: true }));
  const second = new PostingStore("acme/notes", () => undefined);
  expect(second.snapshot().entries).toEqual([
    entry("a", { unsent: true }),
    entry("b", { unsent: true }),
  ]);
  expect(new PostingStore("acme/other", () => undefined).snapshot().entries).toEqual([]);
});

test("entries are let go of in storage once none is unsure, and what is badly kept is ignored", () => {
  const store = new PostingStore("acme/notes", () => undefined);
  store.put(entry("a"));
  store.change("a", null);
  expect(sessionStorage.length).toBe(0);
  for (const bad of ["not json", '{"a":1}', '[{"id":"a"}, 3, null]']) {
    sessionStorage.setItem("portalr:draft:posting/acme/notes", bad);
    expect(new PostingStore("acme/notes", () => undefined).snapshot().entries).toEqual([]);
  }
});

test("a store whose storage is refused still holds its entries for the page", () => {
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("refused");
  });
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("refused");
  });
  const store = new PostingStore("acme/notes", () => undefined);
  store.put(entry("a"));
  expect(store.snapshot().entries).toEqual([entry("a")]);
});

test("an entry whose message its chat has is let go of, learned, and its words forgotten, in a chat that is not open too", () => {
  const forgotten: [string, string][] = [];
  const store = new PostingStore("acme/notes", (thread, words) => forgotten.push([thread, words]));
  const { hears, has } = stream();
  const stop = store.attach(hears);
  const heard = vi.fn();
  store.subscribe(heard);
  store.put(entry("a", { unsent: true }));
  store.put(entry("b", { thread: "thr_2" }));
  has("thr_1", "a");
  expect(store.snapshot().entries.map((each) => each.id)).toEqual(["b"]);
  expect(store.snapshot().known.has("a")).toBe(true);
  expect(store.snapshot().known.has("b")).toBe(false);
  expect(forgotten).toEqual([["thr_1", "words of a"]]);
  expect(heard).toHaveBeenCalled();
  stop();
  has("thr_2", "b");
  expect(store.snapshot().entries.map((each) => each.id)).toEqual(["b"]);
});

test("a message already in its chat as it is put is learned at once", () => {
  const store = new PostingStore("acme/notes", () => undefined);
  const { hears, has } = stream();
  has("thr_1", "a");
  store.attach(hears);
  store.put(entry("a"));
  expect(store.snapshot().entries).toEqual([]);
  expect(store.snapshot().known.has("a")).toBe(true);
});

test("the stored words are forgotten only where they are the message's", async () => {
  const { forgetWords } = await import("@portalr/ui");
  sessionStorage.setItem("portalr:draft:acme/alice/thr_1", "same");
  sessionStorage.setItem("portalr:draft:acme/alice/thr_2", "same");
  sessionStorage.setItem("portalr:draft:acme/bob/thr_1", "changed");
  forgetWords("acme/", "thr_1", "same");
  expect(sessionStorage.getItem("portalr:draft:acme/alice/thr_1")).toBeNull();
  expect(sessionStorage.getItem("portalr:draft:acme/alice/thr_2")).toBe("same");
  expect(sessionStorage.getItem("portalr:draft:acme/bob/thr_1")).toBe("changed");
});
