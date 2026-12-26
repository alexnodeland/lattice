import { expect, type Page } from "@playwright/test";
import { started, Then, When } from "./fixtures";

const panel = (page: Page) => page.locator("[data-side-panel]");
/** What a folded panel leaves in the window's corner. */
const pill = (page: Page) => page.getByRole("banner");

/** In the page of every chat, or the Inbox's: the chat the scenario started, as it is listed. */
const row = (page: Page, list: string, thread: string | null) =>
  page
    .getByRole("main")
    .getByRole("list", { name: list })
    .getByRole("listitem")
    .filter({ hasText: started(thread) });

const waiting = (page: Page, thread: string | null) => row(page, "Chats that need you", thread);

When("they show the chats that need them", async ({ page }) => {
  await page.getByRole("radio", { name: /^Needs you, / }).click();
  await expect(page).toHaveURL(/\/chats\?show=needs$/);
});

Then("their chat is listed as {string}", async ({ page, scenario }, status: string) => {
  await expect(row(page, "Chats", scenario.thread)).toContainText(status);
});

Then("their chat isn't among them", async ({ page, scenario }) => {
  await expect(page.getByRole("radio", { name: /^Needs you, / })).toBeChecked();
  await expect(row(page, "Chats", scenario.thread)).toHaveCount(0);
});

When("they search for their chat, and go to it", async ({ page, scenario }) => {
  const thread = started(scenario.thread);
  await page.keyboard.press("/");
  await page.getByRole("combobox", { name: "Search or go to" }).fill(thread);
  await expect(page.getByRole("option", { name: thread })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Enter");
});

/** In the panel, by its name alone, however far down the page of every chat it would be. */
When("they pick their chat in the panel", async ({ page, scenario }) => {
  await panel(page)
    .getByRole("link", { name: started(scenario.thread) })
    .click();
});

Then("their chat is open", async ({ page, scenario }) => {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(started(scenario.thread));
  await expect(page).toHaveURL(started(scenario.threadUrl));
});

Then("their chat waits there, and asks {string}", async ({ page, scenario }, asks: string) => {
  await expect(waiting(page, scenario.thread)).toContainText(asks);
});

/** Its questions, a step each: another scenario's chat may wait beside it, so only in its own. */
When(
  "they answer their chat there with {string} and {string}",
  async ({ page, scenario }, one: string, other: string) => {
    const asked = waiting(page, scenario.thread).getByRole("form", { name: "The agent asks" });
    await asked.getByRole("radio", { name: new RegExp(`^${one}( Recommended)?$`) }).click();
    await asked.getByRole("button", { name: "Next" }).click();
    await asked.getByRole("checkbox", { name: other, exact: true }).click();
    await asked.getByRole("button", { name: "Next" }).click();
    await asked.getByRole("button", { name: "Answer" }).click();
  },
);

When("they open their chat from there", async ({ page, scenario }) => {
  const thread = started(scenario.thread);
  await waiting(page, thread).getByRole("link", { name: thread }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(thread);
});

Then("their chat doesn't wait there", async ({ page, scenario }) => {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Inbox");
  await expect(waiting(page, scenario.thread)).toHaveCount(0);
});

When("they go to the address the proposals had", async ({ page }) => {
  await page.goto("t/acme/w/notes/proposals");
});

When("they fold the panel away", async ({ page }) => {
  await panel(page).getByRole("button", { name: "Hide the panel" }).click();
});

Then("the panel is folded, with a new chat still at hand", async ({ page }) => {
  await expect(pill(page).getByRole("link", { name: "New chat" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Places" })).toHaveCount(0);
});

When("they show the panel", async ({ page }) => {
  await pill(page).getByRole("button", { name: "Show the panel" }).click();
});

Then("they see the workspace's places", async ({ page }) => {
  await expect(page.getByRole("navigation", { name: "Places" })).toBeVisible();
});

/** Along the foot: at the window's bottom, whatever the page's length. */
Then("the places are along the window's foot", async ({ page }) => {
  const places = page.getByRole("navigation", { name: "Places" });
  const height = page.viewportSize()?.height ?? 0;
  // Asked until it holds: while the page is being drawn, the places have no box to measure.
  await expect.poll(async () => (await places.boundingBox())?.y ?? 0).toBeGreaterThan(height - 100);
});

Then("the chat has the window to itself, with its way back at the top", async ({ page }) => {
  await expect(page.getByRole("navigation", { name: "Places" })).toHaveCount(0);
  const row = page.locator("[data-frame-header]");
  await expect(row.getByRole("link", { name: /^All chats/ })).toBeInViewport();
  await expect(row.getByRole("heading", { level: 1 })).toBeInViewport();
});
