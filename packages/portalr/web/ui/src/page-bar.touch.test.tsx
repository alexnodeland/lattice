/** A page's own bar on a phone (portalr ADR-0108): the way back, the title, and what is at its end. */

import { expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { IconButton } from "./icon-button";
import { glyphs } from "./icons";
import { BarTitle, PageBar } from "./page-bar";
import { axeViolations } from "./test/axe";
import { Side } from "./test/side";

const FINGER = 44;
const box = (element: Element) => element.getBoundingClientRect();
const back = (
  <IconButton label="All chats" icon={glyphs.chevronLeft} render={<a href="#chats" />} />
);
const file = <IconButton label="Latest file" icon={glyphs.fileText} render={<a href="#file" />} />;

for (const [what, title] of [
  ["short", "Tax papers 2026"],
  ["long", "Why the door sensor on the garden side of the house drops out every night"],
] as const) {
  test(`a ${what} title is in the middle, between the way back and the file, each a finger's size`, async () => {
    await page.viewport(360, 740);
    const screen = await render(
      <Side bar={{ start: back }} tabs={null}>
        <PageBar end={file}>
          <BarTitle title={title} items={[{ label: "Restrict", onSelect: vi.fn() }]} />
        </PageBar>
        <div style={{ height: "300vh" }}>What was said</div>
      </Side>,
    );
    const parts = [
      screen.getByRole("link", { name: "All chats" }),
      screen.getByRole("button", { name: title }),
      screen.getByRole("link", { name: "Latest file" }),
    ];
    for (const part of parts) {
      await expect.element(part).toBeVisible();
      expect(box(part.element()).height).toBeGreaterThanOrEqual(FINGER);
      expect(box(part.element()).width).toBeGreaterThanOrEqual(FINGER);
    }
    const [first, middle, last] = parts.map((part) => box(part.element())) as [
      DOMRect,
      DOMRect,
      DOMRect,
    ];
    expect(first.right).toBeLessThan(middle.left);
    expect(middle.right).toBeLessThan(last.left);
    expect(Math.abs((middle.left + middle.right) / 2 - window.innerWidth / 2)).toBeLessThan(2);
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(window.innerWidth);
    expect(await axeViolations(document.body)).toEqual([]);
  });
}

test("with nothing at its end the title is in the middle still", async () => {
  await page.viewport(360, 740);
  const screen = await render(
    <Side bar={{ start: back }} tabs={null}>
      <PageBar>
        <BarTitle title="Tax papers 2026" items={[]} />
      </PageBar>
    </Side>,
  );
  const heading = screen.getByRole("heading", { level: 1 });
  await expect.element(heading).toBeVisible();
  const { left, right } = box(heading.element());
  expect(Math.abs((left + right) / 2 - window.innerWidth / 2)).toBeLessThan(2);
});
