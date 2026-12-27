/**
 * Chats, every chat of the workspace (portalr ADR-0105): the newest first, each with who spoke
 * last, what they said and when, which tells two of one title apart; by state, the view kept in
 * its address; what has moved since it was read here in bold, until all is marked as read; and a
 * chat started by its name.
 */

import { afterEach, expect, test, vi } from "vitest";
import type { RenderResult } from "vitest-browser-react";
import { open } from "./test/app";
import { agent, at, chat, paused, serve, started } from "./test/log";

const CHATS = "/t/acme/w/notes/chats";
const SEEN = "portalr:seen:acme/notes";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

const minutes = (count: number) => new Date(Date.now() - count * 60_000).toISOString();
const said = (seq: number, thread: string, content: string, ts = minutes(2), actor?: unknown) =>
  at(seq, { type: "message_posted", thread_id: thread, message_id: `m${seq}`, content }, actor, ts);
/** The page's own list: the panel beside it has one of the same name. */
const rows = (screen: RenderResult) =>
  screen.getByRole("main").getByRole("list", { name: "Chats" }).getByRole("listitem");

test("chats of one title are told apart by who spoke last, what they said, and when", async () => {
  const { screen } = await open(CHATS, serve, () => null, {
    artifactrLog: [
      chat(1, "thr_1", "Lisbon offsite"),
      chat(2, "thr_2", "Lisbon offsite"),
      said(3, "thr_1", "# Book the **flights**\n\nfor twelve", minutes(70)),
      said(4, "thr_2", "The dietary form is ready.", minutes(5), agent("run_1")),
    ],
  });
  // The most recently active first.
  await expect
    .element(rows(screen).nth(0))
    .toMatchTextContent(/Assistant: The dietary form is ready\.5 minutes ago$/);
  await expect.element(rows(screen).nth(1)).toMatchTextContent(/You: Book the flights1 hour ago$/);
  // Read with the link, as its description.
  await expect
    .element(rows(screen).nth(1).getByRole("link", { name: "Lisbon offsite" }))
    .toHaveAccessibleDescription("You: Book the flights");
});

test("a row's second line holds up: right to left, emoji, long, empty, and a time ahead of the clock", async () => {
  const { screen } = await open(CHATS, serve, () => null, {
    artifactrLog: [
      chat(1, "thr_a", "رحلة لشبونة"),
      said(2, "thr_a", "احجز الرحلات يوم الاثنين"),
      chat(3, "thr_b", "Emoji"),
      said(4, "thr_b", "🎉 Booked ✈️"),
      chat(5, "thr_c", "Long"),
      said(6, "thr_c", "Book ".repeat(200)),
      chat(7, "thr_d", "Empty"),
      said(8, "thr_d", "```\n\n```"),
      chat(9, "thr_e", ""),
      // A server clock a little fast: the time is never in the future.
      said(10, "thr_e", "Ahead", new Date(Date.now() + 5 * 60_000).toISOString()),
    ],
  });
  const row = (name: string) => rows(screen).filter({ hasText: name });
  await expect.element(row("رحلة لشبونة")).toMatchTextContent(/You: احجز الرحلات يوم الاثنين/);
  await expect.element(row("Emoji")).toMatchTextContent(/You: 🎉 Booked ✈️/u);
  // A long one is capped by its title's length, and its time still shows, inside the row.
  const long = row("Long").element();
  expect(long.textContent).toContain("…");
  expect(long.textContent).toMatch(/minutes ago$/);
  const time = long.querySelector("time") as HTMLElement;
  expect(time.getBoundingClientRect().right).toBeLessThanOrEqual(
    long.getBoundingClientRect().right,
  );
  // Nothing with words in it is said as an ellipsis.
  await expect.element(row("Empty")).toMatchTextContent(/You: …/);
  // An untitled chat is named as such, and its time ahead of the clock is "now".
  await expect.element(row("Untitled")).toMatchTextContent(/You: Aheadnow$/);
});

const STATES = [
  chat(1, "thr_1", "Launch"),
  chat(2, "thr_2", "Invoices"),
  chat(3, "thr_3", "Garden"),
  started(4, "run_1", "thr_1"),
  started(5, "run_2", "thr_2"),
  paused(6, "run_2", "thr_2", ["question"]),
];

