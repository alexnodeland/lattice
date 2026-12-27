import { expect, type Page } from "@playwright/test";
import { Then, When } from "./fixtures";

When("they open Settings for the tenant", async ({ page }) => {
  await page
    .getByRole("navigation", { name: "Tenant" })
    .getByRole("link", { name: "Settings" })
    .click();
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toHaveText("Settings");
  await expect(heading).toBeFocused();
  await expect(page.getByRole("list", { name: "Connected apps, on the tenant" })).toBeVisible();
});

/** A setting's line: its name, and in few words what applies. */
const lineOf = (page: Page, name: string) =>
  page
    .getByRole("main")
    .getByRole("button")
    .and(page.locator("[aria-expanded]"))
    .filter({
      has: page.getByText(name, { exact: true }),
    });

When("they open {string}", async ({ page }, name: string) => {
  const line = lineOf(page, name);
  await expect(line).toHaveAttribute("aria-expanded", "false");
  await line.click();
  await expect(line).toHaveAttribute("aria-expanded", "true");
});

Then("the line of {string} says {int}", async ({ page }, name: string, value: number) => {
  await expect(lineOf(page, name).getByText(`${value}`, { exact: true })).toBeVisible();
});

When("they lower {string} to {int}", async ({ page }, name: string, value: number) => {
  await page.getByRole("textbox", { name }).fill(`${value}`);
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("status").filter({ hasText: `${name}: ${value} applies.` }),
  ).toBeVisible();
});

/** A setting's row, by its name. */
const rowOf = (page: Page, name: string) =>
  page.getByRole("listitem").filter({ has: page.getByRole("textbox", { name }) });

Then("{int} applies to {string}, set here", async ({ page }, value: number, name: string) => {
  await expect(rowOf(page, name).getByText(`Applies: ${value}.`)).toBeVisible();
  await expect(rowOf(page, name).getByText(new RegExp(`^Set here to ${value} by `))).toBeVisible();
  await expect(page.getByRole("textbox", { name })).toHaveValue(`${value}`);
});

When("they try to raise {string} to {int}", async ({ page }, name: string, value: number) => {
  await page.getByRole("textbox", { name }).fill(`${value}`);
  await page.getByRole("button", { name: "Save FreeCAD's tries an hour" }).click();
});

Then("they are told it may be at most {int}, the default", async ({ page }, ceiling: number) => {
  await expect(
    page.getByRole("textbox", { name: "FreeCAD's tries an hour" }),
  ).toHaveAccessibleDescription(
    new RegExp(`it may be at most ${ceiling} here, as the deployment set it\\.`),
  );
});

When("they set {string} back to the default", async ({ page }, name: string) => {
  await page.getByRole("button", { name: `Use the default for ${name}` }).click();
  await expect(page.getByRole("status").filter({ hasText: `${name}: ` })).toBeVisible();
});

Then("{int} applies to {string}", async ({ page }, value: number, name: string) => {
  await expect(rowOf(page, name).getByText(`Applies: ${value}.`)).toBeVisible();
});

When(
  "they uncheck {string} in {string} and save",
  async ({ page }, tool: string, setting: string) => {
    await page.getByRole("group", { name: setting }).getByRole("checkbox", { name: tool }).click();
    await page.getByRole("button", { name: `Save ${setting}` }).click();
    await expect(page.getByRole("status").filter({ hasText: `${setting}: ` })).toBeVisible();
  },
);

Then("{string} is unchecked in {string}", async ({ page }, tool: string, setting: string) => {
  const box = page.getByRole("group", { name: setting }).getByRole("checkbox", { name: tool });
  await expect(box).not.toBeChecked();
});

Then("{string} is checked in {string}", async ({ page }, tool: string, setting: string) => {
  const box = page.getByRole("group", { name: setting }).getByRole("checkbox", { name: tool });
  await expect(box).toBeChecked();
});

/** A switch's row: it is told in words, "On" and "Off", never by a colour alone. */
const switchOf = (page: Page, name: string) => page.getByRole("radiogroup", { name });

/** The row of a switch, which says what applies to it, as other switches' rows say of theirs. */
const switchRowOf = (page: Page, name: string) =>
  page.getByRole("listitem").filter({ has: switchOf(page, name) });

Then("{string} is on, in words", async ({ page }, name: string) => {
  await expect(switchOf(page, name).getByRole("radio", { name: "On" })).toBeChecked();
  await expect(switchRowOf(page, name).getByText("Applies: on.")).toBeVisible();
});

When(
  "they choose {string} for {string} and save",
  async ({ page }, choice: string, name: string) => {
    await switchOf(page, name).getByRole("radio", { name: choice }).click();
    await page.getByRole("button", { name: `Save ${name}` }).click();
    await expect(page.getByRole("status").filter({ hasText: `${name}: ` })).toBeVisible();
  },
);

Then("{string} is off, in words, set here", async ({ page }, name: string) => {
  await expect(switchOf(page, name).getByRole("radio", { name: "Off" })).toBeChecked();
  await expect(switchRowOf(page, name).getByText("Applies: off.")).toBeVisible();
  await expect(switchRowOf(page, name).getByText(/^Set here to off by /)).toBeVisible();
});
