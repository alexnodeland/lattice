import { expect, onTestFinished, test } from "vitest";
import { commands, page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { Tracker } from "./tracker";

const levels = [
  { key: "none", name: "Nothing spent" },
  { key: "under", name: "Under its share" },
  { key: "near", name: "Near its share" },
  { key: "over", name: "Over its share" },
];

test("a tracker names its levels, marks each block, and gives its figures as a table", async () => {
  await page.viewport(1024, 768);
  const screen = await render(
    <Tracker
      label="Spend against the budget's share"
      index="Day (UTC)"
      figure="Spend"
      levels={levels}
      blocks={[
        { key: "a", name: "10-11", level: 0, figure: "$0.00" },
        { key: "b", name: "10-12", level: 1, figure: "$1.00" },
        { key: "c", name: "10-13", level: 3, figure: "$9.00" },
      ]}
    />,
  );
  const figure = screen.getByRole("figure", { name: "Spend against the budget's share" });
  await expect.element(figure).toBeVisible();
  expect(
    figure
      .getByRole("listitem")
      .elements()
      .map((item) => item.textContent),
  ).toEqual(levels.map((level) => level.name));
  // Each block is marked by its level, and named in its title.
  const blocks = [...document.querySelectorAll("[data-level]")];
  expect(blocks.map((block) => block.getAttribute("data-level"))).toEqual(["0", "1", "3"]);
  expect(blocks[2]?.getAttribute("title")).toBe("10-13: $9.00, Over its share");
  await figure.getByText("Show the figures").click();
  await expect
    .element(figure.getByRole("row", { name: "10-13" }))
    .toHaveTextContent("10-13$9.00Over its share");
});

test("a block past the levels is marked as the least, and named with none", async () => {
  await render(
    <Tracker
      label="Odd"
      index="Day"
      figure="Spend"
      levels={levels.slice(0, 1)}
      blocks={[{ key: "a", name: "10-11", level: 7, figure: "$1.00" }]}
    />,
  );
  const block = document.querySelector("[data-level]");
  expect(block?.getAttribute("title")).toBe("10-11: $1.00");
  const mark = document.querySelector("[data-level] > div");
  expect(mark?.getBoundingClientRect().height).toBeLessThan(4);
});

test("a level is a height, and only the one over its budget is in another colour", async () => {
  const screen = await render(
    <Tracker
      label="Heights"
      index="Day"
      figure="Spend"
      levels={levels}
      blocks={levels.map((level, at) => ({
        key: level.key,
        name: level.key,
        level: at,
        figure: "$1.00",
      }))}
    />,
  );
  const drawn = () =>
    [...screen.container.querySelectorAll<HTMLElement>("[data-level] > div")].map((mark) => ({
      height: mark.getBoundingClientRect().height,
      colour: getComputedStyle(mark).backgroundColor,
      hatched: getComputedStyle(mark).backgroundImage.includes("repeating-linear-gradient"),
    }));
  const apart = () => {
    const [none, under, near, over] = drawn();
    if (!(none && under && near && over)) {
      throw new Error("a level isn't drawn");
    }
    // Each is at least a quarter of the row taller than the one before it.
    expect(under.height - none.height).toBeGreaterThanOrEqual(8);
    expect(near.height - under.height).toBeGreaterThanOrEqual(8);
    expect(over.height - near.height).toBeGreaterThanOrEqual(8);
    expect(near.colour).toBe(under.colour);
    expect(over.colour).not.toBe(near.colour);
    expect([none, under, near, over].map((mark) => mark.hatched)).toEqual([
      false,
      false,
      false,
      true,
    ]);
  };
  apart();
  document.documentElement.dataset.cvd = "";
  onTestFinished(() => {
    delete document.documentElement.dataset.cvd;
  });
  apart();
  // Where the system chooses the colours, one is over by its hatch as well as its height.
  onTestFinished(() => commands.forcedColors(false));
  await commands.forcedColors(true);
  await expect.poll(() => matchMedia("(forced-colors: active)").matches).toBe(true);
  const forced = drawn();
  expect(new Set(forced.map((mark) => mark.colour)).size).toBe(1);
  expect(forced.map((mark) => mark.hatched)).toEqual([false, false, false, true]);
  // The legend's marks are the row's own, so a name is found by its height too.
  const legend = [...screen.container.querySelectorAll<HTMLElement>("li > span > span")];
  const heights = legend.map((mark) => mark.getBoundingClientRect().height);
  expect(heights).toEqual([...heights].sort((one, other) => one - other));
  expect(new Set(heights).size).toBe(levels.length);
});
