import { expect, type Page } from "@playwright/test";
import { started, Then, When } from "./fixtures";
import { origin, session } from "./runs";

/** The search of the chat, a dialog, a sheet on a phone. */
const dialog = (page: Page) => page.getByRole("dialog", { name: "Search this chat" });

const field = (page: Page) => dialog(page).getByRole("searchbox", { name: "Search this chat" });

/** What was found: each a button of its own, with who said it, when, what it was and the words. */
const found = (page: Page, text: string, by: string) =>
  dialog(page)
    .getByRole("list", { name: "What was found" })
    .getByRole("listitem")
    .filter({ hasText: text })
    // Who said it comes first in its line; the assistant's answer repeats the words, as "You said".
    .filter({ hasText: new RegExp(`^${by}`) });

When("they search the chat for {string}", async ({ page }, words: string) => {
  await page.getByRole("heading", { level: 1 }).getByRole("button").click();
  await page.getByRole("menuitem", { name: "Search this chat" }).click();
  await expect(dialog(page)).toBeVisible();
  await field(page).fill(words);
});

When("they search for {string}", async ({ page }, words: string) => {
  await field(page).fill(words);
});

Then("the search finds {string} said by {string}", async ({ page }, text: string, by: string) => {
  await expect(found(page, text, by)).toBeVisible();
  // The words found are marked in it, as text, never as markup.
  await expect(found(page, text, by).locator("mark").first()).toBeVisible();
});

Then(
  "the search marks {string} in {string} said by {string}",
  async ({ page }, word: string, text: string, by: string) => {
    // The server counts code points: after an emoji, the mark is still on the word.
    await expect(found(page, text, by).locator("mark")).toHaveText(word);
  },
);

Then("the search finds a result of a tool", async ({ page }) => {
  await expect(
    dialog(page)
      .getByRole("list", { name: "What was found" })
      .getByText(/^Result · /)
      .first(),
  ).toBeVisible();
});

Then("the search says that nothing was found for {string}", async ({ page }, words: string) => {
  await expect(dialog(page).getByText(`Nothing found for "${words}".`)).toBeVisible();
});

When("they go to {string} said by {string}", async ({ page }, text: string, by: string) => {
  await found(page, text, by).getByRole("button").click();
  await expect(dialog(page)).toHaveCount(0);
});

Then(
  "the chat shows {string} said by {string}, marked",
  async ({ page }, text: string, by: string) => {
    // A message is named for who said it.
    const place = page
      .getByRole("log", { name: "Messages" })
      .getByRole("listitem", { name: by, exact: true })
      .filter({ hasText: text });
    await expect(place).toBeFocused();
    await expect(place).toHaveAttribute("data-found", "");
    await expect(place).toBeInViewport();
  },
);

When("they go back to the search", async ({ page }) => {
  await page.getByRole("button", { name: "Back to the search" }).click();
  await expect(dialog(page)).toBeVisible();
});

Then(
  "the search has {string} and finds {string} said by {string}",
  async ({ page }, words: string, text: string, by: string) => {
    await expect(field(page)).toHaveValue(words);
    await expect(found(page, text, by)).toBeVisible();
  },
);

When("they restrict the note, so that only alice may see it", async ({ page, scenario }) => {
  const note = started(scenario.note);
  const restricted = await page.request.post(`${origin()}/grantr/v1/tenants/acme/restrictions`, {
    headers: { Authorization: `Bearer ${await session(page)}`, "X-Tenant": "acme" },
    data: { on: { kind: "artifact", workspace: "notes", id: note } },
  });
  expect(restricted.ok()).toBe(true);
});

When("they open the chat alice started by its address", async ({ page, scenario }) => {
  await page.goto(started(scenario.threadUrl));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(started(scenario.thread));
});

When("they close the search", async ({ page }) => {
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
});
