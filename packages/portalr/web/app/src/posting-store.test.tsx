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
});

test("nothing of it is kept in storage, whatever happens to it", () => {
  const store = new PostingStore(() => undefined);
  store.put(entry("a", { unsent: true }));
  store.change("a", { done: true });
  store.learn("a");
  store.change("a", null);
  expect(sessionStorage.length).toBe(0);
});

test("an entry whose message its chat has is let go of, learned, and its words forgotten, in a chat that is not open too", () => {
  const forgotten: [string, string][] = [];
  const store = new PostingStore((thread, words) => forgotten.push([thread, words]));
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
  const store = new PostingStore(() => undefined);
  const { hears, has } = stream();
  has("thr_1", "a");
  store.attach(hears);
  store.put(entry("a"));
  expect(store.snapshot().entries).toEqual([]);
  expect(store.snapshot().known.has("a")).toBe(true);
});

test("once it has ended it holds nothing, and what comes late changes nothing and forgets nothing", () => {
  const forgotten: string[] = [];
  const store = new PostingStore((_thread, words) => forgotten.push(words));
  const { hears, has } = stream();
  store.attach(hears);
  store.put(entry("a", { unsent: true }));
  const heard = vi.fn();
  store.subscribe(heard);
  store.end();
  expect(store.snapshot().entries).toEqual([]);
  expect(heard).toHaveBeenCalledTimes(1);
  // A send that settles as the streams close, and its message arriving after.
  store.change("a", { unsent: true });
  store.put(entry("b"));
  store.learn("b");
  has("thr_1", "b");
  expect(store.snapshot().entries).toEqual([]);
  expect(store.snapshot().known.size).toBe(0);
  expect(forgotten).toEqual([]);
  expect(heard).toHaveBeenCalledTimes(1);
  expect(sessionStorage.length).toBe(0);
});

test("the stored words are forgotten where they are the message's, a trailing space or not, and nowhere else", async () => {
  const { forgetWords } = await import("@portalr/ui");
  sessionStorage.setItem("portalr:draft:acme/alice/thr_1", "same ");
  sessionStorage.setItem("portalr:draft:acme/alice/thr_2", "same");
  sessionStorage.setItem("portalr:draft:acme/bob/thr_1", "changed");
  forgetWords("acme/", "thr_1", "same");
  expect(sessionStorage.getItem("portalr:draft:acme/alice/thr_1")).toBeNull();
  expect(sessionStorage.getItem("portalr:draft:acme/alice/thr_2")).toBe("same");
  expect(sessionStorage.getItem("portalr:draft:acme/bob/thr_1")).toBe("changed");
});
