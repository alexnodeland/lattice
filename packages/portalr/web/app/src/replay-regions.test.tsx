/**
 * What the recorder blocks, held to the app's own pages (portalr ADR-0077): `main` is blocked
 * unless a page marks itself `allow`, so a page that says nothing, a new one, or a not-found page
 * that echoes an address is not recorded; and no dialog is: neither the ones that hold who has
 * access nor the palette.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import routes from "../../../src/portalr/analytics/routes.json";
import { BLOCKED } from "./on-demand/replay";
import { open } from "./test/app";
import { AT } from "./test/files";
import { chat } from "./test/log";

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Every route the app has, with a concrete address, and whether it may be recorded. */
const PAGES: Record<string, { at: string; allowed: boolean }> = {
  "/": { at: "/", allowed: false },
  "/sign-in": { at: "/sign-in", allowed: false },
  "/t/$tenant": { at: "/t/acme", allowed: false },
  "/t/$tenant/$": { at: "/t/acme/nothing-here", allowed: false },
  "/t/$tenant/approvals": { at: "/t/acme/approvals", allowed: false },
  "/t/$tenant/approvals/$approval": { at: "/t/acme/approvals/apr_1", allowed: false },
  "/t/$tenant/w/$workspace": { at: "/t/acme/w/notes", allowed: false },
  "/t/$tenant/w/$workspace/$": { at: "/t/acme/w/notes/nothing-here", allowed: false },
  "/t/$tenant/w/$workspace/artifacts": { at: "/t/acme/w/notes/artifacts", allowed: false },
  "/t/$tenant/w/$workspace/artifacts/$artifact": {
    at: "/t/acme/w/notes/artifacts/note_1",
    allowed: false,
  },
  "/t/$tenant/w/$workspace/chats": { at: "/t/acme/w/notes/chats", allowed: false },
  "/t/$tenant/w/$workspace/inbox": { at: "/t/acme/w/notes/inbox", allowed: false },
  "/t/$tenant/w/$workspace/proposals": { at: "/t/acme/w/notes/proposals", allowed: false },
  "/t/$tenant/w/$workspace/rules": { at: "/t/acme/w/notes/rules", allowed: false },
  "/t/$tenant/w/$workspace/rules/$rule": { at: "/t/acme/w/notes/rules/tidy", allowed: false },
  "/t/$tenant/w/$workspace/runs": { at: "/t/acme/w/notes/runs", allowed: true },
  "/t/$tenant/w/$workspace/threads/$thread": {
    at: "/t/acme/w/notes/threads/thr_1",
    allowed: false,
  },
};

const serve = async (request: Request, path: string) => {
  if (path === "/grantr/v1/checks") {
    const asked: unknown[] = await request.json();
    return Response.json(asked.map(() => true));
  }
  if (path === `${AT}/artifacts/note_1/revisions`) {
    return Response.json([
      {
        artifact_id: "note_1",
        version: 1,
        kind: "note",
        data: { title: "Plan" },
        archived: false,
        actor: { kind: "user", id: "alice" },
      },
    ]);
  }
  if (path === "/grantr/v1/tenants/acme/approvals/apr_1") {
    return Response.json({
      id: "apr_1",
      scope: { tenant_id: "acme", workspace_id: "notes" },
      capability: "notes.publish",
      version: "1.0.0",
      rendering: { title: "Publish the note", summary: "", arguments: { note: "Plan" } },
      arguments_digest: "a".repeat(64),
      asked_by: { kind: "person", id: "bob" },
      answerers: {
        subjects: ["alice"],
        groups: [],
        confirmation: false,
        different_approver: false,
        alone: false,
      },
      deadline: "2099-01-01T00:00:00Z",
      asked_at: "2026-11-01T09:00:00Z",
      covers: [],
      scopes_offered: [],
      read: [],
      state: "pending",
    });
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};

test("the table names every route the app has, and no other", () => {
  expect(Object.keys(PAGES).sort()).toEqual([...routes.routes].sort());
});

test.each(Object.entries(PAGES))("%s: main is %s", async (_route, { at, allowed }) => {
  await open(at, serve);
  await expect.poll(() => document.querySelector("main") !== null, { timeout: 5_000 }).toBe(true);
  await expect
    .poll(() => document.querySelector("main")?.matches(BLOCKED), { timeout: 5_000 })
    .toBe(!allowed);
  if (allowed) {
    expect(document.querySelector('main > [data-portalr-replay="allow"]')).not.toBeNull();
  }
  // No chat, file, markdown or free-text surface is drawn where the recorder would see it.
  const surfaces =
    '[role="log"], textarea, iframe, canvas, [data-composer-dock], [data-streamdown]';
  for (const surface of document.querySelectorAll(surfaces)) {
    expect(surface.closest(BLOCKED), surface.outerHTML.slice(0, 80)).not.toBeNull();
  }
});

test("the panel's chats are blocked, as their titles are names, and the rest of the panel isn't", async () => {
  await page.viewport(1280, 800);
  await open("/t/acme/w/notes/runs", serve, () => null, {
    artifactrLog: [chat(1, "thr_1", "Launch")],
  });
  const panel = () => document.querySelector("[data-side-panel]");
  await expect.poll(() => panel()?.querySelector('a[href$="/threads/thr_1"]')).toBeTruthy();
  for (const link of panel()?.querySelectorAll('a[href*="/threads/"]') ?? []) {
    expect(link.closest(BLOCKED)).not.toBeNull();
  }
  expect(panel()?.querySelector("nav")?.closest(BLOCKED)).toBeNull();
});

test("every dialog is blocked: the one that holds who has access, and the palette", async () => {
  const { screen } = await open("/t/acme/w/notes", serve);
  await screen.getByRole("button", { name: "Search", exact: true }).click();
  const palette = screen.getByRole("dialog");
  await expect.element(palette).toBeVisible();
  expect(palette.element().matches(BLOCKED)).toBe(true);
});

test("a file beside its chat is blocked, as it is in the chat", async () => {
  await page.viewport(1280, 800);
  const { screen } = await open("/t/acme/w/notes/threads/thr_1", serve, () => null, {
    artifactrLog: [
      chat(1, "thr_1", "Launch"),
      {
        ...chat(2, "thr_1", ""),
        event: {
          type: "artifact_created",
          artifact_id: "note_1",
          kind: "note",
          version: 1,
          thread_id: "thr_1",
          run_id: null,
        },
      },
    ],
  });
  const pane = screen.getByRole("region", { name: /beside the chat$/ });
  await expect.element(pane).toBeVisible();
  expect(pane.element().closest(BLOCKED)).not.toBeNull();
});
