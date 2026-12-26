/**
 * The top of a chat (portalr ADR-0108): its title opens the menu of what grantr lets the reader do
 * with it, says whether it's restricted, and has its sharing and its latest file at the row's end.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { axeViolations } from "../../ui/src/test/axe";
import { open } from "./test/app";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

const HOME = "/t/acme/w/notes";
const TITLE = "Move the photo library";
const ACCESS = "/grantr/v1/tenants/acme";
const at = (seq: number, event: unknown) => ({
  type: "event",
  seq,
  id: `evt_${seq}`,
  ts: "2026-10-27T09:00:00Z",
  workspace_id: "notes",
  actor: { kind: "user", id: "alice" },
  event,
});
const file = (seq: number, id: string) =>
  at(seq, {
    type: "artifact_created",
    artifact_id: id,
    kind: "note",
    version: 1,
    thread_id: "thr_1",
    run_id: null,
  });
const LOG = [
  at(1, { type: "thread_created", thread_id: "thr_1", title: TITLE }),
  at(2, {
    type: "message_posted",
    thread_id: "thr_1",
    message_id: "m1",
    content: "The old disk is nearly full.",
  }),
];

const EVERYTHING = ["grantr:grant", "grantr:revoke", "grantr:restrict", "grantr:add_member"];
const ON = { kind: "thread", workspace: "notes", id: "thr_1" };
const member = (id: string) => ({ kind: "user", id });

/** What the server says of who may see the chat, changed by a test as it goes. */
interface Access {
  /** What alice may do besides reading and posting. */
  may?: readonly string[];
  restricted?: boolean;
  /** Which of the lists can't be read, by the end of its address. */
  fails?: string;
  refuses?: boolean;
  grants?: readonly unknown[];
  members?: readonly unknown[];
  /** Whether grantr answers of the chat and not of the workspace or the tenant. */
  unasked?: boolean;
}

async function chat(access: Access = {}, log: readonly unknown[] = LOG, thread = "thr_1") {
  const asked: string[] = [];
  const sent: unknown[] = [];
  const opened = await open(
    `${HOME}/threads/${thread}`,
    async (request, path) => {
      if (path === "/grantr/v1/checks") {
        const checks = (await request.json()) as { action: string; resource: { kind: string } }[];
        if (
          access.unasked &&
          checks.some(
            ({ resource, action }) => resource.kind !== "thread" && action.startsWith("grantr:"),
          )
        ) {
          return Response.json({ detail: "down" }, { status: 400 });
        }
        return Response.json(
          checks.map(
            ({ action }) =>
              !action.startsWith("grantr:") || (access.may ?? EVERYTHING).includes(action),
          ),
        );
      }
      if (path.endsWith("/revisions")) {
        return Response.json([
          { artifact_id: "note_1", version: 1, kind: "note", data: { text: "A plan" } },
        ]);
      }
      if (!path.startsWith(ACCESS)) {
        return path.endsWith("/enabled-integrations") ? Response.json({}) : undefined;
      }
      if (request.method === "POST") {
        const body = (await request.json()) as { restricted?: boolean };
        sent.push({ [path.slice(ACCESS.length + 1)]: body });
        if (access.refuses) {
          return Response.json({ detail: "not yours" }, { status: 403 });
        }
        access.restricted = body.restricted ?? access.restricted ?? false;
        return Response.json({ seq: 1 });
      }
      asked.push(path.slice(ACCESS.length + 1));
      if (access.fails && path.endsWith(access.fails)) {
        return Response.json({ detail: "down" }, { status: 400 });
      }
      return Response.json(
        path.endsWith("/restrictions")
          ? access.restricted
            ? [ON]
            : []
          : path.endsWith("/members")
            ? (access.members ?? [member("alice"), member("bob"), member("cleo")])
            : path.endsWith("/grants")
              ? (access.grants ?? [{ role: "viewer", on: ON, to: member("bob") }])
              : {},
      );
    },
    () => null,
    { artifactrLog: log },
  );
  const { screen } = opened;
  const heading = screen.getByRole("heading", { level: 1, name: TITLE, exact: true });
  const title = screen.getByRole("button", { name: TITLE, exact: true });
  return {
    ...opened,
    asked,
    sent,
    heading,
    title,
    items: async () => {
      await title.click();
      await expect.element(screen.getByRole("menu", { name: TITLE })).toBeVisible();
      return screen
        .getByRole("menuitem")
        .elements()
        .map((item) => item.textContent);
    },
  };
}

