/**
 * The app's frame on a wide window (portalr ADR-0105): a panel with the places, what waits counted
 * on Inbox, the chats at hand, and the way to a new one; folded away, and back; and the tenant's
 * own frame.
 */

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import type { RenderResult } from "vitest-browser-react";
import { deliver, open } from "./test/app";
import { at, chat, paused, proposed, serve, started } from "./test/log";

beforeEach(() => page.viewport(1280, 800));
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

const LOG = [
  chat(1, "thr_1", "Launch"),
  chat(2, "thr_2", "Invoices"),
  chat(3, "thr_3", ""),
  started(4, "run_1", "thr_1"),
  paused(5, "run_1", "thr_1", ["question", "approval"]),
  started(6, "run_2", "thr_2"),
  // A turn in a chat the stream never showed the reader: not theirs to open, so not counted.
  started(7, "run_3", "thr_hidden"),
  paused(8, "run_3", "thr_hidden", ["question"]),
  proposed(9, "prop_1"),
];
const places = (screen: RenderResult) => screen.getByRole("navigation", { name: "Places" });
const current = () =>
  [...document.querySelectorAll('[data-side-panel] [aria-current="page"]')].map(
    (link) => link.textContent,
  );

test("the panel has the places, Inbox counting what waits: each question, each approval and each open proposal", async () => {
  const { screen, router } = await open("/t/acme/w/notes", serve, () => null, {
    artifactrLog: LOG,
  });
  const inbox = places(screen).getByRole("link", { name: "Inbox 3 waiting for you" });
  await expect.element(inbox).toBeVisible();
  expect(
    places(screen)
      .getByRole("link")
      .elements()
      .map((link) => link.getAttribute("href")),
  ).toEqual(["", "/inbox", "/artifacts", "/rules"].map((place) => `/t/acme/w/notes${place}`));
  expect(current()).toEqual(["Home"]);
  await inbox.click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes/inbox");
  await expect.poll(current).toHaveLength(1);
  await expect.element(inbox).toHaveAttribute("aria-current", "page");
});

test("the chats at hand are the newest first, those that wait and those at work marked, with every chat a link away", async () => {
  const { screen } = await open("/t/acme/w/notes/threads/thr_2", serve, () => null, {
    artifactrLog: LOG,
  });
  const chats = screen.getByRole("list", { name: "Chats" });
  await expect.element(chats.getByRole("link")).toHaveLength(4);
  const names = chats
    .getByRole("link")
    .elements()
    .map((link) => link.textContent);
  expect(names[0]).toMatch(/^Invoices.*working/i);
  expect(names[1]).toMatch(/^Launch.*waiting/i);
  expect(names.slice(2)).toEqual(["Untitled", "All chats"]);
  await expect
    .element(chats.getByRole("link", { name: /^Invoices/ }))
    .toHaveAttribute("aria-current", "page");
  await expect
    .element(chats.getByRole("link", { name: "All chats" }))
    .toHaveAttribute("href", "/t/acme/w/notes/chats");
});

test("a chat read here that has moved on since is told apart, until it is read again", async () => {
  localStorage.setItem("portalr:seen:acme/notes", JSON.stringify({ thr_1: 1, thr_2: 2 }));
  const { screen } = await open("/t/acme/w/notes", serve, () => null, {
    artifactrLog: LOG.slice(0, 2),
  });
  const link = screen.getByRole("list", { name: "Chats" }).getByRole("link", { name: /^Launch/ });
  await expect.element(link).toHaveAccessibleName("Launch");
  deliver(
    at(3, { type: "message_posted", thread_id: "thr_1", message_id: "m1", content: "Is it on?" }),
  );
  await expect.element(link).toHaveAccessibleName(/^Launch.*since you read it/);
  // Read here, in this tab: no other tab has to say so.
  await link.click();
  await expect.element(link).toHaveAccessibleName("Launch");
});

test("a new chat starts on Home with the words in focus, however often it is asked for", async () => {
  const { screen, router } = await open("/t/acme/w/notes/artifacts", serve, () => null, {
    artifactrLog: LOG,
  });
  const start = screen.getByRole("link", { name: "New chat" });
  await start.click();
  const words = screen.getByRole("textbox", { name: "Message" });
  await expect.element(words).toHaveFocus();
  expect(router.state.location.pathname).toBe("/t/acme/w/notes");
  (document.activeElement as HTMLElement).blur();
  await start.click();
  await expect.element(words).toHaveFocus();
  // The link starts something: it is never the page shown.
  expect(current()).toEqual(["Home"]);
});

