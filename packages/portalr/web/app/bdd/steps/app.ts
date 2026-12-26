import { expect, type Page } from "@playwright/test";
import { Given, Then, When } from "./fixtures";
import { password, signIn } from "./people";

/**
 * One of the frame's places, in the panel or along a phone's foot (portalr ADR-0105), by its name:
 * how many wait there follows it.
 */
const place = (page: Page, name: string) =>
  page
    .getByRole("navigation", { name: "Places" })
    .getByRole("link", { name: new RegExp(`^${name}( \\d+ waiting for you)?$`) });

/**
 * Go to a page of the workspace's by its name: a place; the chats, which the search finds whether
 * or not there is one yet; or the runs, which the automations lead to.
 */
export async function goTo(page: Page, name: string) {
  if (name === "Chats") {
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await page.getByRole("combobox", { name: "Search or go to" }).fill(name);
    await page
      .getByRole("group", { name: "Go to" })
      .getByRole("option", { name, exact: true })
      .click();
  } else if (name === "Runs") {
    await place(page, "Automations").click();
    await page.getByRole("main").getByRole("link", { name, exact: true }).click();
  } else {
    await place(page, name).click();
  }
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
}

When("they open the workspace's {word}", async ({ page }, area: string) => {
  await goTo(page, area.charAt(0).toUpperCase() + area.slice(1));
});

When("{word} signs in", async ({ page }, person: string) => {
  await signIn(page, person, password(person));
});

/** The account's menu, which holds signing out: every signed-in screen has it. */
export const account = (page: Page) => page.getByRole("button", { name: /^Account: / });

Given("{word} has signed in", async ({ page }, person: string) => {
  await signIn(page, person, password(person));
  await expect(account(page)).toBeVisible();
});

When(
  "{word} signs in with the password {string}",
  async ({ page }, person: string, secret: string) => {
    await signIn(page, person, secret);
  },
);

When("they choose the tenant {string}", async ({ page }, tenant: string) => {
  await page
    .getByRole("navigation", { name: "Tenants" })
    .getByRole("link", { name: tenant })
    .click();
});

When("they open the workspace {string}", async ({ page }, workspace: string) => {
  await page
    .getByRole("list", { name: "Workspaces" })
    .getByRole("link", { name: workspace, exact: true })
    .click();
});

When("they go back to every workspace in {string}", async ({ page }, tenant: string) => {
  await page.getByRole("button", { name: /^Workspace: / }).click();
  await page.getByRole("menuitem", { name: `Every workspace in ${tenant}` }).click();
});

When("they go to the workspace {string} by the switcher", async ({ page }, workspace: string) => {
  await page.getByRole("button", { name: /^Workspace: / }).click();
  await page.getByRole("menuitemradio", { name: workspace }).click();
});

When("they sign out", async ({ page }) => {
  await account(page).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
});

Then("they are in the workspace {string}", async ({ page }, workspace: string) => {
  await expect(page.getByRole("button", { name: /^Workspace: / })).toHaveAccessibleName(
    new RegExp(`, ${workspace}$`),
  );
});

Then("they see the page {string}", async ({ page }, title: string) => {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
});

Then(
  "they see the workspaces {string} and {string}",
  async ({ page }, one: string, other: string) => {
    // Each workspace is a row named by a link to its Home.
    const workspaces = page.getByRole("list", { name: "Workspaces" });
    for (const name of [one, other]) {
      await expect(workspaces.getByRole("link", { name, exact: true })).toBeVisible();
    }
    await expect(workspaces.getByRole("listitem")).toHaveCount(2);
  },
);

Then("they see the workspace {string}", async ({ page }, workspace: string) => {
  await expect(
    page
      .getByRole("list", { name: "Workspaces" })
      .getByRole("link", { name: workspace, exact: true }),
  ).toBeVisible();
});

Then("they see {string}", async ({ page }, text: string) => {
  await expect(page.getByText(text)).toBeVisible();
});

Then("they are told {string}", async ({ page }, text: string) => {
  await expect(page.getByLabel("Password")).toHaveAccessibleDescription(text);
});
