import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { type ArtifactrStream, artifactr, type Workspace } from "./artifactr";
import type * as v1 from "./generated/artifactr.v1";
import { reflexr } from "./reflexr";
import {
  COMMAND_BYTES,
  largestSent,
  RENEW_EVERY,
  RENEW_EVERY_PRESSED,
  Stream,
  type StreamOptions,
} from "./stream";
import { ScriptedServer } from "./test/server";
import { until } from "./test/until";

let server: ScriptedServer;
let stream: ArtifactrStream;

beforeEach(() => {
  server = new ScriptedServer();
});

afterEach(() => {
  stream?.close();
  server.stop();
});

function open(options: Partial<StreamOptions<v1.Hello>> = {}, state?: Workspace): ArtifactrStream {
  stream = new Stream(artifactr, { url: () => server.url, ...options }, state);
  stream.open();
  return stream;
}

/** Every `seq` the store applies, in the order it applies them. */
function applied(store: ArtifactrStream): number[] {
  const seqs: number[] = [];
  store.subscribe(() => {
    const { seq } = store.snapshot();
    if (seq !== seqs.at(-1) && seq !== 0) {
      seqs.push(seq);
    }
  });
  return seqs;
}

const message = (n: number) => ({
  type: "message_posted",
  thread_id: "thr_1",
  message_id: `msg_${n}`,
  content: `message ${n}`,
});

const ids = (store: ArtifactrStream) =>
  store.snapshot().state.threads.thr_1?.messages.map((m) => m.id) ?? [];

test("a store replays the log, then goes live", async () => {
  server.append({ type: "thread_created", thread_id: "thr_1", title: "Launch" });
  server.append(message(1));
  open({ hello: { threads: ["thr_1"] } });
  await until(stream, (s) => s.status === "live");
  server.append(message(2));
  await until(stream, (s) => s.seq === 3);
  expect(stream.snapshot().state.threads.thr_1?.title).toBe("Launch");
  expect(ids(stream)).toEqual(["msg_1", "msg_2"]);
  expect(server.hellos).toEqual([
    { type: "hello", protocol: "artifactr.v1", resume_after_seq: 0, threads: ["thr_1"] },
  ]);
});

test("a live event is heard, and the replay before it isn't", async () => {
  server.append(message(1));
  open();
  const heard: number[] = [];
  const stop = stream.onLiveEvent((envelope) => heard.push(envelope.seq));
  await until(stream, (s) => s.status === "live" && s.seq === 1);
  server.append(message(2));
  await until(stream, (s) => s.seq === 2);
  stop();
  server.append(message(3));
  await until(stream, (s) => s.seq === 3);
  expect(heard).toEqual([2]);
});

test("a store resumes across a dropped connection without losing or repeating an event", async () => {
  open();
  const seqs = applied(stream);
  await until(stream, (s) => s.status === "live");
  for (const n of [1, 2, 3]) {
    server.append(message(n));
  }
  await until(stream, (s) => s.seq === 3);
  server.drop();
  await until(stream, (s) => s.status === "connecting");
  // Committed while the client was away.
  server.append(message(4));
  server.append(message(5));
  await until(stream, (s) => s.status === "live" && s.seq === 5);
  server.append(message(6));
  await until(stream, (s) => s.seq === 6);
  expect(seqs).toEqual([1, 2, 3, 4, 5, 6]);
  expect(ids(stream)).toEqual([1, 2, 3, 4, 5, 6].map((n) => `msg_${n}`));
  expect(server.hellos.map((hello) => hello.resume_after_seq)).toEqual([0, 3]);
});

test("an event sent twice is applied once", async () => {
  server.append(message(1));
  open();
  await until(stream, (s) => s.status === "live" && s.seq === 1);
  server.append(message(2));
  server.repeat(1);
  server.repeat(2);
  server.append(message(3));
  await until(stream, (s) => s.seq === 3);
  expect(ids(stream)).toEqual(["msg_1", "msg_2", "msg_3"]);
});

