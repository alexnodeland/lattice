/**
 * Glass, the light behind the page, and cards (portalr ADR-0103): what floats blurs what is behind
 * it, a card never does, and a reader who asks for less transparency has neither glass nor light.
 */

import { afterEach, expect, test } from "vitest";
import { commands } from "vitest/browser";
import { render } from "vitest-browser-react";
import { Card } from "./card";
import { token } from "./test/colours";
import { Side } from "./test/side";

const style = (element: Element, part?: string) => getComputedStyle(element, part);
const LIGHTS = [
  [document.documentElement, "::before"],
  [document.body, "::before"],
  [document.body, "::after"],
] as const;

/** The scheme these tests run in, read before any of them asks the browser for something else. */
const dark = matchMedia("(prefers-color-scheme: dark)").matches;

async function shell() {
  const screen = await render(
    <Side>
      <Card>A card</Card>
    </Side>,
  );
  return {
    // Folded, on the narrow window a test starts at: the pill is the bar.
    bar: document.querySelector("[data-frame-header] > div") as Element,
    card: screen.getByText("A card").element(),
  };
}

afterEach(async () => {
  await commands.forcedColors(false);
  await commands.reduceTransparency(false);
});

test("a bar blurs what passes under it, and a card, of which a page may hold hundreds, doesn't", async () => {
  const { bar, card } = await shell();
  expect(style(bar).backgroundColor).toBe(token("glass-thick"));
  expect(style(bar).backdropFilter).toMatch(/^blur\(\d+px\) saturate\([\d.]+\)$/);
  expect(style(card).backgroundColor).toBe(token("card"));
  expect(style(card).backdropFilter).toBe("none");
});

test("what floats over a page's words blurs them itself, and the cards in it don't blur it again", async () => {
  const screen = await render(
    <div className="as-afloat">
      <div className="as-card">
        <div className="as-card">Inside</div>
      </div>
    </div>,
  );
  const inside = screen.getByText("Inside").element();
  expect(style(inside.parentElement as Element).backdropFilter).toMatch(/^blur\(/);
  expect(style(inside).backdropFilter).toBe("none");
});

test("glass that is a card itself leaves the cards in it bare", async () => {
  const screen = await render(
    <div className="as-glass-thick as-held">
      <div className="as-card">Held</div>
    </div>,
  );
  const held = screen.getByText("Held").element();
  expect(style(held).backgroundColor).toBe("rgba(0, 0, 0, 0)");
  expect(style(held).backdropFilter).toBe("none");
});

test("the light is three fixed bars behind the page, which a pointer passes through", async () => {
  for (const [element, part] of LIGHTS) {
    const light = style(element, part);
    expect(light.position).toBe("fixed");
    expect(light.zIndex).toBe("-1");
    expect(light.pointerEvents).toBe("none");
    expect(light.backgroundImage).toMatch(/^linear-gradient\(/);
  }
});

test("under forced colours there is no light, and a bar has a line round it", async () => {
  await commands.forcedColors(true);
  const { bar, card } = await shell();
  for (const [element, part] of LIGHTS) {
    expect(style(element, part).display).toBe("none");
  }
  expect(style(bar).borderTopStyle).toBe("solid");
  expect(style(card).borderTopStyle).toBe("solid");
});

test("asked for less transparency, the page has the plain surface for its glass and cards, and no light", async () => {
  const { bar, card } = await shell();
  await commands.reduceTransparency(true);
  await expect.poll(() => style(bar).backgroundColor).toBe(token("surface"));
  expect(style(card).backgroundColor).toBe(token("surface"));
  expect(style(bar).backdropFilter).toMatch(/^blur\(0px\)/);
  expect(style(document.body).getPropertyValue("--light-strength").trim()).toBe("0");
});

test("the tests after it have their own scheme and their reduced motion back", async () => {
  await commands.reduceTransparency(true);
  await commands.reduceTransparency(false);
  expect(matchMedia("(prefers-reduced-transparency: reduce)").matches).toBe(false);
  expect(matchMedia("(prefers-reduced-motion: reduce)").matches).toBe(true);
  expect(matchMedia("(prefers-color-scheme: dark)").matches).toBe(dark);
});
