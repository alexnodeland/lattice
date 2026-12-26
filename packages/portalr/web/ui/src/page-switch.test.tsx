import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import { PageSwitch, PageSwitchLink } from "./page-switch";

test("a switch between pages is named, its parts are links, and the one open is marked", async () => {
  const screen = await render(
    <PageSwitch label="Automations and their runs">
      <PageSwitchLink href="#rules" aria-current="page">
        Automations
      </PageSwitchLink>
      <PageSwitchLink href="#runs">Runs</PageSwitchLink>
    </PageSwitch>,
  );
  const parts = screen
    .getByRole("navigation", { name: "Automations and their runs" })
    .getByRole("link");
  expect(parts.elements().map((part) => part.getAttribute("href"))).toEqual(["#rules", "#runs"]);
  const [open, other] = parts.elements().map((part) => getComputedStyle(part));
  expect(open?.backgroundColor).not.toBe(other?.backgroundColor);
  // Told by weight as well as by its ground.
  expect(Number(open?.fontWeight)).toBeGreaterThan(Number(other?.fontWeight));
});
