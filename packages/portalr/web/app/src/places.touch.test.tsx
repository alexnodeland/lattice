/**
 * On a phone, a narrow window with a finger for a pointer, a workspace's places are tabs along the
 * window's foot (portalr ADR-0105): Home has the account, the workspace and the search at its top,
 * Chats the search as a field, and a chat, a task of its own, neither: its composer and what it
 * asks hold the foot, and its way back is at its top, with what waits elsewhere counted beside it.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import type { RenderResult } from "vitest-browser-react";
import { open } from "./test/app";
import { chat, FLAGS, paused, serve, started } from "./test/log";
import { APPROVAL, serve as notes } from "./test/notes";

const HOME = "/t/acme/w/notes";
const LOG = Array.from({ length: 12 }, (_, n) => chat(n + 1, `thr_${n}`, `Chat ${n}`));

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

const tabs = () => document.querySelector("[data-tab-bar]") as HTMLElement;
const places = (screen: RenderResult) => screen.getByRole("navigation", { name: "Places" });
const search = (screen: RenderResult) => screen.getByRole("combobox", { name: "Search or go to" });

for (const width of [320, 375, 390, 430]) {
  test(`at ${width}px the five places are along the foot, the current one marked, each a finger's size, and the last chat ends above them`, async () => {
    await page.viewport(width, 667);
    const { screen } = await open(`${HOME}/chats`, serve, () => null, {
      artifactrLog: [
        ...LOG,
        started(13, "run_1", "thr_3"),
        paused(14, "run_1", "thr_3", ["question"]),
      ],
    });
    const links = places(screen).getByRole("link");
    await expect.element(links).toHaveLength(5);
    await expect
      .element(places(screen).getByRole("link", { name: "Inbox 1 waiting for you" }))
      .toBeVisible();
    expect(links.elements().map((link) => link.getAttribute("href"))).toEqual(
      ["", "/chats", "/inbox", "/artifacts", "/rules"].map((place) => `${HOME}${place}`),
    );
    expect(
      links
        .elements()
        .filter((link) => link.hasAttribute("aria-current"))
        .map((link) => link.textContent?.trim()),
    ).toEqual(["Chats"]);
    // A phone has no panel, and no pill to bring one back.
    expect(document.querySelector("[data-side-panel]")).toBeNull();
    expect(screen.getByRole("button", { name: "Show the panel" }).elements()).toHaveLength(0);
    window.scrollTo(0, document.documentElement.scrollHeight);
    const last = screen.getByRole("link", { name: "Chat 0", exact: true });
    await expect
      .poll(
        () => last.element().getBoundingClientRect().bottom <= tabs().getBoundingClientRect().top,
      )
      .toBe(true);
    for (const target of links.elements()) {
      const box = target.getBoundingClientRect();
      expect(box.height).toBeGreaterThanOrEqual(44);
      expect(box.width).toBeGreaterThanOrEqual(44);
      // Its word is whole: not cut, and not past the tab's side.
      const word = target.querySelector("span") as HTMLElement;
      expect(word.scrollWidth).toBeLessThanOrEqual(word.clientWidth);
    }
  });
}

test("Home has the account, the workspace and the search at its top, and its words above the places", async () => {
  await page.viewport(375, 667);
  const { screen } = await open(HOME, serve, () => null, { artifactrLog: LOG });
  const top = screen.getByRole("banner");
  await expect.element(top.getByRole("button", { name: /^Account/ })).toBeVisible();
  await expect.element(top.getByRole("button", { name: "Workspace: acme, notes" })).toBeVisible();
  await expect.element(top.getByRole("button", { name: "Search", exact: true })).toBeVisible();
  const words = screen.getByRole("textbox", { name: "Message" }).element();
  await expect
    .poll(() => {
      const box = words.getBoundingClientRect();
      const hit = document.elementFromPoint(box.left + 20, box.top + 10);
      return box.bottom <= tabs().getBoundingClientRect().top && words.contains(hit);
    })
    .toBe(true);
});

test("a new chat from Chats is Home with the words in focus, and the chats keep the search as a field", async () => {
  await page.viewport(375, 667);
  const { screen, router } = await open(`${HOME}/chats`, serve, () => null, { artifactrLog: LOG });
  // The title keeps its whole word, on the link's line.
  const title = screen.getByRole("heading", { level: 1, name: "Chats" });
  await expect.element(title).toBeVisible();
  expect(title.element().getBoundingClientRect().height).toBeLessThan(48);
  const field = screen.getByRole("button", { name: "Search chats and files" });
  await field.click();
  await expect.element(search(screen)).toHaveFocus();
  await userEvent.keyboard("{Escape}");
  await expect.element(field).toHaveFocus();
  await screen.getByRole("link", { name: "New chat" }).click();
  await expect.element(screen.getByRole("textbox", { name: "Message" })).toHaveFocus();
  expect(router.state.location.pathname).toBe(HOME);
});

test("the search holds the window's foot; Close and Escape give the focus back to what opened it", async () => {
  await page.viewport(375, 667);
  const { screen, router } = await open(HOME, serve, () => null, { artifactrLog: LOG });
  const magnifier = screen.getByRole("button", { name: "Search", exact: true });
  await expect.element(magnifier).toBeVisible();
  const trigger = magnifier.element() as HTMLElement;
  for (const leave of ["Close", "Escape"] as const) {
    trigger.click();
    await expect.element(search(screen)).toHaveFocus();
    const popup = search(screen).element().closest("[data-docked]") as HTMLElement;
    expect(Math.round(popup.getBoundingClientRect().bottom)).toBe(window.innerHeight);
    if (leave === "Close") {
      await screen.getByRole("button", { name: "Close" }).click();
    } else {
      await userEvent.keyboard("{Escape}");
    }
    await expect.element(screen.getByRole("combobox")).not.toBeInTheDocument();
    await expect.poll(() => document.activeElement).toBe(trigger);
  }
  trigger.click();
  await search(screen).fill("Chat 3");
  await screen.getByRole("option", { name: "Chat 3" }).click();
  await expect.poll(() => router.state.location.pathname).toBe(`${HOME}/threads/thr_3`);
});

test("a chat has no tabs: its approval holds the foot, uncovered, and its way back is at the top, beside what waits", async () => {
  await page.viewport(375, 667);
  const { screen, router } = await open(
    `${HOME}/threads/thr_1`,
    notes,
    () => null,
    APPROVAL(undefined),
  );
  const approve = screen.getByRole("button", { name: "Approve" });
  await expect.element(approve).toBeInTheDocument();
  expect(tabs()).toBeNull();
  const top = screen.getByRole("banner");
  await expect.element(top.getByRole("button", { name: "Search", exact: true })).toBeVisible();
  await expect
    .element(top.getByRole("link", { name: "Inbox 1 waiting for you" }))
    .toHaveAttribute("href", `${HOME}/inbox`);
  window.scrollTo(0, 0);
  await expect
    .poll(() => {
      const box = approve.element().getBoundingClientRect();
      const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      return box.bottom <= window.innerHeight && approve.element().contains(hit);
    })
    .toBe(true);
  await top.getByRole("link", { name: "All chats" }).click();
  await expect.poll(() => router.state.location.pathname).toBe(`${HOME}/chats`);
  await expect.element(places(screen)).toBeVisible();
});

test("with the keyboard up, the places give way, and nothing of them covers the words", async () => {
  await page.viewport(375, 667);
  const { screen } = await open(HOME, serve, () => null, { artifactrLog: LOG });
  await expect.element(places(screen)).toBeVisible();
  document.documentElement.dataset.keyboard = "";
  try {
    expect(getComputedStyle(tabs()).display).toBe("none");
  } finally {
    delete document.documentElement.dataset.keyboard;
  }
});

const real = window.visualViewport;

test("the docked search sits on the on-screen keyboard, its field never under it", async () => {
  await page.viewport(375, 667);
  const viewport = new EventTarget() as EventTarget & { height: number; offsetTop: number };
  viewport.height = window.innerHeight;
  viewport.offsetTop = 0;
  Object.defineProperty(window, "visualViewport", { value: viewport, configurable: true });
  try {
    const { screen } = await open(`${HOME}/chats`, serve, () => null, { artifactrLog: LOG });
    await screen.getByRole("button", { name: "Search chats and files" }).click();
    await expect.element(search(screen)).toHaveFocus();
    viewport.height = window.innerHeight - 300;
    viewport.dispatchEvent(new Event("resize"));
    const popup = search(screen).element().closest("[data-docked]") as HTMLElement;
    await expect
      .poll(() => Math.round(popup.getBoundingClientRect().bottom))
      .toBe(window.innerHeight - 300);
    expect(search(screen).element().getBoundingClientRect().bottom).toBeLessThanOrEqual(
      window.innerHeight - 300,
    );
  } finally {
    Object.defineProperty(window, "visualViewport", { value: real, configurable: true });
  }
});

test("docked, the search's empty field shows the connected apps that are on, under the places, each a finger's size (portalr ADR-0088)", async () => {
  await page.viewport(375, 667);
  const { screen } = await open(
    HOME,
    async (request, path) =>
      path === FLAGS ? Response.json({ "tracker:plane": true }) : serve(request, path),
    () => null,
    { artifactrLog: LOG, links: { "tracker:plane": "http://127.0.0.1:8090/" } },
  );
  await screen.getByRole("button", { name: "Search", exact: true }).click();
  const apps = screen.getByRole("group", { name: "Connected apps" });
  await expect.element(apps).toBeVisible();
  const groups = [...document.querySelectorAll('[role="listbox"] fieldset')];
  expect(groups.indexOf(apps.element() as HTMLFieldSetElement)).toBeGreaterThan(
    groups.indexOf(screen.getByRole("group", { name: "Go to" }).element() as HTMLFieldSetElement),
  );
  const plane = apps.getByRole("option", { name: /^Open Plane.*opens in a new tab$/ });
  await expect.element(plane).toBeVisible();
  expect(plane.element().getBoundingClientRect().height).toBeGreaterThanOrEqual(36);
});

test("outside a workspace a phone has the tenant's places along its foot, and the account at its top", async () => {
  await page.viewport(375, 667);
  const { screen, router } = await open("/t/acme", serve);
  await expect
    .element(places(screen).getByRole("link", { name: "Workspaces" }))
    .toHaveAttribute("aria-current", "page");
  await expect
    .element(screen.getByRole("banner").getByRole("button", { name: /^Account/ }))
    .toBeVisible();
  await places(screen).getByRole("link", { name: "Approvals" }).click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/approvals");
});