test("the title opens a menu of what the reader may do, in the page's heading, over the chat", async () => {
  await page.viewport(1280, 800);
  const { screen, heading, items } = await chat();
  await expect.element(screen.getByRole("main").getByRole("region", { name: TITLE })).toBeVisible();
  await expect.element(heading).toBeVisible();
  expect(await items()).toEqual(["Share…", "Restrict"]);
  await userEvent.keyboard("{Escape}");
  expect(await axeViolations(document.body)).toEqual([]);
});

test.each([
  [["grantr:grant"], ["Share…"]],
  [["grantr:restrict"], ["Restrict"]],
])("whoever may only %s has that alone", async (may, offered) => {
  await page.viewport(1280, 800);
  const { screen, items } = await chat({ may });
  expect(await items()).toEqual(offered);
  expect(screen.getByRole("button", { name: "Share", exact: true }).elements()).toHaveLength(
    may.includes("grantr:grant") ? 1 : 0,
  );
});

test("someone who may do neither has the title alone, and nothing is asked about who sees it", async () => {
  await page.viewport(1280, 800);
  const { screen, heading, title, asked } = await chat({ may: [] });
  await expect.element(heading).toBeVisible();
  await expect.element(screen.getByText("The old disk is nearly full.")).toBeVisible();
  await expect.element(title).not.toBeInTheDocument();
  await expect.element(screen.getByRole("button", { name: "Share" })).not.toBeInTheDocument();
  expect(asked.filter((path) => /grants|restrictions|members/.test(path))).toEqual([]);
});

test("restricting it says so beside the title, and lifting it is then offered", async () => {
  await page.viewport(1280, 800);
  const { screen, items, sent } = await chat();
  await items();
  await screen.getByRole("menuitem", { name: "Restrict" }).click();
  const says = screen.getByText("Restricted to the people it's shared with");
  await expect.element(says).toBeInTheDocument();
  // Beside the heading, not in its name.
  await expect
    .element(screen.getByRole("heading", { level: 1, name: TITLE, exact: true }))
    .toBeVisible();
  expect(await items()).toEqual(["Share…", "Lift restriction"]);
  await screen.getByRole("menuitem", { name: "Lift restriction" }).click();
  await expect.element(says).not.toBeInTheDocument();
  expect(sent).toEqual([
    { restrictions: { on: ON, restricted: true } },
    { restrictions: { on: ON, restricted: false } },
  ]);
});

