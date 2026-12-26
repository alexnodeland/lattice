/**
 * A message to a chat that is too full for it, on the thread's page (portalr ADR-0101): the words
 * stay in the box, a card says why with the ways out that the server names, and nothing is sent
 * again by itself.
 */

import { afterEach, expect, test, vi } from "vitest";
import { type Answer, deliver, open, type Serve } from "./test/app";

const ALICE = { kind: "user", id: "alice" };
const at = (seq: number, event: unknown) => ({
  ...{ type: "event", seq, id: `evt_${seq}`, ts: "2026-10-20T00:00:00Z", workspace_id: "notes" },
  ...{ actor: ALICE, event },
});
const LOG = [
  at(1, { type: "thread_created", thread_id: "thr_1", title: "Launch" }),
  at(2, { type: "message_posted", thread_id: "thr_1", message_id: "m1", content: "Plan it" }),
];

const FULL = {
  ...{ type: "invalid_state", message: "thread thr_1 is full", reason: "thread_full" },
  ...{ thread_id: "thr_1", model: null, used_tokens: 122_000, message_tokens: 1500 },
  ...{ reply_tokens: 8000, maximum_tokens: 128_000, needed_tokens: 131_500 },
  ...{ ceiling_tokens: 128_000, compacting: true, ways: ["compact"] },
};

const MODELS = [
  { id: "default", label: "Default", family: "", local: false, reasoning: false, window: null },
  { id: "deep", label: "Deep", family: "anthropic", local: false, reasoning: true, window: null },
];

