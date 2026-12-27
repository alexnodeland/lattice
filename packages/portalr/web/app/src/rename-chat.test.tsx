/**
 * Renaming a chat from the menu its title opens (portalr ADR-0108; artifactr's `rename_thread`): a
 * dialog with the chat's name in a field, Save and Cancel, and the new name showing where the chat
 * is, in the page, and in the panel's list, from the log, so that another person's rename of a chat
 * that is open arrives the same way.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { axeViolations } from "../../ui/src/test/axe";
import { type Answer, deliver, open, type Serve } from "./test/app";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

const ALICE = { kind: "user", id: "alice" };
const at = (seq: number, event: unknown, actor: unknown = ALICE) => ({
  ...{ type: "event", seq, id: `evt_${seq}`, ts: "2026-10-27T09:00:00Z", workspace_id: "notes" },
  ...{ actor, event },
});
const log = (title: string, standIn = false) => [
  at(1, { type: "thread_created", thread_id: "thr_1", title, stand_in: standIn }),
  at(2, { type: "message_posted", thread_id: "thr_1", message_id: "m1", content: "Hello" }),
  at(3, { type: "thread_created", thread_id: "thr_2", title: "Tax papers" }),
];

const serve: Serve = async (request, path) => {
  if (path === "/grantr/v1/checks") {
    const asked: unknown[] = await request.json();
    return Response.json(asked.map(() => true));
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};

type Command = Parameters<Answer>[0] & Readonly<Record<string, unknown>>;

async function chat(
  title = "Quick question",
  answer: (command: Command) => ReturnType<Answer> = () => null,
  standIn = false,
) {
  await page.viewport(1280, 800);
  const sent: Command[] = [];
  const opened = await open(
    "/t/acme/w/notes/threads/thr_1",
    serve,
    (command) => {
      sent.push(command);
      return answer(command);
    },
    { artifactrLog: log(title, standIn) },
  );
  const { screen } = opened;
  await expect
    .element(screen.getByRole("heading", { level: 1, name: title || "Untitled", exact: true }))
    .toBeVisible();
  const dialog = screen.getByRole("dialog", { name: "Rename the chat" });
  const field = dialog.getByRole("textbox", { name: "Name" });
  const rename = async () => {
    await screen.getByRole("heading", { level: 1 }).getByRole("button").click();
    await screen.getByRole("menuitem", { name: "Rename…" }).click();
    await expect.element(field).toBeVisible();
  };
  const panel = screen.getByRole("list", { name: "Chats" });
  return { ...opened, sent, dialog, field, rename, panel };
}

const renames = (sent: readonly Command[]) => sent.filter(({ type }) => type === "rename_thread");

test("the dialog holds the chat's name, selected, and Cancel leaves it as it was", async () => {
  const { screen, sent, dialog, field, rename } = await chat();
  await rename();
  await expect.element(field).toHaveValue("Quick question");
  await expect.element(field).toHaveFocus();
  expect(await axeViolations(document.body)).toEqual([]);
  await field.fill("Not saved");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([]);
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "Quick question", exact: true }))
    .toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Quick question" })).toHaveFocus();
  // Opened again it holds the name the chat has, not what was typed.
  await rename();
  await expect.element(field).toHaveValue("Quick question");
});

test("Save sends the name as one line, closes, and the name shows in the page and in the panel, from the log", async () => {
  const { screen, sent, dialog, field, rename, panel } = await chat();
  await rename();
  await field.fill("  Launch \t plan  ");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([
    { type: "rename_thread", thread_id: "thr_1", title: "Launch plan" },
  ]);
  // Nothing shows it until the log says so: the stream stub answers, and doesn't write.
  await expect.element(panel.getByRole("link", { name: "Quick question" })).toBeVisible();
  deliver(
    at(4, {
      type: "thread_renamed",
      thread_id: "thr_1",
      title: "Launch plan",
      previous: "Quick question",
    }),
  );
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "Launch plan", exact: true }))
    .toBeVisible();
  await expect.element(panel.getByRole("link", { name: "Launch plan" })).toBeVisible();
  expect(panel.getByRole("link", { name: "Quick question" }).elements()).toHaveLength(0);
  // The chat is no more recent for it: the other keeps its place.
  expect(
    panel
      .getByRole("link")
      .elements()
      .map((link) => link.textContent)
      .slice(0, 2),
  ).toEqual(["Tax papers", "Launch plan"]);
});

test("Enter in the field saves, as Save does", async () => {
  const { sent, dialog, field, rename } = await chat();
  await rename();
  await field.fill("Launch plan");
  await userEvent.keyboard("{Enter}");
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toHaveLength(1);
});

test("another person's rename of the chat that is open shows in it as it arrives", async () => {
  const { screen, panel } = await chat();
  deliver(
    at(
      4,
      {
        type: "thread_renamed",
        thread_id: "thr_1",
        title: "Moving the library",
        previous: "Quick question",
      },
      { kind: "user", id: "bob" },
    ),
  );
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "Moving the library", exact: true }))
    .toBeVisible();
  await expect.element(panel.getByRole("link", { name: "Moving the library" })).toBeVisible();
});

test("a name that is being saved isn't sent twice", async () => {
  const { sent, dialog, field, rename } = await chat("Quick question", (command) =>
    command.type === "rename_thread" ? "wait" : null,
  );
  await rename();
  await field.fill("Launch plan");
  await userEvent.keyboard("{Enter}");
  await userEvent.keyboard("{Enter}");
  await expect
    .element(dialog.getByRole("button", { name: /Save/ }))
    .toHaveAttribute("aria-busy", "true");
  expect(renames(sent)).toHaveLength(1);
});

test("a name it has already is nothing to send, and the dialog closes", async () => {
  const { sent, dialog, field, rename } = await chat();
  await rename();
  await field.fill("  Quick   question ");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([]);
});

test("a name that only stands in, saved as it is, is sent: it is the person's choice, which the application's own naming must not replace", async () => {
  const { sent, dialog, rename, panel, screen } = await chat(
    "how do I convert a csv",
    () => null,
    true,
  );
  await rename();
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([
    { type: "rename_thread", thread_id: "thr_1", title: "how do I convert a csv" },
  ]);
  // The log says so, and the same name saved again is nothing to send.
  deliver(
    at(4, {
      type: "thread_renamed",
      thread_id: "thr_1",
      title: "how do I convert a csv",
      previous: "how do I convert a csv",
    }),
  );
  await expect.element(panel.getByRole("link", { name: "how do I convert a csv" })).toBeVisible();
  await screen.getByRole("heading", { level: 1 }).getByRole("button").click();
  await screen.getByRole("menuitem", { name: "Rename…" }).click();
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toHaveLength(1);
});

test("a name the application gave arrives from the log, replacing the first line", async () => {
  const { screen, panel } = await chat("how do I convert a csv", () => null, true);
  deliver(
    at(
      4,
      {
        type: "thread_renamed",
        thread_id: "thr_1",
        title: "Convert CSV to JSON",
        previous: "how do I convert a csv",
      },
      { kind: "system", name: "runner" },
    ),
  );
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "Convert CSV to JSON", exact: true }))
    .toBeVisible();
  await expect.element(panel.getByRole("link", { name: "Convert CSV to JSON" })).toBeVisible();
});

test("no name at all can't be saved", async () => {
  const { sent, dialog, field, rename } = await chat();
  await rename();
  await field.fill("   ");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog.getByText("Give the chat a name.")).toBeVisible();
  expect(renames(sent)).toEqual([]);
});

test("a name is at most 80 characters, which the field keeps to", async () => {
  const { field, rename } = await chat();
  await rename();
  await expect.element(field).toHaveAttribute("maxlength", "80");
});

test("a chat with no name has an empty field, and the title it is shown by isn't offered as its name", async () => {
  const { field, rename, sent, dialog } = await chat("");
  await rename();
  await expect.element(field).toHaveValue("");
  await field.fill("Launch plan");
  await dialog.getByRole("button", { name: "Save" }).click();
  expect(renames(sent)).toEqual([
    { type: "rename_thread", thread_id: "thr_1", title: "Launch plan" },
  ]);
});

test("a refusal is said under the field, and what was written stays to be tried again", async () => {
  const { sent, dialog, field, rename } = await chat("Quick question", (command) =>
    command.type === "rename_thread" ? "forbidden" : null,
  );
  await rename();
  await field.fill("Launch plan");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog.getByText("That wasn't saved: the server refused it.")).toBeVisible();
  await expect.element(field).toHaveValue("Launch plan");
  await field.fill("Launch plans");
  await expect
    .element(dialog.getByText("That wasn't saved: the server refused it."))
    .not.toBeInTheDocument();
  expect(renames(sent)).toHaveLength(1);
});

test("a connection that closes is said, as a refusal is", async () => {
  const { dialog, field, rename } = await chat("Quick question", (command) =>
    command.type === "rename_thread" ? "close" : null,
  );
  await rename();
  await field.fill("Launch plan");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog.getByText("That wasn't saved: the connection closed.")).toBeVisible();
});