test("a store resumes after a tail it read over REST, and skips what it already has", async () => {
  for (const n of [1, 2, 3]) {
    server.append(message(n));
  }
  const tail = [1, 2].reduce(
    (state, n) =>
      artifactr.apply(state, {
        type: "event",
        seq: n,
        id: `evt_${n}`,
        ts: "2026-10-12T00:00:00Z",
        workspace_id: "ws_1",
        actor: { kind: "user", id: "alice" },
        event: message(n) as v1.MessagePosted,
      }),
    artifactr.initial(),
  );
  open({ after: 2 }, tail);
  await until(stream, (s) => s.status === "live" && s.seq === 3);
  expect(ids(stream)).toEqual(["msg_1", "msg_2", "msg_3"]);
  expect(server.hellos[0]?.resume_after_seq).toBe(2);
});

test("a store that starts at the head replays nothing, and resumes from the head", async () => {
  server.append(message(1));
  server.append(message(2));
  open({ fromHead: true });
  await until(stream, (s) => s.status === "live" && s.seq === 2);
  expect(ids(stream)).toEqual([]);
  server.append(message(3));
  await until(stream, (s) => s.seq === 3);
  server.drop();
  await server.hello(2);
  await until(stream, (s) => s.status === "live");
  expect(server.hellos).toEqual([
    { type: "hello", protocol: "artifactr.v1", from_head: true },
    { type: "hello", protocol: "artifactr.v1", resume_after_seq: 3 },
  ]);
  expect(ids(stream)).toEqual(["msg_3"]);
});

test("a store told to reset discards what it holds and rebuilds from the replay", async () => {
  for (const n of [1, 2, 3]) {
    server.append(message(n));
  }
  open();
  await until(stream, (s) => s.status === "live" && s.seq === 3);
  server.reset([message(7)]);
  server.drop();
  await until(stream, (s) => s.status === "live" && ids(stream).length === 1);
  expect(ids(stream)).toEqual(["msg_7"]);
  expect(stream.snapshot().seq).toBe(1);
});

test("a store told to reset still holds the runs the welcome says are under way", async () => {
  server.append(message(1));
  server.append(message(2));
  open();
  await until(stream, (s) => s.status === "live" && s.seq === 2);
  server.reset([message(7)]);
  server.activeRuns = [{ run_id: "run_9", thread_id: "thr_1" }];
  server.drop();
  await until(stream, (s) => s.status === "live" && ids(stream).length === 1);
  expect(stream.snapshot().state.runs.run_9?.status).toBe("running");
});

test("a reset whose replay is cut short goes on from where the replay got to", async () => {
  for (const n of [1, 2, 3]) {
    server.append(message(n));
  }
  open();
  await until(stream, (s) => s.status === "live" && s.seq === 3);
  server.reset([message(7), message(8)]);
  server.cutNextReplay(1);
  server.drop();
  await server.hello(3);
  await until(stream, (s) => s.status === "live" && s.seq === 2);
  expect(ids(stream)).toEqual(["msg_7", "msg_8"]);
  expect(server.hellos.map((hello) => hello.resume_after_seq)).toEqual([0, 3, 1]);
});

test("a command unanswered when the connection drops is sent again with its id", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("drop", { ok: true });
  const settled = await stream.send(
    { type: "post_message", thread_id: "thr_1", content: "Draft the plan" },
    "c_1",
  );
  expect(settled.outcome).toBe("done");
  expect(server.commands).toEqual(["c_1", "c_1"]);
});

test("a create sent again and refused because its id is used was carried out the first time", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("drop", { rejection: "invalid_state", reason: "already_exists" });
  const settled = await stream.send(
    { type: "create_thread", thread_id: "thr_9", title: "Retro" },
    "c_2",
  );
  expect(settled).toEqual({ outcome: "done", result: expect.objectContaining({ ok: false }) });
});