const serve: Serve = async (request, path) => {
  if (path === "/grantr/v1/checks") {
    const asked: unknown[] = await request.json();
    return Response.json(asked.map(() => true));
  }
  if (path === "/portalr/v1/models") {
    return Response.json({ models: MODELS });
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};

type Command = Parameters<Answer>[0] & Readonly<Record<string, unknown>>;

/** The thread's page, over a chat that is too full until it is compacted. */
async function chat(answer?: (command: Command, full: boolean) => ReturnType<Answer> | undefined) {
  const sent: Command[] = [];
  let full = true;
  const { screen, ...more } = await open(
    "/t/acme/w/notes/threads/thr_1",
    serve,
    (command) => {
      sent.push(command);
      const answered = answer?.(command, full);
      if (answered !== undefined) {
        return answered;
      }
      if (command.type === "compact_thread") {
        full = false;
      }
      return command.type === "post_message" && full ? FULL : null;
    },
    { artifactrLog: LOG },
  );
  const box = screen.getByRole("textbox", { name: "Message" });
  await expect.element(box).toBeVisible();
  const say = async (words: string) => {
    await box.fill(words);
    await screen.getByRole("button", { name: "Send", exact: true }).click();
  };
  return { screen, sent, box, say, ...more };
}

const CARD = /^This chat is full: 122,000 of 128,000 tokens used with Default, and your message/;

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

test("a message refused as the chat is full stays in the box, with one card that says why", async () => {
  const { screen, box, say } = await chat();
  await say("What is left?");
  const card = screen.getByRole("alert");
  await expect.element(card.getByText(CARD)).toBeVisible();
  expect(card.elements()).toHaveLength(1);
  await expect.element(box).toHaveValue("What is left?");
  // It is on its way no longer.
  expect(screen.getByRole("log", { name: "Messages" }).element().textContent).not.toContain(
    "What is left?",
  );
});

test("compacted from the card, the focus is back on the words, which are sent as the person says", async () => {
  const { screen, sent, box, say } = await chat();
  await say("What is left?");
  await screen.getByRole("button", { name: "Compact" }).click();
  await expect.element(screen.getByText(/^The chat was compacted\./)).toBeVisible();
  expect(sent.at(-1)).toEqual({ type: "compact_thread", thread_id: "thr_1" });
  await expect.element(box).toHaveFocus();
  await expect.element(box).toHaveValue("What is left?");
  expect(sent.filter(({ type }) => type === "post_message")).toHaveLength(1);
  await screen.getByRole("button", { name: "Send", exact: true }).click();
  await expect.element(box).toHaveValue("");
  await expect.poll(() => screen.getByText(/^The chat was compacted\./).elements()).toHaveLength(0);
});

test.each([
  ["compacts it", { type: "thread_compacted", thread_id: "thr_1", compaction_id: "cmp_1" }],
  [
    "changes its limits",
    { type: "thread_setting_changed", thread_id: "thr_1", key: "context-max", value: 200_000 },
  ],
])("someone else who %s is said, as there may be room", async (_case, event) => {
  const { screen, say } = await chat();
  await say("What is left?");
  await expect.element(screen.getByRole("alert").getByText(CARD)).toBeVisible();
  deliver(at(3, event));
  await expect.element(screen.getByText(/^This chat has changed since/)).toBeVisible();
  expect(screen.getByRole("alert").elements()).toHaveLength(0);
});

test("refused again, the card says it anew, and its ways are open again", async () => {
  const { screen, say } = await chat((command) =>
    command.type === "compact_thread" ? null : undefined,
  );
  await say("What is left?");
  await expect.element(screen.getByRole("alert").getByText(CARD)).toBeVisible();
  deliver(at(3, { type: "thread_compacted", thread_id: "thr_1", compaction_id: "cmp_1" }));
  await expect.element(screen.getByText(/^This chat has changed since/)).toBeVisible();
  await screen.getByRole("button", { name: "Send", exact: true }).click();
  await expect.element(screen.getByRole("alert").getByText(CARD)).toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Compact" })).toBeEnabled();
});

test("a new chat starts with the words, which are no longer this one's", async () => {
  const { screen, say } = await chat();
  await say("What is left?");
  await screen.getByRole("alert").getByRole("link", { name: "New chat" }).click();
  await expect
    .element(screen.getByRole("heading", { name: "What should we work on?" }))
    .toBeVisible();
  const box = screen.getByRole("textbox", { name: "Message" });
  await expect.element(box).toHaveValue("What is left?");
  await expect.element(box).toHaveFocus();
  expect(Object.keys(sessionStorage)).toEqual(["portalr:draft:acme/alice/notes"]);
});

test("another model chosen may read more, so the card goes", async () => {
  const { screen, say } = await chat();
  await say("What is left?");
  await expect.element(screen.getByRole("alert").getByText(CARD)).toBeVisible();
  await screen.getByRole("button", { name: /^Chat options/ }).click();
  await screen.getByRole("radio", { name: "Deep" }).click();
  await expect.poll(() => screen.getByRole("alert").elements()).toHaveLength(0);
});

test("a message refused for another reason has no card: the composer says it", async () => {
  const { screen, say } = await chat((command) =>
    command.type === "post_message" ? "forbidden" : undefined,
  );
  await say("What is left?");
  await expect
    .element(screen.getByRole("alert"))
    .toHaveTextContent("That wasn't done: the server refused it.");
});

test("a message whose answer never came, refused as it is sent again, stays to be sent once there is room", async () => {
  let closes = true;
  const { screen, say } = await chat((command) =>
    command.type === "post_message" && closes ? "close" : undefined,
  );
  await say("What is left?");
  closes = false;
  await screen.getByRole("button", { name: "Connect now" }).click();
  const again = screen.getByRole("button", { name: "Send again" });
  await again.click();
  await expect.element(screen.getByRole("alert").getByText(CARD)).toBeVisible();
  // No box has its words: they stay in the thread, with the way to send them.
  await expect
    .element(screen.getByRole("log", { name: "Messages" }).getByText("What is left?"))
    .toBeVisible();
  await screen.getByRole("button", { name: "Compact" }).click();
  await expect.element(screen.getByText(/^The chat was compacted\./)).toBeVisible();
  await again.click();
  await expect.poll(() => again.elements()).toHaveLength(0);
});
