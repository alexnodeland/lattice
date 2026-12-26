/**
 * The app's frame on a phone (portalr ADR-0105): no panel, its places along the window's foot, and
 * what a page floats at its top.
 */

import { expect, test } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { axeViolations } from "./test/axe";
import { Side } from "./test/side";

const FINGER = 44;

test("a phone has its places at the window's foot, each a finger's size, and no panel", async () => {
  await page.viewport(360, 740);
  const screen = await render(<Side />);
  expect(document.querySelector("[data-side-panel]")).toBeNull();
  const bar = document.querySelector("[data-tab-bar]") as HTMLElement;
  // It floats, a little above the window's foot (portalr ADR-0103).
  const { bottom } = bar.getBoundingClientRect();
  expect(bottom).toBeLessThan(window.innerHeight);
  expect(bottom).toBeGreaterThan(window.innerHeight - 16);
  const places = screen.getByRole("navigation", { name: "Places" }).getByRole("link");
  expect(places.elements()).toHaveLength(5);
  for (const place of places.elements()) {
    const { width, height } = place.getBoundingClientRect();
    expect(width).toBeGreaterThanOrEqual(FINGER);
    expect(height).toBeGreaterThanOrEqual(FINGER);
    // Its word whole, at 360 pixels too.
    const word = place.querySelector("span.truncate") as HTMLElement;
    expect(word.scrollWidth).toBeLessThanOrEqual(word.clientWidth);
  }
  await expect
    .element(screen.getByRole("link", { name: "Inbox 4 waiting for you" }))
    .toHaveAttribute("aria-current", "page");
  expect(await axeViolations(document.body)).toEqual([]);
});

test("what a page floats at its top stays there, and one without it starts with its title", async () => {
  const screen = await render(
    <Side>
      <div style={{ height: "300vh" }} />
    </Side>,
  );
  window.scrollTo(0, 800);
  const bar = screen.getByRole("banner").element();
  await expect.poll(() => bar.getBoundingClientRect().top).toBeGreaterThanOrEqual(0);
  expect(bar.getBoundingClientRect().top).toBeLessThan(16);
  await screen.rerender(<Side bar={null} tabs={null} />);
  await expect.element(screen.getByRole("banner")).not.toBeInTheDocument();
  expect(document.querySelector("[data-tab-bar]")).toBeNull();
});
