/**
 * The menu on a chat's row (portalr ADR-0108), in the panel's list and on the Chats page: a "…"
 * button named for its chat, whose menu offers Rename… to whoever may write in the chat, asked of
 * grantr as the menu opens and not as the list is drawn; and the dialog the chat's own menu opens.
 */

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { axeViolations } from "../../ui/src/test/axe";
import { type Answer, deliver, open, type Serve } from "./test/app";
import { at, chat } from "./test/log";

beforeEach(() => page.viewport(1280, 800));
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

const LOG = [chat(1, "thr_1", "Kitchen plan"), chat(2, "thr_2", ""), chat(3, "thr_3", "Taxes")];

type Check = { action: string; resource: { kind: string; id?: string } };

/** What grantr is asked, and what it says of a chat's posting, by chat. */
function grantr(may: (thread: string) => boolean | "fails") {
  const asked: Check[] = [];
  const serve: Serve = async (request, path) => {
    if (path === "/grantr/v1/checks") {
      const checks: Check[] = await request.json();
      asked.push(...checks);
      const [first] = checks;
      if (first?.resource.kind === "thread" && may(first.resource.id ?? "") === "fails") {
        return Response.json({ error: "down" }, { status: 500 });
      }
      return Response.json(
        checks.map(
          ({ action, resource }) =>
            resource.kind !== "thread" ||
            action !== "artifactr:post_message" ||
            may(resource.id ?? ""),
        ),
      );
    }
    return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
  };
  return { asked, serve };
}
const ofChats = (asked: readonly Check[]) =>
  asked.filter(({ resource }) => resource.kind === "thread");

async function show(
  path: string,
  may: (thread: string) => boolean | "fails" = () => true,
  log: readonly unknown[] = LOG,
) {
  const sent: Parameters<Answer>[0][] = [];
  const asking = grantr(may);
  const opened = await open(
    path,
    asking.serve,
    (command) => {
      sent.push(command);
      return null;
    },
    { artifactrLog: log },
  );
  const { screen } = opened;
  const dialog = screen.getByRole("dialog", { name: "Rename the chat" });
  return {
    ...opened,
    ...asking,
    sent,
    dialog,
    field: dialog.getByRole("textbox", { name: "Name" }),
  };
}
const HOME = "/t/acme/w/notes";
const CHATS = "/t/acme/w/notes/chats";
const renames = (sent: readonly { type: string }[]) =>
  sent.filter(({ type }) => type === "rename_thread");

test("each chat in the panel has a button named for it, and grantr hasn't been asked about any of them", async () => {
  const { screen, asked } = await show(HOME);
  const list = screen.getByRole("list", { name: "Chats" });
  await expect.element(list.getByRole("button", { name: "Options for Taxes" })).toBeInTheDocument();
  expect(
    list
      .getByRole("button")
      .elements()
      .map((button) => button.getAttribute("aria-label")),
  ).toEqual(["Options for Taxes", "Options for Untitled", "Options for Kitchen plan"]);
  expect(ofChats(asked)).toEqual([]);
});

test("its menu is asked of grantr as it opens, and offers Rename… to whoever may post in the chat", async () => {
  const { screen, asked } = await show(HOME);
  await screen.getByRole("button", { name: "Options for Kitchen plan" }).click();
  await expect.element(screen.getByRole("menuitem", { name: "Rename…" })).toBeVisible();
  expect(screen.getByRole("menuitem").elements()).toHaveLength(1);
  // Only that chat, and nothing of the others.
  expect(new Set(ofChats(asked).map(({ resource }) => resource.id))).toEqual(new Set(["thr_1"]));
});

test("Rename… opens the dialog with the chat's name, saves it, and the new name shows once the log says so", async () => {
  const { screen, sent, dialog, field } = await show(HOME);
  await screen.getByRole("button", { name: "Options for Kitchen plan" }).click();
  await screen.getByRole("menuitem", { name: "Rename…" }).click();
  await expect.element(field).toHaveValue("Kitchen plan");
  expect(await axeViolations(document.body)).toEqual([]);
  await field.fill("Kitchen, again");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([
    { type: "rename_thread", thread_id: "thr_1", title: "Kitchen, again" },
  ]);
  deliver(
    at(4, {
      type: "thread_renamed",
      thread_id: "thr_1",
      title: "Kitchen, again",
      previous: "Kitchen plan",
    }),
  );
  const list = screen.getByRole("list", { name: "Chats" });
  await expect.element(list.getByRole("link", { name: "Kitchen, again" })).toBeVisible();
  await expect
    .element(list.getByRole("button", { name: "Options for Kitchen, again" }))
    .toBeInTheDocument();
});

