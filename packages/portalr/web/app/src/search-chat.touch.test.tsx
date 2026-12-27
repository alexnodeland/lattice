/**
 * A phone's search of what was said in a chat (portalr ADR-0120): a sheet, whose results and field
 * are a finger's size, whose choice takes the reader to the place and gives the chat back, with the
 * way back to the results where they were.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { axeViolations } from "../../ui/src/test/axe";
import { chat, FILES, TOTAL } from "./test/search";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

test("the menu opens the search as a sheet, of fingers' sizes, and a choice gives the chat back at the place, with the way back", async () => {
  await page.viewport(375, 667);
  const { dialog, screen, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [FILES, TOTAL], next: null }),
  });
  await fromMenu();
  expect(dialog.element().getAttribute("aria-modal")).toBe("true");
  await field.fill("invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  for (const row of dialog.getByRole("button", { name: /Message|Result/ }).elements()) {
    expect(row.getBoundingClientRect().height).toBeGreaterThanOrEqual(44);
  }
  expect(field.element().getBoundingClientRect().height).toBeGreaterThanOrEqual(44);
  // Nothing runs off the sheet's side.
  expect(dialog.element().scrollWidth).toBeLessThanOrEqual(dialog.element().clientWidth);
  expect(await axeViolations(document.body)).toEqual([]);
  await dialog.getByRole("button", { name: /Result · Read a file/ }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  const place = document.getElementById("said-5") as HTMLElement;
  await expect.poll(() => document.activeElement).toBe(place);
  await expect.element(screen.getByText("The invoice total is 4,200 euros.").first()).toBeVisible();
  // The group opened beneath, never in a second sheet over the place.
  expect(screen.getByRole("dialog").elements()).toHaveLength(0);
  const back = screen.getByRole("button", { name: "Back to the search" });
  expect(back.element().getBoundingClientRect().height).toBeGreaterThanOrEqual(44);
  const put = screen.getByRole("button", { name: "Stop offering the way back to the search" });
  expect(put.element().getBoundingClientRect().height).toBeGreaterThanOrEqual(44);
  expect(put.element().getBoundingClientRect().width).toBeGreaterThanOrEqual(44);
  await back.click();
  await expect.element(dialog).toBeVisible();
  await expect.element(field).toHaveValue("invoice");
});
