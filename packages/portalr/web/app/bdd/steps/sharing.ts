import { expect, type Page } from "@playwright/test";
import { choose, optionsOf } from "@portalr/ui/testing/bdd";
import { account, goTo } from "./app";
import { started, Then, When } from "./fixtures";
import { email, password, signIn } from "./people";

/**
 * The page of every chat, once the workspace's log has been read: naming one is enabled only then.
 * Its list is the page's own: the panel beside it has one of the same name.
 */
async function everyChat(page: Page) {
  await goTo(page, "Chats");
  await expect(page.getByRole("button", { name: "Name one first…" })).toBeEnabled();
  return page.getByRole("main").getByRole("list", { name: "Chats" });
}

const dialog = (page: Page) => page.getByRole("dialog", { name: "Share the chat" });

/** Who holds a role on the thread, in its sharing dialog, by what the item says: their email and the role. */
const holder = (page: Page, person: string, role: string) =>
  dialog(page)
    .getByRole("list", { name: "People with access" })
    .getByRole("listitem")
    .filter({ hasText: email(person) })
    .filter({ hasText: role });

/** The chat's title, where there is something to do with the chat: it opens the menu of it. */
const title = (page: Page) => page.getByRole("heading", { level: 1 }).getByRole("button");

async function act(page: Page, item: string) {
  await title(page).click();
  await page.getByRole("menuitem", { name: item }).click();
}

async function restrict(page: Page) {
  await act(page, "Restrict");
  await expect(page.getByText("Restricted to the people it's shared with")).toBeVisible();
}

When("they open the chat they started", async ({ page, scenario }) => {
  const thread = started(scenario.thread);
  // Its link says more where the chat needs them, or changed since they read it.
  await (await everyChat(page)).getByRole("link", { name: new RegExp(`^${thread}\\b`) }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(thread);
});

When("they open the chat they started by its address", async ({ page, scenario }) => {
  await page.goto(started(scenario.threadUrl));
});

Then("the chat they started isn't listed", async ({ page, scenario }) => {
  const thread = started(scenario.thread);
  await everyChat(page);
  // Neither there nor in the panel, whose link may say more than the title.
  await expect(page.getByRole("link", { name: thread })).toHaveCount(0);
});

When("they restrict it", async ({ page }) => {
  await restrict(page);
});

When("they lift its restriction", async ({ page }) => {
  await act(page, "Lift restriction");
  await expect(page.getByText("Restricted to the people it's shared with")).toHaveCount(0);
});

When(
  "alice restricts it in a window of her own, while they have it open",
  async ({ browser, baseURL, scenario }) => {
    const other = await browser.newContext({ baseURL: started(baseURL ?? null, "set a baseURL") });
    try {
      const alice = await other.newPage();
      await signIn(alice, "alice", password("alice"));
      await expect(account(alice)).toBeVisible();
      await alice.goto(started(scenario.threadUrl));
      await restrict(alice);
    } finally {
      await other.close();
    }
  },
);

When("they open its sharing", async ({ page }) => {
  await act(page, "Share…");
  await expect(dialog(page)).toBeVisible();
});

When("they share it with {string} as {word}", async ({ page }, person: string, role: string) => {
  await act(page, "Share…");
  const sharing = dialog(page);
  await choose(page, sharing.getByRole("combobox", { name: "Person" }), email(person));
  await choose(page, sharing.getByRole("combobox", { name: "Role" }), role);
  await sharing.getByRole("button", { name: "Share", exact: true }).click();
});

Then("{string} holds {word} on it", async ({ page }, person: string, role: string) => {
  await expect(holder(page, person, role)).toBeVisible();
});

Then(
  "they're offered {string}, and not {string}",
  async ({ page }, offered: string, not: string) => {
    const people = await optionsOf(page, dialog(page).getByRole("combobox", { name: "Person" }));
    // The dialog shows a person by their email, which the test application gives everyone.
    expect(people).toContain(email(offered));
    expect(people).not.toContain(email(not));
  },
);

When("they revoke {string}'s {word}", async ({ page }, person: string, role: string) => {
  await holder(page, person, role).getByRole("button", { name: "Revoke" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Revoke the role" }).click();
});

Then("no one holds a role on it", async ({ page }) => {
  await expect(dialog(page).getByText("No one holds a role on it yet.")).toBeVisible();
});

When("they close the dialog", async ({ page }) => {
  await dialog(page).getByRole("button", { name: "Close" }).click();
  await expect(title(page)).toBeFocused();
});

Then("they can read it, and not post in it", async ({ page, scenario }) => {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(started(scenario.thread));
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveCount(0);
});

Then("they may only search it", async ({ page, scenario }) => {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(started(scenario.thread));
  await title(page).click();
  await expect(page.getByRole("menuitem")).toHaveText(["Search this chat"]);
  await page.keyboard.press("Escape");
});

When("they try to post {string}", async ({ page }, message: string) => {
  await page.getByRole("textbox", { name: "Message" }).fill(message);
  await page.getByRole("button", { name: "Send" }).click();
});

Then("they're told it isn't available to them any more", async ({ page }) => {
  await expect(page.getByRole("alert")).toHaveText("This isn't available to you any more.");
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveCount(0);
});