test("a create sent again and refused for another reason is a refusal", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("drop", { rejection: "invalid_state" });
  const settled = await stream.send(
    { type: "create_thread", thread_id: "thr_9", title: "Retro" },
    "c_4",
  );
  expect(settled.outcome).toBe("refused");
});

test("a refusal the first time is a refusal", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer({ rejection: "invalid_state" });
  const settled = await stream.send(
    { type: "create_thread", thread_id: "thr_9", title: "Retro" },
    "c_3",
  );
  expect(settled.outcome).toBe("refused");
});

test("a refusal is heard, with the server's answer, and a command carried out isn't", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  const heard: unknown[] = [];
  const stop = stream.onRefused((result) => heard.push(result.rejection?.type));
  server.answer({ ok: true });
  await stream.send({ type: "post_message", thread_id: "thr_1", content: "Hi" }, "c_4");
  server.answer({ rejection: "not_enabled" });
  await stream.send({ type: "create_thread", thread_id: "thr_8", title: "Plan" }, "c_5");
  stop();
  server.answer({ rejection: "forbidden" });
  await stream.send({ type: "create_thread", thread_id: "thr_7", title: "Plan" }, "c_6");
  expect(heard).toEqual(["not_enabled"]);
});

test("closing settles every unanswered command, and refuses new ones", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("drop");
  const pending = stream.send({ type: "stop_run", run_id: "run_1" }, "c_4");
  await until(stream, (s) => s.status === "connecting");
  stream.close();
  expect(await pending).toEqual({ outcome: "closed" });
  expect(await stream.send({ type: "stop_run", run_id: "run_1" })).toEqual({ outcome: "closed" });
});

test("an error frame is shown, and the store stays live", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.send({ type: "error", message: "not a command frame" });
  const snapshot = await until(stream, (s) => s.error !== null);
  expect(snapshot).toMatchObject({ error: "not a command frame", status: "live" });
});

const CREATE = { type: "create_thread", thread_id: "thr_9", title: "Retro" } as const;
const STOP = { type: "stop_run", run_id: "run_1" } as const;

test("an error that names no command leaves the one in flight unsure, not refused, and the same one sent again is answered", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("error");
  const refusals: string[] = [];
  stream.onRefused((result) => refusals.push(result.command_id));
  const settled = await stream.send(CREATE, "c_9");
  expect(settled).toEqual({ outcome: "closed", unsure: expect.stringMatching(/Extra inputs/) });
  expect(refusals).toEqual([]);
  expect(stream.snapshot().error).toMatch(/Extra inputs are not permitted/);
  // The store goes on, and the same command, under the same id, is answered.
  expect((await stream.send(CREATE, "c_9")).outcome).toBe("done");
  expect(server.commands).toEqual(["c_9", "c_9"]);
});

test("an error that names no command leaves every command in flight unsure, and the result of one that was done finds no one waiting", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("error", "silent");
  const first = stream.send(CREATE, "c_1");
  const second = stream.send(STOP, "c_2");
  expect(await first).toMatchObject({ outcome: "closed", unsure: expect.any(String) });
  expect(await second).toMatchObject({ outcome: "closed", unsure: expect.any(String) });
  // The server did carry the second out, and says so late: nothing waits, and nothing breaks.
  server.send({ type: "command_result", command_id: "c_2", ok: true, outcome: null });
  expect((await stream.send(STOP, "c_3")).outcome).toBe("done");
});

test("an error that names a command settles that one alone, and the other is answered", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("error-named");
  const first = stream.send(CREATE, "c_1");
  const second = stream.send(STOP, "c_2");
  expect(await first).toMatchObject({ outcome: "closed", unsure: expect.any(String) });
  expect((await second).outcome).toBe("done");
});

test("a command sent and unanswered across a reconnect, and an error after it, is sent again with its id and is answered once", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("drop", "error");
  const settled = await stream.send(CREATE, "c_5");
  // Sent, dropped, sent again on the next connection, and then the error: unsure, never refused.
  expect(settled).toMatchObject({ outcome: "closed", unsure: expect.any(String) });
  expect(server.commands).toEqual(["c_5", "c_5"]);
  expect((await stream.send(CREATE, "c_5")).outcome).toBe("done");
});

