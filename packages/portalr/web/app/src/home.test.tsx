/**
 * Home (portalr ADR-0105): a chat started from what is written, and the ways to carry on beneath
 * it. What was written is kept until it is sent; an address kept from when the chats were listed
 * here goes on to their list.
 */

import { afterEach, expect, test, vi } from "vitest";
import { open } from "./test/app";
import { at, chat, paused, serve, started } from "./test/log";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

type Sent = { type: string; thread_id?: string; message_id?: string };

test("a chat starts from what is written to the agent: titled by its first line, the message posted, the page moved to it", async () => {
  const sent: Sent[] = [];
  const { screen, router } = await open("/t/acme/w/notes", serve, (command) => {
    sent.push(command);
    return null;
  });
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "What should we work on?" }))
    .toBeVisible();
  const message = screen.getByRole("textbox", { name: "Message" });
  await expect.element(message).toBeEnabled();
  await message.fill("Plan the launch\nWe ship on Friday.");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.length).toBe(2);
  const [created, posted] = sent;
  // The first line only stands in for a name, which a small model gives beside the answer.
  expect(created).toMatchObject({
    type: "create_thread",
    title: "Plan the launch",
    stand_in: true,
  });
  expect(posted).toMatchObject({
    type: "post_message",
    thread_id: created?.thread_id,
    content: "Plan the launch\nWe ship on Friday.",
  });
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/t/acme/w/notes/threads/${created?.thread_id}`);
});

test("a long first line is cut where a title would be too long", async () => {
  const sent: unknown[] = [];
  const { screen } = await open("/t/acme/w/notes", serve, (command) => {
    sent.push(command);
    return null;
  });
  const message = screen.getByRole("textbox", { name: "Message" });
  await expect.element(message).toBeEnabled();
  await message.fill("Plan ".repeat(40));
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent[0]).toMatchObject({ title: `${"Plan ".repeat(16).trimEnd()}…` });
});

for (const [how, answer] of [
  ["refused as it is started", "forbidden"],
  ["whose start the connection closes on", "close"],
] as const) {
  test(`a chat ${how} keeps the words in the composer`, async () => {
    const { screen, router } = await open("/t/acme/w/notes", serve, (command) =>
      command.type === "create_thread" ? answer : null,
    );
    const message = screen.getByRole("textbox", { name: "Message" });
    await expect.element(message).toBeEnabled();
    await message.fill("Plan the launch");
    await screen.getByRole("button", { name: "Send" }).click();
    await expect.element(screen.getByRole("alert").first()).toBeVisible();
    await expect.element(message).toHaveValue("Plan the launch");
    expect(router.state.location.pathname).toBe("/t/acme/w/notes");
  });
}

test("a first message refused after its chat was made keeps the words, and sent again goes to that chat under the same ids", async () => {
  const sent: Sent[] = [];
  const count = (type: string) => sent.filter((command) => command.type === type).length;
  const { screen, router } = await open("/t/acme/w/notes", serve, (command: Sent) => {
    sent.push(command);
    if (command.type === "post_message") {
      return count("post_message") === 1 ? "forbidden" : null;
    }
    return command.type === "create_thread" && count("create_thread") > 1
      ? {
          type: "invalid_state",
          message: "made",
          reason: "already_exists",
          entity: "thread",
          id: command.thread_id,
        }
      : null;
  });
  const message = screen.getByRole("textbox", { name: "Message" });
  await expect.element(message).toBeEnabled();
  await message.fill("Plan the launch");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByRole("alert")).toBeVisible();
  await expect.element(message).toHaveValue("Plan the launch");
  expect(router.state.location.pathname).toBe("/t/acme/w/notes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.length).toBe(4);
  expect(sent[2]?.thread_id).toBe(sent[0]?.thread_id);
  expect(sent[3]?.message_id).toBe(sent[1]?.message_id);
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/t/acme/w/notes/threads/${sent[0]?.thread_id}`);
});

test("an error that names no command leaves the start unsure, the words stay, and sent again goes under the same ids and command ids", async () => {
  const sent: { command: Sent; id: string | undefined }[] = [];
  const { screen, router } = await open("/t/acme/w/notes", serve, (command: Sent, id) => {
    sent.push({ command, id });
    return sent.length === 1 ? "error" : null;
  });
  const message = screen.getByRole("textbox", { name: "Message" });
  await expect.element(message).toBeEnabled();
  await message.fill("Plan the launch");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(/We don't know whether that was sent/)).toBeVisible();
  await expect.element(message).toHaveValue("Plan the launch");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.length).toBe(3);
  const [first, again, posted] = sent;
  expect(again?.id).toBe(first?.id);
  expect(again?.command.thread_id).toBe(first?.command.thread_id);
  expect(posted?.command.type).toBe("post_message");
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/t/acme/w/notes/threads/${first?.command.thread_id}`);
});

test("beneath the words are the ways to carry on: the latest chat, what waits, and the files", async () => {
  const { screen } = await open("/t/acme/w/notes", serve, () => null, {
    artifactrLog: [
      chat(1, "thr_1", "Launch"),
      chat(2, "thr_2", "Invoices"),
      at(3, { type: "artifact_created", artifact_id: "art_note", kind: "note", version: 1 }),
      started(4, "run_1", "thr_1"),
      paused(5, "run_1", "thr_1", ["question"]),
    ],
  });
  const ways = screen.getByRole("list", { name: "Carry on" }).getByRole("link");
  await expect.element(ways).toHaveLength(3);
  expect(ways.elements().map((way) => [way.textContent, way.getAttribute("href")])).toEqual([
    ["Carry on with Invoices", "/t/acme/w/notes/threads/thr_2"],
    ["See what needs you", "/t/acme/w/notes/inbox"],
    ["Open a file", "/t/acme/w/notes/artifacts"],
  ]);
});

test("a workspace with nothing in it yet offers only the words", async () => {
  const { screen } = await open("/t/acme/w/notes", serve);
  await expect.element(screen.getByRole("textbox", { name: "Message" })).toBeEnabled();
  expect(screen.getByRole("main").getByRole("link").elements()).toHaveLength(0);
});

test("a link kept from when the chats were listed here goes to their list, its filter with it", async () => {
  const { router, screen } = await open("/t/acme/w/notes?show=needs", serve);
  await expect.element(screen.getByRole("heading", { level: 1, name: "Chats" })).toBeVisible();
  expect(router.state.location.pathname).toBe("/t/acme/w/notes/chats");
  expect(router.state.location.search).toEqual({ show: "needs" });
  // A filter there never was is left out, and Home stays Home.
  await router.navigate({
    to: "/t/$tenant/w/$workspace",
    params: { tenant: "acme", workspace: "notes" },
    search: { show: "unknown" } as never,
  });
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "What should we work on?" }))
    .toBeVisible();
});
