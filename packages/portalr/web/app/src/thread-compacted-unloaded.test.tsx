/** What draws a compaction's summary can't be loaded, as offline: its dialog says so, in a sentence. */

import { afterEach, expect, test, vi } from "vitest";
import { open, type Serve } from "./test/app";

// Every add-on fails to load, as `useLoaded` says once a browser refuses a chunk it can't fetch;
// that it does is ui's `on-demand.test.ts`'s.
const retry = vi.hoisted(() => vi.fn());
vi.mock(import("@portalr/ui"), async (original) => ({
  ...(await original()),
  retry,
  useLoaded: () => ({
    module: null,
    failed: true,
    error: new TypeError("Failed to fetch dynamically imported module"),
  }),
}));

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

const serve: Serve = async (request, path) => {
  if (path === "/grantr/v1/checks") {
    const checks: unknown[] = await request.json();
    return Response.json(checks.map(() => true));
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};

const at = (seq: number, event: unknown) => ({
  ...{ type: "event", seq, id: `evt_${seq}`, ts: "2026-10-20T09:30:00Z", workspace_id: "notes" },
  ...{ actor: { kind: "user", id: "alice" }, event },
});

test("a summary whose part doesn't load says so, with a way to try again", async () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  const { screen } = await open("/t/acme/w/notes/threads/thr_1", serve, () => null, {
    artifactrLog: [
      at(1, { type: "thread_created", thread_id: "thr_1", title: "Launch" }),
      at(2, {
        ...{ type: "thread_compacted", thread_id: "thr_1", compaction_id: "cmp_1" },
        summarizes_to: "run_2",
      }),
    ],
  });
  await screen.getByRole("button", { name: "Older messages are summarized for the agent" }).click();
  const dialog = screen.getByRole("dialog", { name: "Summary for the agent" });
  await expect.element(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByRole("button", { name: "Try again" }).click();
  expect(retry).toHaveBeenCalledOnce();
});