test("reflexr's store settles an error the same way", async () => {
  const flow = new Stream(reflexr, { url: () => server.url });
  flow.open();
  try {
    await until(flow, (s) => s.status === "live");
    server.answer("error", "error-named");
    const retry = { type: "retry_run", run_id: "run_1" } as const;
    expect(await flow.send(retry, "c_1")).toMatchObject({
      outcome: "closed",
      unsure: expect.any(String),
    });
    // An error that names a command settles that one alone, as another is in flight.
    const first = flow.send(retry, "c_2");
    const second = flow.send(retry, "c_3");
    expect(await first).toMatchObject({ outcome: "closed", unsure: expect.any(String) });
    expect((await second).outcome).toBe("done");
    expect((await flow.send(retry, "c_2")).outcome).toBe("done");
  } finally {
    flow.close();
  }
});

test("a store the server refuses stops, and doesn't reconnect", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.drop(4403);
  await until(stream, (s) => s.status === "closed");
  expect(server.hellos).toHaveLength(1);
});

test("a command unanswered when the server refuses the store for good settles closed, and so does one sent after", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("silent");
  const unanswered = stream.send({ type: "stop_run", run_id: "run_1" } as never, "cmd-1");
  await vi.waitFor(() => expect(server.commands).toHaveLength(1));
  server.drop(4401);
  await expect(unanswered).resolves.toEqual({ outcome: "closed" });
  await until(stream, (s) => s.status === "closed");
  await expect(stream.send({ type: "stop_run", run_id: "run_1" } as never)).resolves.toEqual({
    outcome: "closed",
  });
  expect(server.commands).toHaveLength(1);
});

test("after the server refuses the token, a reconnect with a fresh one goes live", async () => {
  let token = "old";
  stream = new Stream(artifactr, { url: () => `${server.url}?access_token=${token}` });
  stream.open();
  await until(stream, (s) => s.status === "live");
  server.drop(4401);
  await until(stream, (s) => s.status === "closed");
  token = "new";
  stream.reconnect();
  await server.hello(2);
  await until(stream, (s) => s.status === "live");
});

test("told 4401, a store with a way to renew asks for a fresh token and resumes with it, unseen", async () => {
  let token = "old";
  const renew = vi.fn(async () => {
    token = "new";
    return true;
  });
  server.append(message(1));
  open({ url: () => `${server.url}?access_token=${token}`, renew });
  await until(stream, (s) => s.status === "live" && s.seq === 1);
  const statuses: string[] = [];
  stream.subscribe(() => statuses.push(stream.snapshot().status));
  server.drop(4401);
  await server.hello(2);
  await until(stream, (s) => s.status === "live");
  expect(renew).toHaveBeenCalledOnce();
  expect(server.hellos.map((hello) => hello.resume_after_seq)).toEqual([0, 1]);
  expect(statuses).not.toContain("closed");
});

test("told 4401 with no fresh token to be had, a store ends as it always did", async () => {
  open({ renew: async () => false });
  await until(stream, (s) => s.status === "live");
  server.drop(4401);
  await until(stream, (s) => s.status === "closed");
  expect(server.hellos).toHaveLength(1);
});

test("told 4401, a renewal that fails is no token either", async () => {
  open({ renew: () => Promise.reject(new Error("offline")) });
  await until(stream, (s) => s.status === "live");
  server.drop(4401);
  await until(stream, (s) => s.status === "closed");
});

test("a store closed while its renewal is out is not opened again by it", async () => {
  let finish: (renewed: boolean) => void = () => undefined;
  open({ renew: () => new Promise<boolean>((resolve) => (finish = resolve)) });
  await until(stream, (s) => s.status === "live");
  server.drop(4401);
  await until(stream, (s) => s.status === "connecting");
  stream.close();
  finish(true);
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(stream.snapshot().status).toBe("closed");
  expect(server.hellos).toHaveLength(1);
});

