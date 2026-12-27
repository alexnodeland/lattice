import { expect, type Page } from "@playwright/test";
import { account, goTo } from "./app";
import { started, Then, When } from "./fixtures";
import { password, signIn } from "./people";
import { posted } from "./threads";

const dialog = (page: Page) => page.getByRole("dialog", { name: "Rename the chat" });

/** The chat's title, where there is something to do with the chat: it opens the menu of it. */
const title = (page: Page) => page.getByRole("heading", { level: 1 }).getByRole("button");

/** Rename the chat open in `page`, from the menu its title opens, and wait for the dialog to close. */
async function rename(page: Page, name: string) {
  await title(page).click();
  await page.getByRole("menuitem", { name: "Rename…" }).click();
  await dialog(page).getByRole("textbox", { name: "Name" }).fill(name);
  await dialog(page).getByRole("button", { name: "Save" }).click();
  await expect(dialog(page)).toHaveCount(0);
}

/** A name no chat in the workspace has, as a run of the scenario leaves chats behind it. */
const newName = (what: string) => `${what} ${crypto.randomUUID().slice(0, 8)}`;

When("they rename it", async ({ page, scenario }) => {
  const name = newName("Renamed");
  await rename(page, name);
  scenario.thread = name;
});

When(
  "alice renames it in a window of her own, while they have it open",
  async ({ browser, baseURL, scenario }) => {
    const name = newName("Renamed again");
    const other = await browser.newContext({ baseURL: started(baseURL ?? null, "set a baseURL") });
    try {
      const alice = await other.newPage();
      await signIn(alice, "alice", password("alice"));
      await expect(account(alice)).toBeVisible();
      await alice.goto(started(scenario.threadUrl));
      await rename(alice, name);
    } finally {
      await other.close();
    }
    // The page that was open reads the new name from the log, as it arrives.
    scenario.thread = name;
  },
);

/** Its page, and the panel's list of chats, which says the same: nobody reloaded either. */
Then("the chat has its new name", async ({ page, scenario }) => {
  const name = started(scenario.thread);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
  // Its link may say more where the chat changed since it was read.
  await expect(
    page
      .getByRole("list", { name: "Chats" })
      .getByRole("link", { name: new RegExp(`^${name}\\b`) }),
  ).toBeVisible();
});

/** What they may do with a chat they write in and don't manage: rename it, and nothing else. */
Then("they may only search and rename it", async ({ page, scenario }) => {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(started(scenario.thread));
  await title(page).click();
  await expect(page.getByRole("menuitem")).toHaveText(["Search this chat", "Rename…"]);
  await page.keyboard.press("Escape");
});

/** A chat's row on the page of every chat, by the name it has now. */
const listed = (page: Page, name: string) =>
  page
    .getByRole("main")
    .getByRole("list", { name: "Chats" })
    .getByRole("listitem")
    .filter({ hasText: name });

/** Rename a chat from its row on the page of every chat, by the "…" button that names it. */
async function renameFromList(page: Page, from: string, name: string) {
  const row = listed(page, from);
  await row.hover();
  await row.getByRole("button", { name: `Options for ${from}` }).click();
  await page.getByRole("menuitem", { name: "Rename…" }).click();
  await dialog(page).getByRole("textbox", { name: "Name" }).fill(name);
  await dialog(page).getByRole("button", { name: "Save" }).click();
  await expect(dialog(page)).toHaveCount(0);
}

When("they rename it from the list of chats", async ({ page, scenario }) => {
  const name = newName("Renamed in the list");
  await renameFromList(page, started(scenario.thread), name);
  scenario.thread = name;
});

When(
  "alice renames it from the list of chats in a window of her own, while they have the list open",
  async ({ browser, baseURL, scenario }) => {
    const name = newName("Renamed again in the list");
    const other = await browser.newContext({ baseURL: started(baseURL ?? null, "set a baseURL") });
    try {
      const alice = await other.newPage();
      await signIn(alice, "alice", password("alice"));
      await expect(account(alice)).toBeVisible();
      await alice.goto(started(scenario.threadUrl));
      await goTo(alice, "Chats");
      await renameFromList(alice, started(scenario.thread), name);
    } finally {
      await other.close();
    }
    scenario.thread = name;
  },
);

/** The page of every chat and the panel's list, which say the same: nobody reloaded either. */
Then("the list of chats has its new name", async ({ page, scenario }) => {
  const name = started(scenario.thread);
  await expect(listed(page, name)).toHaveCount(1);
  await expect(
    page.locator("[data-side-panel]").getByRole("link", { name: new RegExp(`^${name}\\b`) }),
  ).toBeVisible();
});

/** The name the scripted naming model gives a first message that says ``name me: <what>``. */
const namedFor = (what: string) => `Named ${what}`;

When("they start a chat by writing {string}", async ({ page, scenario }, text: string) => {
  // Each run has a name of its own, as chats of earlier runs stay in the workspace.
  const what = `${text} ${crypto.randomUUID().slice(0, 8)}`;
  await page.getByRole("textbox", { name: "Message" }).fill(`name me: ${what}`);
  await page.getByRole("button", { name: "Send" }).click();
  // Home has a heading of its own: the chat's page is where the address says a thread is.
  await page.waitForURL(/\/threads\//);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  scenario.thread = namedFor(what);
});

/** Its page and the panel's list say it, as the log delivers it: nobody reloaded either. */
Then("the chat is named by itself", async ({ page, scenario }) => {
  const name = started(scenario.thread);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
  await expect(
    page.getByRole("list", { name: "Chats" }).getByRole("link", { name: new RegExp(`^${name}`) }),
  ).toBeVisible();
});

/** The name they chose, after the model has had its say: the answer has come, and the name is theirs. */
Then("the chat keeps the name they gave it", async ({ page, scenario }) => {
  await expect(posted(page, "Assistant")).toContainText("You said: name me");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(started(scenario.thread));
});