test("a refusal is said under the row, and not of the chat opened next", async () => {
  await page.viewport(1280, 800);
  const { screen, items, router } = await chat({ refuses: true }, [
    ...LOG,
    at(3, { type: "thread_created", thread_id: "thr_2", title: "Tax papers" }),
  ]);
  await items();
  await screen.getByRole("menuitem", { name: "Restrict" }).click();
  await expect.element(screen.getByRole("alert").getByText(/^That wasn't done/)).toBeVisible();
  router.history.push(`${HOME}/threads/thr_2`);
  await expect.element(screen.getByRole("heading", { level: 1, name: "Tax papers" })).toBeVisible();
  await expect.element(screen.getByRole("alert")).not.toBeInTheDocument();
});

test.each(["grants", "restrictions", "members"])(
  "where the %s can't be read the title has no menu, and the page says why",
  async (fails) => {
    await page.viewport(1280, 800);
    const { screen, heading, title } = await chat({ fails: `/${fails}` });
    await expect.element(screen.getByText("Who has access to it couldn't be read.")).toBeVisible();
    await expect.element(heading).toBeVisible();
    await expect.element(title).not.toBeInTheDocument();
    await expect.element(screen.getByRole("textbox", { name: "Message" })).toBeVisible();
  },
);

test("its sharing opens from the menu and from the row's end, and the focus goes back to which it was", async () => {
  await page.viewport(1280, 800);
  const { screen, items, title } = await chat();
  const dialog = screen.getByRole("dialog", { name: "Share the chat" });
  const share = screen.getByRole("button", { name: "Share", exact: true });
  await share.click();
  await expect.element(dialog.getByRole("list", { name: "People with access" })).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect.element(share).toHaveFocus();
  await items();
  await screen.getByRole("menuitem", { name: "Share…" }).click();
  await expect.element(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect.element(title).toHaveFocus();
});

test("it is offered to who has a role in the workspace and to the tenant's members, once each, less who holds one on it", async () => {
  await page.viewport(1280, 800);
  const inNotes = { kind: "workspace", workspace: "notes" };
  const { screen } = await chat({
    grants: [
      { role: "viewer", on: ON, to: member("bob") },
      // Its automations are given roles too, and none is a person to share with.
      { role: "editor", on: ON, to: { kind: "service_principal", id: "importer" } },
      { role: "editor", on: inNotes, to: member("cleo") },
      { role: "editor", on: inNotes, to: member("dana") },
      { role: "editor", on: inNotes, to: { kind: "service_principal", id: "importer" } },
      { role: "viewer", on: { ...ON, id: "thr_9" }, to: member("erin") },
    ],
    members: [member("alice"), member("cleo"), { kind: "service_principal", id: "importer" }],
  });
  await screen.getByRole("button", { name: "Share", exact: true }).click();
  const dialog = screen.getByRole("dialog", { name: "Share the chat" });
  await dialog.getByRole("combobox", { name: "Person" }).click();
  await expect
    .poll(() =>
      screen
        .getByRole("option")
        .elements()
        .map((option) => option.textContent),
    )
    .toEqual(["alice", "cleo", "dana"]);
});

test("someone who may share and not list the tenant's members is offered the workspace's people", async () => {
  await page.viewport(1280, 800);
  const { screen, asked } = await chat({ may: ["grantr:grant", "grantr:restrict"] });
  await screen.getByRole("button", { name: "Share", exact: true }).click();
  await expect.element(screen.getByRole("dialog", { name: "Share the chat" })).toBeVisible();
  expect(asked.filter((path) => path.endsWith("members"))).toEqual([]);
});

test("where grantr can't be asked who may read the lists, the chat opens all the same", async () => {
  await page.viewport(1280, 800);
  const { screen, heading, title } = await chat({ unasked: true });
  await expect.element(heading).toBeVisible();
  await expect.element(screen.getByText("Who has access to it couldn't be read.")).toBeVisible();
  await expect.element(title).not.toBeInTheDocument();
});

test("the latest file is a press away where it isn't beside the chat, and not offered where it is", async () => {
  await page.viewport(1000, 800);
  const made = [...LOG, file(3, "note_0"), file(4, "note_1")];
  const { screen } = await chat({}, made);
  const latest = screen.getByRole("link", { name: "Latest file" });
  await expect.element(latest).toHaveAttribute("href", `${HOME}/artifacts/note_1`);
  await page.viewport(1280, 800);
  await expect
    .element(screen.getByRole("complementary", { name: "Beside the chat" }))
    .toBeVisible();
  await expect.element(latest).not.toBeInTheDocument();
});

test("a chat with no file has no way to one", async () => {
  await page.viewport(1000, 800);
  const { screen, heading } = await chat();
  await expect.element(heading).toBeVisible();
  await expect.element(screen.getByRole("link", { name: "Latest file" })).not.toBeInTheDocument();
});