test("told 1013, because who may read could not be read, a store connects again by itself", async () => {
  server.append(message(1));
  open();
  await until(stream, (s) => s.status === "live" && s.seq === 1);
  server.drop(1013);
  await server.hello(2);
  await until(stream, (s) => s.status === "live");
  expect(server.hellos.map((hello) => hello.resume_after_seq)).toEqual([0, 1]);
});

test("a reconnect during the backoff connects at once, and only once", async () => {
  server.append(message(1));
  open();
  await until(stream, (s) => s.status === "live" && s.seq === 1);
  server.drop();
  await until(stream, (s) => s.status === "connecting");
  stream.reconnect();
  await server.hello(2);
  await until(stream, (s) => s.status === "live");
  await new Promise((resolve) => setTimeout(resolve, 200)); // past any backoff left behind
  expect(server.hellos.map((hello) => hello.resume_after_seq)).toEqual([0, 1]);
});

test("reconnect works handed on detached, as a page gives it to a button, and connects anew", async () => {
  const store = open();
  await until(store, (snapshot) => snapshot.status === "live");
  server.drop(4403); // a close the store never reconnects from by itself
  await until(store, (snapshot) => snapshot.status === "closed");
  const { reconnect } = store;
  reconnect();
  await until(store, (snapshot) => snapshot.status === "live");
});

/** A WebSocket that does what the test says, on the timers the test controls. */
class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((message: { data: string }) => void) | null = null;
  onclose: ((closed: { code: number }) => void) | null = null;
  constructor() {
    FakeSocket.all.push(this);
  }
  send() {}
  close() {}
  /** Connected and caught up, as a server that then drops it does. */
  caughtUp() {
    this.onopen?.();
    const say = (frame: object) => this.onmessage?.({ data: JSON.stringify(frame) });
    say({
      type: "welcome",
      protocol: "artifactr.v1",
      workspace_id: "w",
      head_seq: 0,
      reset: false,
    });
    say({ type: "replay_complete", up_to_seq: 0 });
  }
  /** Dropped by the server with `code`. */
  drop(code: number) {
    this.onclose?.({ code });
  }
}

const last = () => {
  const socket = FakeSocket.all.at(-1);
  if (!socket) {
    throw new Error("no socket");
  }
  return socket;
};

/** Milliseconds from a drop until the next connection, found by stepping the clock. */
function waitForNext(): number {
  const before = FakeSocket.all.length;
  let waited = 0;
  while (FakeSocket.all.length === before && waited < 60_000) {
    vi.advanceTimersByTime(50);
    waited += 50;
  }
  return waited;
}