test("what is inside a place marks it, and the page has no breadcrumb", async () => {
  const RULE = '{"name":"tidy","when":{"filter":{}},"then":{"action":"notify"}}';
  const reading = async (request: Request, path: string) => {
    if (path.endsWith("/rules/tidy")) {
      // As text: a rule's `then` is its action, which an object literal can't name safely.
      return new Response(`{"origin":"code","version":null,"rule":${RULE}}`, {
        headers: { "content-type": "application/json" },
      });
    }
    if (path.endsWith("/artifacts/note_1/revisions")) {
      const data = { title: "Spend", as_of: "2026-10-22T00:00:00Z", panels: [] };
      const made = { artifact_id: "note_1", version: 1, kind: "dashboard", data };
      return Response.json([{ ...made, archived: false, actor: { kind: "user", id: "alice" } }]);
    }
    return serve(request, path);
  };
  for (const [path, place] of [
    ["artifacts/note_1", "Files"],
    ["rules/tidy", "Automations"],
    // The runs have no place of their own yet: they are what the automations did.
    ["runs", "Automations"],
  ] as const) {
    const { screen } = await open(`/t/acme/w/notes/${path}`, reading);
    await expect
      .element(places(screen).getByRole("link", { name: place }))
      .toHaveAttribute("aria-current");
    expect(screen.getByRole("navigation", { name: "Breadcrumb" }).elements()).toHaveLength(0);
    screen.unmount();
  }
});

test("folded away, the panel leaves a way back, the search and a new chat, and stays so on the next page", async () => {
  const { screen, router } = await open("/t/acme/w/notes", serve, () => null, {
    artifactrLog: LOG,
  });
  await screen.getByRole("button", { name: "Hide the panel" }).click();
  expect(document.querySelector("[data-side-panel]")).toBeNull();
  const bar = screen.getByRole("banner");
  await expect.element(bar.getByRole("link", { name: "New chat" })).toBeVisible();
  await expect.element(bar.getByRole("button", { name: "Search", exact: true })).toBeVisible();
  await router.navigate({
    to: "/t/$tenant/w/$workspace/chats",
    params: { tenant: "acme", workspace: "notes" },
  });
  await expect.element(screen.getByRole("heading", { level: 1, name: "Chats" })).toBeVisible();
  expect(document.querySelector("[data-side-panel]")).toBeNull();
  await screen.getByRole("button", { name: "Show the panel" }).click();
  await expect.element(places(screen)).toBeVisible();
});

test("narrower, with a mouse, the panel opens over the page and closes as a place is chosen", async () => {
  await page.viewport(800, 800);
  const { screen, router } = await open("/t/acme/w/notes", serve, () => null, {
    artifactrLog: LOG,
  });
  // No tabs: a phone is a narrow window with a finger for a pointer.
  expect(document.querySelector("[data-tab-bar]")).toBeNull();
  await screen.getByRole("button", { name: "Show the panel" }).click();
  await screen
    .getByRole("dialog", { name: "Navigation" })
    .getByRole("link", { name: "Files" })
    .click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes/artifacts");
  await expect.poll(() => document.querySelector("[data-side-panel]")).toBeNull();
  await userEvent.keyboard("{Escape}");
});

test("outside a workspace the places are the tenant's: its workspaces, and the approvals of them all", async () => {
  const { screen, router } = await open("/t/acme", serve);
  await expect.element(screen.getByRole("heading", { level: 1, name: "acme" })).toBeVisible();
  const [workspaces, approvals] = ["Workspaces", "Approvals"].map((name) =>
    places(screen).getByRole("link", { name }),
  );
  await expect.element(workspaces as never).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("list", { name: "Chats" }).elements()).toHaveLength(0);
  expect(screen.getByRole("button", { name: "Search", exact: true }).elements()).toHaveLength(0);
  await screen
    .getByRole("list", { name: "Workspaces" })
    .getByRole("link", { name: "notes" })
    .click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes");
  await router.navigate({ to: "/t/$tenant/approvals", params: { tenant: "acme" } });
  await expect.element(approvals as never).toHaveAttribute("aria-current", "page");
});
