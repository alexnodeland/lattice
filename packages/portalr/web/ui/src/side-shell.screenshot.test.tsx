/**
 * The app's frame, pinned by screenshots (portalr ADR-0105): the panel beside the page, folded
 * away, and over a narrow page, in each scheme and under forced colours. The baselines are
 * Linux's, made in CI.
 */

import { afterEach, expect, onTestFinished, test } from "vitest";
import { commands, page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { dark } from "./test/colours";
import { Side } from "./test/side";
import { viewport } from "./test/viewport";

afterEach(() => localStorage.clear());

async function shown(width: number) {
  await viewport(width, 720);
  await render(
    <div data-testid="frame">
      <Side />
    </div>,
  );
  await Promise.all([document.fonts.load('1em "Geist"'), document.fonts.load('600 1em "Geist"')]);
  await document.fonts.ready;
  await commands.pointerAway();
}

async function matches(name: string) {
  await expect(page.getByTestId("frame")).toMatchScreenshot(`${name}-${dark ? "dark" : "light"}`, {
    screenshotOptions: { animations: "disabled" },
  });
}

test("the panel beside the page", async () => {
  await shown(1100);
  await matches("side-wide");
});

test("the panel folded away", async () => {
  await shown(1100);
  await page.getByRole("button", { name: "Hide the panel" }).click();
  await commands.pointerAway();
  await matches("side-folded");
});

test("the panel over a narrow page", async () => {
  await shown(700);
  await page.getByRole("button", { name: "Show the panel" }).click();
  await commands.pointerAway();
  await matches("side-over");
});

test("the panel under forced colours", async () => {
  await commands.forcedColors(true);
  onTestFinished(() => commands.forcedColors(false));
  await shown(1100);
  await matches("side-forced-colours");
});
