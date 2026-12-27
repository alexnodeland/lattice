/**
 * The search of a chat's tests' world (portalr ADR-0120): a chat whose log has a message, a call and
 * its result, and a long message, over a stand-in for artifactr's search (artifactr ADR-0121).
 */

import { expect } from "vitest";
import { open, type Serve } from "./app";

const at = (seq: number, actor: unknown, event: unknown) => ({
  type: "event",
  seq,
  id: `evt_${seq}`,
  ts: "2026-10-27T09:00:00Z",
  workspace_id: "notes",
  actor,
  event,
});
export const alice = { kind: "user", id: "alice" };
export const agent = { kind: "agent", id: "agent", run_id: "run_1" };
export const LONG = Array.from({ length: 80 }, (_, line) => `line ${line + 1}`).join("\n\n");
export const LOG = [
  at(1, alice, { type: "thread_created", thread_id: "thr_1", title: "The invoices" }),
  at(2, alice, {
    type: "message_posted",
    thread_id: "thr_1",
    message_id: "m1",
    content: "Please move the invoice files.",
  }),
  at(3, agent, { type: "run_started", run_id: "run_1", thread_id: "thr_1" }),
  at(4, agent, {
    type: "tool_called",
    run_id: "run_1",
    thread_id: "thr_1",
    tool_call_id: "t1",
    tool_name: "read_artifact",
    args_summary: "{}",
  }),
  at(5, agent, {
    type: "tool_returned",
    run_id: "run_1",
    thread_id: "thr_1",
    tool_call_id: "t1",
    tool_name: "read_artifact",
    status: "ok",
    summary: "The invoice total is 4,200 euros.",
  }),
  at(6, agent, {
    type: "message_posted",
    thread_id: "thr_1",
    message_id: "m2",
    content: LONG,
    run_id: "run_1",
  }),
  at(7, agent, { type: "run_ended", run_id: "run_1", thread_id: "thr_1", status: "completed" }),
];

type Hit = Record<string, unknown>;
export const hit = (seq: number, extract: string, matches: number[][], rest: Hit = {}): Hit => ({
  seq,
  kind: "message",
  actor: alice,
  ts: "2026-10-27T09:00:00Z",
  run_id: null,
  tool: null,
  extract,
  matches,
  offset: 0,
  length: extract.length,
  ...rest,
});
export const FILES = hit(2, "Please move the invoice files.", [[16, 23]]);
export const TOTAL = hit(5, "The invoice total is 4,200 euros.", [[4, 11]], {
  kind: "result",
  actor: agent,
  tool: "read_artifact",
  run_id: "run_1",
});
/** A Python string's offsets: the emoji is one place. */
export const EMOJI = hit(2, "😀 moved the invoices.", [[12, 20]]);

interface World {
  /** What the search says of each words, or a function that answers late. */
  readonly says?: (words: string, before: string | null) => Promise<Response> | Response;
  /** What alice may not do. */
  readonly denied?: readonly string[];
}
export const seenSearch: URL[] = [];
let checked = 0;
/** How many times grantr was asked what the reader may do. */
export const asks = () => checked;

export async function chat({ says, denied = [] }: World = {}, log: readonly unknown[] = LOG) {
  seenSearch.length = 0;
  checked = 0;
  const serve: Serve = async (request, path) => {
    if (path === "/grantr/v1/checks") {
      checked += 1;
      const asked: { action: string }[] = await request.json();
      return Response.json(
        asked.map(({ action }) => !(action.startsWith("grantr:") || denied.includes(action))),
      );
    }
    if (path.endsWith("/enabled-integrations")) {
      return Response.json({});
    }
    if (path.endsWith("/search")) {
      const url = new URL(request.url);
      seenSearch.push(url);
      return (
        says?.(url.searchParams.get("q") ?? "", url.searchParams.get("before")) ??
        Response.json({ hits: [FILES], next: null })
      );
    }
    return undefined;
  };
  const opened = await open("/t/acme/w/notes/threads/thr_1", serve, () => null, {
    artifactrLog: log,
  });
  const { screen } = opened;
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "The invoices", exact: true }))
    .toBeVisible();
  const dialog = screen.getByRole("dialog", { name: "Search this chat" });
  const field = dialog.getByRole("searchbox", { name: "Search this chat" });
  return {
    ...opened,
    dialog,
    field,
    /** Open it by the title's menu. */
    fromMenu: async () => {
      await screen.getByRole("button", { name: "The invoices", exact: true }).click();
      await screen.getByRole("menuitem", { name: "Search this chat" }).click();
      await expect.element(dialog).toBeVisible();
    },
  };
}
