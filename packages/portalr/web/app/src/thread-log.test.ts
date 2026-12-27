import type { Artifactr } from "@portalr/client";
import { expect, test } from "vitest";
import { goOnOf, placeOf, retryOf, threadLog } from "./thread-log";

const message = (id: string, by: string): Artifactr.Message => ({
  id,
  seq: 1,
  actor: { kind: "user", id: by },
  content: `Posted as ${id}`,
  kind: "message",
  runId: null,
  feedback: [],
});

const run = (change: Partial<Artifactr.Run>): Artifactr.Run => ({
  id: "run_1",
  threadId: "thr_1",
  status: "failed",
  tools: {},
  text: "",
  live: {
    phase: "starting",
    tool: null,
    calls: 0,
    argsChars: 0,
    thinking: "",
    thoughtMs: 0,
    outputChars: 0,
    since: 0,
    at: 0,
    part: null,
    reply: "pending",
    truncated: false,
    framed: false,
    usage: null,
    compacting: false,
  },
  requests: [],
  answered: [],
  started: 2,
  ended: 3,
  error: null,
  reason: null,
  limit: null,
  prompt: ["m1"],
  actsFor: "alice",
  questions: [],
  feedback: [],
  ...change,
});

const thread = (...messages: Artifactr.Message[]): Artifactr.Thread => ({
  id: "thr_1",
  title: "",
  standIn: false,
  mode: "edit",
  focus: [],
  messages,
  active: 1,
  activeAt: null,
  resized: 0,
  compactions: [],
  versions: {},
});

test("a failed turn is tried again with the message that started it, under the run's own id", () => {
  const runs = { run_1: run({}) };
  expect(retryOf(thread(message("m1", "alice")), runs, "alice")).toEqual({
    run: "run_1",
    id: "msg_again_run_1",
    content: "Posted as m1",
  });
  const two = { run_1: run({ prompt: ["m1", "m2"] }) };
  const both = thread(message("m1", "alice"), message("m2", "alice"));
  expect(retryOf(both, two, "alice")).toMatchObject({ content: "Posted as m1\n\nPosted as m2" });
});

test("it isn't tried again by others, twice, or when the thread's latest turn didn't fail", () => {
  const failed = { run_1: run({}) };
  expect(retryOf(thread(message("m1", "bob")), failed, "alice")).toBeNull();
  const tried = { ...message("msg_again_run_1", "alice"), content: "Posted as m1" };
  expect(retryOf(thread(message("m1", "alice"), tried), failed, "alice")).toBeNull();
  const later = { ...failed, run_2: run({ id: "run_2", status: "completed", started: 9 }) };
  expect(retryOf(thread(message("m1", "alice")), later, "alice")).toBeNull();
  expect(
    retryOf(thread(message("m1", "alice")), { run_1: run({ prompt: [] }) }, "alice"),
  ).toBeNull();
});

test("an id someone else took first doesn't stop the try: the next is used", () => {
  const squatted = thread(message("m1", "alice"), message("msg_again_run_1", "mallory"));
  expect(retryOf(squatted, { run_1: run({}) }, "alice")?.id).toBe("msg_again_run_1_2");
  const tried = { ...message("msg_again_run_1_2", "alice"), content: "Posted as m1" };
  const after = thread(message("m1", "alice"), message("msg_again_run_1", "mallory"), tried);
  expect(retryOf(after, { run_1: run({}) }, "alice")).toBeNull();
});

test("a thread whose every try id is someone else's says it can't try, rather than looking for ever", () => {
  const taken = Array.from({ length: 100 }, (_, at) =>
    message(at === 0 ? "msg_again_run_1" : `msg_again_run_1_${at + 1}`, "mallory"),
  );
  expect(retryOf(thread(message("m1", "alice"), ...taken), { run_1: run({}) }, "alice")).toEqual({
    run: "run_1",
    id: null,
  });
  // One short of that, the last id is still offered.
  expect(
    retryOf(thread(message("m1", "alice"), ...taken.slice(0, 99)), { run_1: run({}) }, "alice")?.id,
  ).toBe("msg_again_run_1_100");
});