/** A store on a fake clock and fake sockets, with `Math.random` fixed at `random`. */
function onFakes(random: number, renew?: () => Promise<boolean>) {
  vi.useFakeTimers();
  vi.spyOn(Math, "random").mockReturnValue(random);
  vi.stubGlobal("WebSocket", FakeSocket);
  FakeSocket.all = [];
  stream = new Stream(artifactr, { url: () => "ws://x", ...(renew ? { renew } : {}) });
  stream.open();
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test.each([
  [1, [100, 500, 1000, 2000, 5000, 5000]],
  [0, [50, 250, 500, 1000, 2500, 2500]],
])(
  "a connection dropped the moment it is caught up backs off, not in a loop (random %d)",
  (random, expected) => {
    onFakes(random);
    const waits: number[] = [];
    for (let n = 0; n < 6; n++) {
      last().caughtUp();
      last().drop(4429);
      waits.push(waitForNext());
    }
    expect(waits).toEqual(expected);
    // One that stays live for a while is a fresh start.
    last().caughtUp();
    vi.advanceTimersByTime(10_000);
    last().drop(1006);
    expect(waitForNext()).toBe(random === 1 ? 100 : 50);
  },
);

test.each([4400, 4401, 4403])("a drop with %d is not retried, and leaves no timer", (code) => {
  onFakes(1);
  last().caughtUp();
  last().drop(code);
  expect(stream.snapshot().status).toBe("closed");
  expect(vi.getTimerCount()).toBe(0);
  vi.advanceTimersByTime(60_000);
  expect(FakeSocket.all).toHaveLength(1);
});

test("a token refused again after a renewal ends the store, with one renewal and no loop", async () => {
  const renew = vi.fn(async () => true);
  onFakes(1, renew);
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  expect(FakeSocket.all).toHaveLength(2);
  last().drop(4401); // refused again before it was ever live
  await vi.advanceTimersByTimeAsync(60_000);
  expect(stream.snapshot().status).toBe("closed");
  expect(renew).toHaveBeenCalledOnce();
  expect(FakeSocket.all).toHaveLength(2);
  stream.reconnect(); // the session's own refresh must not start the renewals again
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(stream.snapshot().status).toBe("closed");
  expect(renew).toHaveBeenCalledOnce();
  last().caughtUp();
});

test("a connection that went live may be renewed again, after a minute", async () => {
  const renew = vi.fn(async () => true);
  onFakes(1, renew);
  for (let n = 1; n <= 3; n++) {
    last().caughtUp();
    await vi.advanceTimersByTimeAsync(RENEW_EVERY);
    last().drop(4401);
    await vi.advanceTimersByTimeAsync(0);
    expect(renew).toHaveBeenCalledTimes(n);
  }
});

test("a server that goes live and says 4401 again is not renewed in a loop: the second within a minute is final", async () => {
  const renew = vi.fn(async () => true);
  onFakes(1, renew);
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  expect(renew).toHaveBeenCalledOnce();
  last().caughtUp();
  await vi.advanceTimersByTimeAsync(RENEW_EVERY - 1);
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(renew).toHaveBeenCalledOnce();
  expect(stream.snapshot().status).toBe("closed");
  expect(FakeSocket.all).toHaveLength(2);
});

test("connecting now is a new start: it may renew once more, even within the minute", async () => {
  const renew = vi.fn(async () => true);
  onFakes(1, renew);
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  last().caughtUp();
  last().drop(4401); // within the minute: final
  await vi.advanceTimersByTimeAsync(0);
  expect(stream.snapshot().status).toBe("closed");
  await vi.advanceTimersByTimeAsync(RENEW_EVERY_PRESSED);
  stream.connectNow();
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  expect(renew).toHaveBeenCalledTimes(2);
  expect(stream.snapshot().status).toBe("connecting");
});

test("pressing Connect now again and again connects every time, and renews at most every ten seconds", async () => {
  const renew = vi.fn(async () => true);
  onFakes(1, renew);
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  expect(renew).toHaveBeenCalledTimes(1);
  for (let press = 1; press <= 8; press++) {
    await vi.advanceTimersByTimeAsync(5_000);
    const before = FakeSocket.all.length;
    stream.connectNow();
    expect(FakeSocket.all.length).toBe(before + 1); // a press connects at once
    last().caughtUp();
    last().drop(4401);
    await vi.advanceTimersByTimeAsync(0);
  }
  // Eight presses over 40 seconds: one renewal for each ten seconds, not one for each press.
  expect(renew.mock.calls.length).toBeLessThanOrEqual(1 + Math.ceil(40_000 / RENEW_EVERY_PRESSED));
  expect(renew.mock.calls.length).toBeLessThan(9);
});

test("a clock set back is not a floor that stays shut", async () => {
  const renew = vi.fn(async () => true);
  onFakes(1, renew);
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  vi.setSystemTime(Date.now() - 3_600_000);
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  expect(renew).toHaveBeenCalledTimes(2);
});

test("the session's own refresh is not a new start: it doesn't lift the floor under renewals", async () => {
  const renew = vi.fn(async () => true);
  onFakes(1, renew);
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  stream.reconnect();
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  expect(renew).toHaveBeenCalledOnce();
  expect(stream.snapshot().status).toBe("closed");
});

test("after a renewal the next drop backs off from the start", async () => {
  onFakes(1, async () => true);
  for (let n = 0; n < 3; n++) {
    last().caughtUp();
    last().drop(1006);
    waitForNext();
  }
  last().caughtUp();
  last().drop(4401);
  await vi.advanceTimersByTimeAsync(0);
  last().drop(1006);
  expect(waitForNext()).toBe(100);
});

test("a person who may no longer read is told so, and is not told to connect again", () => {
  onFakes(1);
  last().caughtUp();
  last().drop(4403);
  expect(stream.snapshot()).toMatchObject({ status: "closed", noAccess: true });
  stream.connectNow();
  expect(stream.snapshot()).toMatchObject({ status: "connecting", noAccess: false });
  last().caughtUp();
  last().drop(4400);
  expect(stream.snapshot()).toMatchObject({ status: "closed", noAccess: false });
});

test("close() leaves no timer behind, mid-backoff or live", () => {
  onFakes(1);
  last().caughtUp();
  stream.close();
  expect(vi.getTimerCount()).toBe(0);
  onFakes(1);
  last().drop(1006); // waiting to reconnect
  stream.close();
  expect(vi.getTimerCount()).toBe(0);
  vi.advanceTimersByTime(60_000);
  expect(FakeSocket.all).toHaveLength(1);
});

test("reconnect() mid-backoff connects once, starts the backoff over, and leaves one timer", () => {
  onFakes(1);
  for (let n = 0; n < 3; n++) {
    last().drop(1006);
    waitForNext();
  }
  last().drop(1006); // the fourth wait would be 2000
  const before = FakeSocket.all.length;
  stream.reconnect();
  expect(FakeSocket.all).toHaveLength(before + 1);
  expect(vi.getTimerCount()).toBe(0);
  last().drop(1006);
  expect(waitForNext()).toBe(100);
  expect(FakeSocket.all).toHaveLength(before + 2);
});

const delta = (text: string) => ({
  type: "live",
  run_id: "run_1",
  event: { type: "text_delta", part: 0, delta: text },
});

test("a run's frames are taken at once and heard once a frame later, and a welcome starts its live output over", async () => {
  server.append({ type: "run_started", run_id: "run_1", thread_id: "thr_1" });
  open();
  await until(stream, (s) => s.status === "live");
  let heard = 0;
  stream.subscribe(() => {
    heard += 1;
  });
  server.send({
    type: "live",
    run_id: "run_1",
    event: { type: "part_started", part: 0, part_kind: "text" },
  });
  server.send(delta("Hel"));
  server.send(delta("lo"));
  await until(stream, (s) => s.state.runs.run_1?.text === "Hello");
  expect(heard).toBe(1);
  // The connection drops: the server welcomes it again and replays the run's frames.
  server.drop();
  await server.hello(2); // welcomed again: the frames come after the welcome
  server.send(delta("Hel"));
  server.send(delta("lo"));
  await until(stream, (s) => s.status === "live" && s.state.runs.run_1?.text === "Hello");
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(stream.snapshot().state.runs.run_1?.text).toBe("Hello");
});

test("with the browser's frames, a run's frames are heard as the next is drawn, not before", async () => {
  const drawn: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) => drawn.push(fn));
  vi.stubGlobal("cancelAnimationFrame", () => {});
  server.append({ type: "run_started", run_id: "run_1", thread_id: "thr_1" });
  open();
  await until(stream, (s) => s.status === "live");
  let heard = 0;
  stream.subscribe(() => {
    heard += 1;
  });
  server.send(delta("He"));
  server.send(delta("llo"));
  await new Promise((resolve) => setTimeout(resolve, 40));
  expect(stream.snapshot().state.runs.run_1?.text).toBe("Hello"); // taken at once
  expect(heard).toBe(0); // told once a frame is drawn
  expect(drawn).toHaveLength(1);
  drawn[0]?.(0);
  expect(heard).toBe(1);
});

