/**
 * A phone's search (portalr ADR-0087), as the kit draws it: at the window's foot, above the
 * keyboard, and nothing axe finds wrong in it.
 */

import { expect, test } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { PaletteFrame } from "./palette-frame";
import { axeViolations } from "./test/axe";

test("docked, the search holds the window's foot, and axe finds nothing in it", async () => {
  await page.viewport(375, 667);
  const back = { current: null };
  await render(
    <PaletteFrame open onOpenChange={() => undefined} title="Search notes" finalFocus={back} docked>
      <input aria-label="Search or go to" />
    </PaletteFrame>,
  );
  const popup = document.querySelector("[data-docked]") as HTMLElement;
  await expect
    .poll(() => Math.round(popup.getBoundingClientRect().bottom))
    .toBe(window.innerHeight);
  expect(await axeViolations(popup)).toEqual([]);
});