test("a turn that failed, or was stopped, shows what it had streamed before why, where it ended", () => {
  const failed = run({ text: "Half a rep", ended: 3 });
  const stopped = run({
    id: "run_2",
    status: "stopped",
    started: 4,
    ended: 5,
    text: "",
    live: { ...failed.live, thinking: "Hmm" },
  });
  const quiet = run({ id: "run_3", status: "completed", started: 6, ended: 7 });
  const bare = run({ id: "run_4", status: "stopped", started: 8, ended: 9 });
  const kinds = threadLog(thread(message("m1", "alice")), {
    run_1: failed,
    run_2: stopped,
    run_3: quiet,
    run_4: bare,
  }).map((entry) => `${entry.kind}@${entry.seq}`);
  // A stop is shown even where nothing had streamed; a failure with nothing streamed isn't.
  expect(kinds).toEqual(["message@1", "partial@3", "failed@3", "partial@5", "partial@9"]);
});

const decided = (id: string, runId: string | null): Artifactr.Proposal => ({
  id,
  threadId: "thr_1",
  runId,
  change: null,
  rationale: null,
  status: "accept",
});

test("a decided proposal is a line after the last entry of the run that made it, and the thread's last where none did", () => {
  const tools = (seq: number) => ({
    t1: {
      name: "read_artifact",
      status: "ok",
      args: "{}",
      result: "",
      argsCut: false,
      resultCut: false,
      seq,
    },
  });
  const first = run({ id: "run_1", status: "completed", started: 2, ended: 4, tools: tools(3) });
  const second = run({ id: "run_2", status: "completed", started: 5, ended: 7, tools: tools(6) });
  const log = threadLog(
    { ...thread(message("m1", "alice")), messages: [message("m1", "alice")] },
    { run_1: first, run_2: second },
    [],
    {},
    [decided("p_second", "run_2"), decided("p_first", "run_1"), decided("p_person", null)],
  );
  const order = log.map((entry) => (entry.kind === "proposal" ? entry.proposal.id : entry.kind));
  // Each follows its run's last entry, which is its call: half a place on; a person's is last.
  expect(order).toEqual(["message", "tools", "p_first", "tools", "p_second", "p_person"]);
});

test("a run's later entries keep the proposal behind them: it moves on as the run does", () => {
  const tool = {
    name: "read_artifact",
    status: "ok",
    args: "{}",
    result: "",
    argsCut: false,
    resultCut: false,
  };
  const going = run({
    status: "running",
    ended: null,
    tools: { t1: { ...tool, seq: 3 }, t2: { ...tool, seq: 9 } },
  });
  const order = threadLog(thread(message("m1", "alice")), { run_1: going }, [], {}, [
    decided("p_1", "run_1"),
  ]).map((entry) => (entry.kind === "proposal" ? entry.proposal.id : entry.kind));
  expect(order.at(-1)).toBe("p_1");
});

test("each compaction is a line where the log has it, and the last that stands is what the agent reads by", () => {
  const made = {
    ...{ undone: false, undid: null, saved: 900 },
    undo: { what: "compaction", to: null },
  } as const;
  const first = { ...made, id: "cmp_a", seq: 2, read: 2, summarized: false };
  const second = { ...made, id: "cmp_b", seq: 4, read: 5, summarized: true };
  const messages = [message("m1", "alice"), message("m2", "alice")];
  const [one, two] = messages.map((each, at) => ({ ...each, seq: 1 + at * 2 }));
  const of = (...compactions: Artifactr.Compacted[]) =>
    threadLog({ ...thread(one as never, two as never), compactions }, {});
  expect(of(first, second).map((entry) => entry.kind)).toEqual([
    ...["message", "compacted", "message", "compacted"],
  ]);
  const latest = (...compactions: Artifactr.Compacted[]) =>
    of(...compactions).flatMap((entry) => (entry.kind === "compacted" ? [entry.latest] : []));
  expect(latest(first, second)).toEqual([false, true]);
  // The one that was undone is no later compaction: the one before it is in effect again.
  expect(latest(first, { ...second, undone: true })).toEqual([true, true]);
  expect(of(first)).toContainEqual({ ...first, kind: "compacted", latest: true });
});