test("a hidden tab, which draws no frames, still hears a run's frames a moment later", async () => {
  vi.stubGlobal("requestAnimationFrame", () => 1); // never drawn
  vi.stubGlobal("cancelAnimationFrame", () => {});
  server.append({ type: "run_started", run_id: "run_1", thread_id: "thr_1" });
  open();
  await until(stream, (s) => s.status === "live");
  let heard = 0;
  stream.subscribe(() => {
    heard += 1;
  });
  server.send(delta("Hi"));
  await new Promise((resolve) => setTimeout(resolve, 250));
  expect(heard).toBe(1);
});

/** A post of `size` bytes of text, which goes as a frame of a little more. */
const post = (size: number) => ({
  type: "post_message" as const,
  thread_id: "thr_1",
  content: "x".repeat(size),
});

test("a command past the limit is refused as too large, and never sent", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  const frame = JSON.stringify({ type: "command", command_id: "c_1", command: post(0) });
  const over = await stream.send(post(COMMAND_BYTES - frame.length + 1), "c_1");
  expect(over).toEqual({
    outcome: "refused",
    result: {
      type: "command_result",
      command_id: "c_1",
      ok: false,
      rejection: { type: "too_large" },
    },
  });
  expect(server.commands).toEqual([]);
});

test("a command of exactly the limit is sent", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  const frame = JSON.stringify({ type: "command", command_id: "c_1", command: post(0) });
  const settled = await stream.send(post(COMMAND_BYTES - frame.length), "c_1");
  expect(settled.outcome).toBe("done");
  expect(server.commands).toEqual(["c_1"]);
});