test("the chats are shown by state, counted, the view kept in the address", async () => {
  const { screen, router } = await open(CHATS, serve, () => null, { artifactrLog: STATES });
  await expect.element(rows(screen)).toHaveLength(3);
  await expect.element(screen.getByRole("radio", { name: "All, 3" })).toBeChecked();
  await screen.getByRole("radio", { name: /^Working/ }).click();
  await expect.element(rows(screen)).toHaveLength(1);
  await expect.element(rows(screen).first()).toMatchTextContent(/^Launch.*Working/);
  expect(router.state.location.search).toEqual({ show: "working" });
  await screen.getByRole("radio", { name: /^Needs you/ }).click();
  await expect.element(rows(screen).first()).toMatchTextContent(/^Invoices/);
  expect(router.state.location.search).toEqual({ show: "needs" });
  await screen.getByRole("radio", { name: /^All/ }).click();
  await expect.element(rows(screen)).toHaveLength(3);
  expect(router.state.location.search).toEqual({});
});

test("an address with a state opens on it, and says so where no chat is in it", async () => {
  const { screen } = await open(`${CHATS}?show=needs`, serve, () => null, {
    artifactrLog: STATES.slice(0, 3),
  });
  await expect.element(screen.getByRole("radio", { name: /^Needs you/ })).toBeChecked();
  await expect.element(screen.getByText("None of the chats is in that state.")).toBeVisible();
});

test("a workspace with no chat says where one starts, and shows no states", async () => {
  const { screen } = await open(CHATS, serve);
  await expect.element(screen.getByText("Write to the agent on Home to start one.")).toBeVisible();
  expect(screen.getByRole("radio").elements()).toHaveLength(0);
});

test("a chat that has moved since it was read here is in bold and says so, until all are marked as read", async () => {
  // Invoices was read here at its start; it has a message since. Launch was never opened here.
  localStorage.setItem(SEEN, JSON.stringify({ thr_2: 2 }));
  const { screen } = await open(CHATS, serve, () => null, {
    artifactrLog: [...STATES.slice(0, 2), said(3, "thr_2", "Paid")],
  });
  const moved = rows(screen).getByRole("link", { name: /^Invoices.*changed since you read it$/ });
  await expect.element(moved).toBeVisible();
  const words = rows(screen).first().getByText("You: Paid").element();
  expect(getComputedStyle(words).fontWeight).toBe("500");
  await expect
    .element(rows(screen).getByRole("link", { name: "Launch", exact: true }))
    .toBeVisible();
  const all = screen.getByRole("button", { name: "Mark all as read" });
  await all.click();
  await expect.element(all).not.toBeInTheDocument();
  await expect
    .element(rows(screen).getByRole("link", { name: "Invoices", exact: true }))
    .toBeVisible();
  // Launch, never opened here, stays unknown.
  expect(JSON.parse(localStorage.getItem(SEEN) ?? "")).toEqual({ thr_2: 3 });
});

test("a chat can be named before a word is written in it", async () => {
  const sent: { type: string; thread_id?: string }[] = [];
  const { screen, router } = await open(CHATS, serve, (command) => {
    sent.push(command);
    return null;
  });
  const name = screen.getByRole("button", { name: "Name one first…" });
  await expect.element(name).toHaveAttribute("aria-expanded", "false");
  await name.click();
  const field = screen.getByRole("textbox", { name: "New chat's name" });
  await expect.element(field).toHaveFocus();
  await field.fill("Sketch");
  await screen.getByRole("button", { name: "Start" }).click();
  await expect.poll(() => sent).toHaveLength(1);
  expect(sent[0]).toMatchObject({ type: "create_thread", title: "Sketch" });
  // A name someone chose stands in for nothing: nothing replaces it.
  expect(sent[0]).not.toHaveProperty("stand_in");
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/t/acme/w/notes/threads/${sent[0]?.thread_id}`);
  // Shown, not only gone to. A test that ended before would leave its action open, and React holds
  // every later one until it settles.
  await expect.element(name).not.toBeInTheDocument();
});

for (const [answer, says] of [
  ["forbidden", "The chat wasn't started: the server refused it."],
  ["close", "The chat wasn't started: the connection closed."],
] as const) {
  test(`a chat named first and not started says why: ${answer}`, async () => {
    const { screen, router } = await open(CHATS, serve, () => answer);
    await screen.getByRole("button", { name: "Name one first…" }).click();
    await screen.getByRole("textbox", { name: "New chat's name" }).fill("Sketch");
    await screen.getByRole("button", { name: "Start" }).click();
    await expect.element(screen.getByText(says)).toBeVisible();
    expect(router.state.location.pathname).toBe(CHATS);
  });
}