const limited = (change: Partial<Artifactr.Run> = {}) =>
  run({ status: "stopped", reason: "turn_requests", limit: 50, ...change });

test("Go on is for the latest turn, if it reached its limit, and only until a message follows it", () => {
  const runs = { run_1: limited() };
  expect(goOnOf(thread(message("m1", "alice")), runs)).toEqual({
    run: "run_1",
    id: "msg_go_on_run_1",
  });
  // A message after its end, anyone's, starts the next turn: there is nothing to go on from.
  const after = { ...message("m2", "bob"), seq: 4 };
  expect(goOnOf(thread(message("m1", "alice"), after), runs)).toBeNull();
  // The agent's own message while the turn ran came before its end.
  const during = { ...message("m2", "alice"), seq: 2 };
  expect(goOnOf(thread(message("m1", "alice"), during), runs)).not.toBeNull();
});

test("Go on is for no other end, nor for a turn another has followed", () => {
  const plain = { run_1: run({ status: "stopped" }) };
  expect(goOnOf(thread(message("m1", "alice")), plain)).toBeNull();
  const failed = { run_1: run({ reason: "turn_requests" }) };
  expect(goOnOf(thread(message("m1", "alice")), failed)).toBeNull();
  const going = {
    run_1: limited(),
    run_2: run({ id: "run_2", status: "running", started: 5, ended: null }),
  };
  expect(goOnOf(thread(message("m1", "alice")), going)).toBeNull();
  const unended = { run_1: limited({ ended: null }) };
  expect(goOnOf(thread(message("m1", "alice")), unended)).toBeNull();
});

test("what a search found is where the log draws it, by the event's place in the log", () => {
  const called = {
    name: "read_artifact",
    status: "ok",
    args: "{}",
    result: "The rate is 4.5%.",
    argsCut: false,
    resultCut: true,
    seq: 5,
    returnedAt: 6,
  };
  const { returnedAt: _, ...pending } = called;
  const ask = { kind: "question", tool_call_id: "q1", tool_name: "ask_user", args: {} } as const;
  const log = threadLog(
    thread(
      { ...message("m1", "alice"), seq: 4 },
      { ...message("m2", "bot"), seq: 9, kind: "notice" },
    ),
    {
      run_1: run({
        status: "completed",
        tools: { t1: called, t2: { ...pending, seq: 7, status: "called" } },
        questions: [
          {
            request: ask,
            seq: 10,
            answer: { value: {}, actor: { kind: "user", id: "alice" }, seq: 11 },
          },
        ],
      }),
    },
  );
  const at = (seq: number, kind: "message" | "notice" | "result" | "answer", offset = 0) =>
    placeOf(log, { seq, kind, offset });
  expect(at(4, "message")).toEqual({ id: "said-4", past: false });
  expect(at(9, "notice")).toEqual({ id: "said-9", past: false });
  expect(at(11, "answer")).toEqual({ id: "request-q1", past: false });
  // A result, and whether its words are past the part of it the chat keeps.
  expect(at(6, "result")).toEqual({ id: "said-6", past: false });
  expect(at(6, "result", 17)).toEqual({ id: "said-6", past: true });
  // What the chat doesn't draw: a place of no entry, a kind that isn't that place's, a call
  // that hasn't returned.
  expect(at(99, "message")).toBeNull();
  expect(at(4, "result")).toBeNull();
  expect(at(4, "answer")).toBeNull();
  expect(at(6, "message")).toBeNull();
  expect(at(10, "answer")).toBeNull();
  expect(at(7, "result")).toBeNull();
});