test("a chat whose name only stands in is renamed from the list under the same words, as a person's choice", async () => {
  const standing = at(4, {
    type: "thread_created",
    thread_id: "thr_4",
    title: "plan the launch",
    stand_in: true,
  });
  const { screen, sent, dialog, field } = await show(HOME, () => true, [...LOG, standing]);
  await screen.getByRole("button", { name: "Options for plan the launch" }).click();
  await screen.getByRole("menuitem", { name: "Rename…" }).click();
  await expect.element(field).toHaveValue("plan the launch");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([
    { type: "rename_thread", thread_id: "thr_4", title: "plan the launch" },
  ]);
});

test("the focus goes back to the row's button when the dialog closes, whichever row it was", async () => {
  const { screen, dialog } = await show(HOME);
  for (const name of ["Options for Taxes", "Options for Kitchen plan"]) {
    const button = screen.getByRole("button", { name });
    await button.click();
    await screen.getByRole("menuitem", { name: "Rename…" }).click();
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect.element(dialog).not.toBeInTheDocument();
    await expect.element(button).toHaveFocus();
  }
});

test("a chat with no name has an empty field, and is renamed under the name it was asked for", async () => {
  const { screen, sent, dialog, field } = await show(HOME);
  await screen.getByRole("button", { name: "Options for Untitled" }).click();
  await screen.getByRole("menuitem", { name: "Rename…" }).click();
  await expect.element(field).toHaveValue("");
  await field.fill("Garden");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([{ type: "rename_thread", thread_id: "thr_2", title: "Garden" }]);
});

test("whoever may only read a chat is told so in its menu, and the focus goes back to its button", async () => {
  const { screen } = await show(HOME, (thread) => thread !== "thr_3");
  const button = screen.getByRole("button", { name: "Options for Taxes" });
  await button.click();
  const item = screen.getByRole("menuitem");
  await expect.element(item).toHaveTextContent("You can only read this chat");
  await expect.element(item).toHaveAttribute("aria-disabled", "true");
  await userEvent.keyboard("{Escape}");
  await expect.element(item).not.toBeInTheDocument();
  await expect.element(button).toHaveFocus();
});

test("a chat already known to be one the reader may only read has no button", async () => {
  const { screen } = await show("/t/acme/w/notes/threads/thr_3", (thread) => thread !== "thr_3");
  const list = screen.getByRole("list", { name: "Chats" });
  await expect.element(list.getByRole("link", { name: "Taxes" })).toBeVisible();
  await expect
    .element(list.getByRole("button", { name: "Options for Taxes" }))
    .not.toBeInTheDocument();
  // The others have theirs still.
  await expect
    .element(list.getByRole("button", { name: "Options for Kitchen plan" }))
    .toBeInTheDocument();
});

test("while grantr hasn't answered the menu says so, and when it can't be reached it says that", async () => {
  const { screen } = await show(HOME, () => "fails");
  await screen.getByRole("button", { name: "Options for Kitchen plan" }).click();
  const item = screen.getByRole("menuitem");
  await expect.element(item).toHaveTextContent("What you may do here couldn't be read");
  await expect.element(item).toHaveAttribute("aria-disabled", "true");
});

test("the Chats page's rows have the same button, in the row, outside its link", async () => {
  const { screen, sent, dialog, field, asked } = await show(CHATS);
  const rows = screen.getByRole("main").getByRole("list", { name: "Chats" }).getByRole("listitem");
  const row = rows.filter({ hasText: "Taxes" });
  const button = row.getByRole("button", { name: "Options for Taxes" });
  await expect.element(button).toBeInTheDocument();
  expect(button.element().closest("a")).toBeNull();
  expect(ofChats(asked)).toEqual([]);
  await button.click();
  await screen.getByRole("menuitem", { name: "Rename…" }).click();
  await expect.element(field).toHaveValue("Taxes");
  await field.fill("Tax papers");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  expect(renames(sent)).toEqual([
    { type: "rename_thread", thread_id: "thr_3", title: "Tax papers" },
  ]);
  await expect.element(button).toHaveFocus();
  // In every open list at once: the panel's, and the page's.
  deliver(
    at(4, { type: "thread_renamed", thread_id: "thr_3", title: "Tax papers", previous: "Taxes" }),
  );
  await expect
    .element(screen.getByRole("main").getByRole("link", { name: "Tax papers" }))
    .toBeVisible();
  await expect
    .element(
      screen.getByRole("complementary").or(screen.getByRole("banner")).getByRole("link", {
        name: "Tax papers",
      }),
    )
    .toBeVisible();
});