test("a size is counted in bytes, not characters", async () => {
  open();
  await until(stream, (s) => s.status === "live");
  const frame = JSON.stringify({ type: "command", command_id: "c_1", command: post(0) });
  const euros = Math.floor((COMMAND_BYTES - frame.length) / 3) + 1;
  const settled = await stream.send({ ...post(0), content: "€".repeat(euros) }, "c_1");
  expect(settled.outcome).toBe("refused");
  expect(server.commands).toEqual([]);
});

test("a command the server closes the connection for is refused as too large, not sent again", async () => {
  server.stop();
  server = new ScriptedServer(1000);
  open();
  await until(stream, (s) => s.status === "live");
  const settled = await stream.send(post(3000), "c_big");
  expect(settled).toEqual({
    outcome: "refused",
    result: expect.objectContaining({ command_id: "c_big", rejection: { type: "too_large" } }),
  });
  await server.hello(2); // the connection came back, and the command did not go with it
  await until(stream, (s) => s.status === "live");
  expect((await stream.send(post(10), "c_small")).outcome).toBe("done");
  expect(server.commands).toEqual(["c_small"]);
});

test("of the commands in flight when the server closes for size, the largest is the one refused", async () => {
  server.stop();
  server = new ScriptedServer(1000);
  open();
  await until(stream, (s) => s.status === "live");
  server.answer("silent");
  const small = stream.send(post(10), "c_small");
  const big = stream.send(post(3000), "c_big");
  expect((await big).outcome).toBe("refused");
  expect((await small).outcome).toBe("done"); // sent again once the connection was back
});

test("of the commands unanswered, the largest of those sent is the one a close for size was for", () => {
  const some = [
    ["c_a", { sent: 1, bytes: 500 }],
    ["c_b", { sent: 2, bytes: 3000 }],
    ["c_c", { sent: 0, bytes: 9000 }], // waiting for a connection: never sent, never it
    ["c_d", { sent: 1, bytes: 800 }],
  ] as const;
  expect(largestSent(some)).toBe("c_b");
  expect(largestSent([["c_c", { sent: 0, bytes: 9000 }]])).toBeUndefined();
  expect(largestSent([])).toBeUndefined();
});
