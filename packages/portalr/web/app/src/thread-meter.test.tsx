/**
 * How full a chat is, in the thread page's menu: read when the menu opens and not before, for the
 * model the next message asks for, and never as a message is posted (portalr ADR-0098).
 */

import { afterEach, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { open, type Serve } from "./test/app";

const ALICE = { kind: "user", id: "alice" };
const LOG = [
  [ALICE, { type: "thread_created", thread_id: "thr_1", title: "Launch" }],
  [ALICE, { type: "message_posted", thread_id: "thr_1", message_id: "m1", content: "Plan it" }],
].map(([actor, event], index) => ({
  type: "event",
  seq: index + 1,
  id: `evt_${index + 1}`,
  ts: "2026-10-20T00:00:00Z",
  workspace_id: "notes",
  actor,
  event,
}));

const CONTEXT = "/artifactr/v1/workspaces/notes/threads/thr_1/context";
const MODELS = [
  { id: "default", label: "Default", family: "", local: false, reasoning: false },
  { id: "deep", label: "Deep", family: "anthropic", local: false, reasoning: true },
];

/** The server: every check allowed, the models, and how full the chat is, each read counted. */
function serving() {
  const reads: URL[] = [];
  const serve: Serve = async (request, path) => {
    if (path === "/grantr/v1/checks") {
      const asked: unknown[] = await request.json();
      return Response.json(asked.map(() => true));
    }
    if (path === CONTEXT) {
      reads.push(new URL(request.url));
      return Response.json({
        model: reads.at(-1)?.searchParams.get("model") ?? null,
        fill: {
          basis: "measured",
          estimated_tokens: 0,
          fraction: 0.92,
          used_tokens: 9200,
          window: { tokens: 10_000, source: "operator" },
        },
      });
    }
    if (path === "/portalr/v1/models") {
      return Response.json({ models: MODELS });
    }
    return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
  };
  return { serve, reads };
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

test("the page asks nothing of how full the chat is as it loads or as a message is posted, and says it when the menu opens", async () => {
  const { serve, reads } = serving();
  const { screen } = await open("/t/acme/w/notes/threads/thr_1", serve, () => null, {
    artifactrLog: LOG,
  });
  await expect.element(screen.getByText("Plan it")).toBeVisible();
  await screen.getByRole("textbox", { name: "Message" }).fill("Hello?");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect
    .element(screen.getByRole("log", { name: "Messages" }).getByText("Hello?"))
    .toBeVisible();
  expect(reads).toHaveLength(0);
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await expect
    .element(screen.getByText("Nearly full: 9,200 of 10,000 tokens used (92%) with Default."))
    .toBeVisible();
  expect(reads).toHaveLength(1);
  expect(reads[0]?.searchParams.has("model")).toBe(false);
});

test("it measures against the model this browser remembers for the thread before the composer is touched, and the one chosen after", async () => {
  localStorage.setItem("portalr:model:thr_1", "deep");
  const { serve, reads } = serving();
  const { screen } = await open("/t/acme/w/notes/threads/thr_1", serve, () => null, {
    artifactrLog: LOG,
  });
  await expect.element(screen.getByText("Plan it")).toBeVisible();
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await expect.element(screen.getByText(/^Nearly full: .* with Deep\.$/)).toBeVisible();
  expect(reads.at(-1)?.searchParams.get("model")).toBe("deep");
  await userEvent.keyboard("{Escape}");
  // The composer takes the focus: the models are read, and what is remembered is among them.
  await screen.getByRole("textbox", { name: "Message" }).click();
  const options = screen.getByRole("button", { name: "Chat options: Deep" });
  await expect.element(options).toBeVisible();
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await expect.poll(() => reads.length).toBe(2);
  expect(reads.at(-1)?.searchParams.get("model")).toBe("deep");
  await userEvent.keyboard("{Escape}");
  // The default, chosen, names no model.
  await options.click();
  const said = screen.getByRole("region", { name: "Chat size" });
  await expect.element(said.getByText(/^Nearly full: .* with Deep\.$/)).toBeVisible();
  await screen.getByRole("radio", { name: "Default" }).click();
  await expect.element(said.getByText(/^Nearly full: .* with Default\.$/)).toBeVisible();
  expect(reads.at(-1)?.searchParams.has("model")).toBe(false);
});
