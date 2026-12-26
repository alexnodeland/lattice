/**
 * A workspace as a route, over a stubbed grantr and artifactr stream: it opens without waiting on
 * its integrations when grantr fails them, reads them once, and again when a command is refused
 * as `not_enabled` (portalr ADR-0045).
 */

import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { open } from "./test/app";
import { chat, FLAGS } from "./test/log";

/** How often the page asked grantr for the workspace's integrations. */
const reads = (fetched: { mock: { calls: unknown[][] } }) =>
  fetched.mock.calls.filter(([input]) => new URL((input as Request).url).pathname === FLAGS).length;

afterEach(() => {
  vi.unstubAllGlobals();
});

test("with grantr failing, the workspace opens at once, and its integrations are read once", async () => {
  const started = performance.now();
  const { screen, fetched } = await open("/t/acme/w/notes", async (_request, path) =>
    path === FLAGS ? new Response("upstream gone", { status: 503 }) : undefined,
  );
  await expect
    .element(screen.getByRole("heading", { name: "What should we work on?" }))
    .toBeVisible();
  expect(performance.now() - started).toBeLessThan(1500);
  // The app's query client tries a failed read again after a second: this one isn't.
  await new Promise((waited) => setTimeout(waited, 1500));
  expect(reads(fetched)).toBe(1);
});

test("a command refused as not_enabled reads the workspace's integrations again", async () => {
  const { screen, fetched } = await open(
    "/t/acme/w/notes/chats",
    async (_request, path) => (path === FLAGS ? Response.json({ excalidraw: false }) : undefined),
    (command) => (command.type === "create_thread" ? "not_enabled" : null),
  );
  await expect.poll(() => reads(fetched)).toBe(1);
  await screen.getByRole("button", { name: "Name one first…" }).click();
  await screen.getByRole("textbox", { name: "New chat's name" }).fill("Sketch");
  await screen.getByRole("button", { name: "Start" }).click();
  await expect
    .element(screen.getByText("The chat wasn't started: the server refused it."))
    .toBeVisible();
  await expect.poll(() => reads(fetched)).toBe(2);
});

test("the palette opens by its magnifier or by a key, finds a chat by its title and a place by its name, and gives the focus back", async () => {
  await page.viewport(1280, 800);
  const { screen, router } = await open(
    "/t/acme/w/notes",
    async (_request, path) => (path === FLAGS ? Response.json({}) : undefined),
    () => null,
    { artifactrLog: [chat(1, "thr_1", "Launch"), chat(2, "thr_2", "Invoices")] },
  );
  // The magnifier beside the switcher opens the palette, and so does "/" (portalr ADR-0105); its
  // field finds a chat by its title, Enter goes to it, and Escape gives the focus back.
  const magnifier = screen.getByRole("button", { name: "Search", exact: true });
  await expect.element(magnifier).toHaveAttribute("aria-expanded", "false");
  // Held as the element: while the palette is open the page behind it is out of the
  // accessibility tree, the magnifier with it.
  const trigger = magnifier.element();
  await magnifier.click();
  const field = screen.getByRole("combobox", { name: "Search or go to" });
  await expect.element(field).toBeVisible();
  expect(trigger.getAttribute("aria-expanded")).toBe("true");
  await expect.element(field).toHaveFocus();
  await field.fill("inv");
  await expect
    .element(screen.getByRole("option", { name: "Invoices" }))
    .toHaveAttribute("aria-selected", "true");
  // Its groups are named, each by exactly its heading, and a choice is followed by a click as by
  // Enter.
  await expect.element(screen.getByRole("group", { name: "Chats" })).toBeVisible();
  await field.fill("");
  const groups = [...document.querySelectorAll('[role="listbox"] fieldset')];
  expect(groups.length).toBeGreaterThan(1);
  for (const group of groups) {
    const ids = (group.getAttribute("aria-labelledby") ?? "").split(/\s+/);
    expect(ids).toHaveLength(1);
    const heading = document.getElementById(ids[0] ?? "");
    expect(heading?.textContent).toBe(group.querySelector("div")?.textContent);
  }
  await expect.element(screen.getByRole("group", { name: "Go to" })).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(magnifier).toHaveFocus();
  await magnifier.click();
  await screen.getByRole("combobox", { name: "Search or go to" }).fill("automations");
  await screen.getByRole("option", { name: "Automations" }).click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes/rules");
  await router.navigate({
    to: "/t/$tenant/w/$workspace",
    params: { tenant: "acme", workspace: "notes" },
  });
  (document.activeElement as HTMLElement).blur();
  // "/" opens it from the page, never with Ctrl held.
  await userEvent.keyboard("{Control>}/{/Control}");
  expect(screen.getByRole("combobox").elements()).toHaveLength(0);
  (document.activeElement as HTMLElement).blur();
  await userEvent.keyboard("/");
  await expect.element(screen.getByRole("combobox", { name: "Search or go to" })).toHaveFocus();
  await userEvent.keyboard("inv{Enter}");
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes/threads/thr_2");
});

test("the palette lists the connected apps grantr says are on, and opens each in a new tab, apart (portalr ADR-0088)", async () => {
  const opened = vi.spyOn(window, "open").mockReturnValue(null);
  const { screen } = await open(
    "/t/acme/w/notes",
    async (_request, path) =>
      path === FLAGS
        ? Response.json({ "tracker:plane": true, "tracker:vikunja": false })
        : undefined,
    () => null,
    {
      links: {
        "tracker:plane": "http://127.0.0.1:8090/",
        "tracker:vikunja": "http://127.0.0.1:3456/",
      },
    },
  );
  await screen.getByRole("button", { name: "Search", exact: true }).click();
  const apps = screen.getByRole("group", { name: "Connected apps" });
  await expect.element(apps).toBeVisible();
  await expect.element(apps.getByRole("option")).toHaveLength(1);
  // Vikunja is off in this workspace: its link is never shown, though the deployment names it.
  expect(screen.getByRole("option", { name: /Vikunja/ }).elements()).toHaveLength(0);
  const field = screen.getByRole("combobox", { name: "Search or go to" });
  await field.fill("plane");
  await expect
    .element(screen.getByRole("option", { name: /^Open Plane\b.*opens in a new tab$/ }))
    .toHaveAttribute("aria-selected", "true");
  await userEvent.keyboard("{Enter}");
  expect(opened).toHaveBeenCalledWith("http://127.0.0.1:8090/", "_blank", "noopener,noreferrer");
  // The palette closes as it opens the app.
  await expect.poll(() => document.querySelector('[role="combobox"]')).toBeNull();
  opened.mockRestore();
});

test("before grantr answers, or where it can't, no connected app is listed, not even one on by default", async () => {
  const { screen } = await open(
    "/t/acme/w/notes",
    async (_request, path) =>
      path === FLAGS ? new Response("upstream gone", { status: 503 }) : undefined,
    () => null,
    { links: { "tracker:plane": "http://127.0.0.1:8090/" } },
  );
  await screen.getByRole("button", { name: "Search", exact: true }).click();
  await expect.element(screen.getByRole("group", { name: "Go to" })).toBeVisible();
  expect(screen.getByRole("group", { name: "Connected apps" }).elements()).toHaveLength(0);
});
