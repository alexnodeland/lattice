/**
 * A page's own bar (portalr ADR-0108): its title at the top of the page, over what scrolls, with
 * what is done with it in the title's own menu, and the frame's part of the row at its start.
 */

import { useState } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { focusPageHeading } from "./after-navigation";
import { IconButton } from "./icon-button";
import { glyphs } from "./icons";
import type { MenuItem } from "./menu";
import { BarTitle, PageBar } from "./page-bar";
import { axeViolations } from "./test/axe";
import { Side } from "./test/side";
import { viewport } from "./test/viewport";

afterEach(() => localStorage.clear());

const TITLE = "Move the photo library";
const LONG =
  "Why the door sensor on the garden side of the house drops out every night at three, and what each of the four batteries read as it did";
const bar = () => document.querySelector("[data-frame-header]") as HTMLElement;
const box = (element: Element) => element.getBoundingClientRect();

function Chat({ title = TITLE, items = [] }: { title?: string; items?: readonly MenuItem[] }) {
  return (
    <>
      <PageBar end={<IconButton label="Share" icon={glyphs.userPlus} />}>
        <BarTitle title={title} items={items} />
      </PageBar>
      <div style={{ height: "300vh" }}>What was said</div>
    </>
  );
}

test("the title stays at the top over what scrolls, and is the page's heading, in the page", async () => {
  await viewport(1280);
  const screen = await render(
    <Side>
      <Chat />
    </Side>,
  );
  const heading = screen.getByRole("main").getByRole("heading", { level: 1, name: TITLE });
  await expect.element(heading).toBeVisible();
  // Nothing to do with it: no button, and so no sign of a menu.
  await expect.element(screen.getByRole("button", { name: TITLE })).not.toBeInTheDocument();
  const before = box(bar()).top;
  window.scrollTo(0, 900);
  await expect.poll(() => window.scrollY).toBe(900);
  expect(Math.abs(box(bar()).top - before)).toBeLessThan(1);
  // From one side of the page to the other: the title at its start, what is done at its end.
  const main = box(screen.getByRole("main").element());
  expect(box(heading.element()).left - main.left).toBeLessThan(32);
  expect(
    main.right - box(screen.getByRole("button", { name: "Share" }).element()).right,
  ).toBeLessThan(32);
  // What the keyboard or a link goes to stops under it.
  const clear = Number.parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop);
  expect(clear).toBeGreaterThanOrEqual(box(bar()).bottom);
  window.scrollTo(0, 0);
  expect(focusPageHeading()).toBe(true);
  expect(document.activeElement).toBe(heading.element());
  expect(await axeViolations(document.body)).toEqual([]);
});

test("where something can be done with it, the title opens its menu, under its start", async () => {
  await viewport(1280);
  const restrict = vi.fn();
  const screen = await render(
    <Side>
      <Chat items={[{ label: "Restrict", onSelect: restrict }]} />
    </Side>,
  );
  // The heading and the button are both named by the title alone.
  await expect
    .element(screen.getByRole("heading", { level: 1, name: TITLE, exact: true }))
    .toBeVisible();
  const button = screen.getByRole("button", { name: TITLE, exact: true });
  await expect.element(button).toHaveAttribute("aria-haspopup", "menu");
  await button.click();
  const menu = screen.getByRole("menu", { name: TITLE });
  await expect.element(menu).toBeVisible();
  await expect
    .poll(() => Math.abs(box(menu.element()).left - box(button.element()).left))
    .toBeLessThan(2);
  expect(await axeViolations(menu.element())).toEqual([]);
  await menu.getByRole("menuitem", { name: "Restrict" }).click();
  expect(restrict).toHaveBeenCalledOnce();
  await expect.element(button).toHaveFocus();
});

test("folded, the panel's pill and the title are one row, and a key that folds it has its way back", async () => {
  await viewport(1280);
  const screen = await render(
    <Side>
      <Chat />
    </Side>,
  );
  await expect.element(screen.getByRole("heading", { level: 1 })).toBeVisible();
  screen.getByRole("button", { name: "Hide the panel" }).element().focus();
  await userEvent.keyboard("{Enter}");
  const back = screen.getByRole("button", { name: "Show the panel" });
  await expect.element(back).toHaveFocus();
  expect(document.querySelectorAll("[data-frame-header]")).toHaveLength(1);
  expect(bar().contains(back.element())).toBe(true);
  const heading = box(screen.getByRole("heading", { level: 1 }).element());
  const pill = box(back.element());
  expect(heading.left).toBeGreaterThan(pill.right);
  expect(Math.abs((heading.top + heading.bottom) / 2 - (pill.top + pill.bottom) / 2)).toBeLessThan(
    2,
  );
  await userEvent.keyboard("{Enter}");
  await expect.element(screen.getByRole("button", { name: "Hide the panel" })).toHaveFocus();
});

test("a page with no bar of its own, as one still being read, has the frame's", async () => {
  await viewport(900);
  function Page() {
    const [read, setRead] = useState(false);
    return (
      <Side>
        {read ? (
          <Chat />
        ) : (
          <button type="button" onClick={() => setRead(true)}>
            Read it
          </button>
        )}
      </Side>
    );
  }
  const screen = await render(<Page />);
  const back = screen.getByRole("button", { name: "Show the panel" });
  await expect.element(screen.getByRole("banner").getByRole("button").first()).toBeVisible();
  await screen.getByRole("button", { name: "Read it" }).click();
  await expect.element(screen.getByRole("main").getByRole("heading", { level: 1 })).toBeVisible();
  await expect.element(back).toBeVisible();
  await expect.element(screen.getByRole("banner")).not.toBeInTheDocument();
});

test("a title too long for the row is cut, and the page is no wider for it", async () => {
  await viewport(900);
  const screen = await render(
    <Side>
      <Chat title={LONG} items={[{ label: "Restrict", onSelect: vi.fn() }]} />
    </Side>,
  );
  const share = screen.getByRole("button", { name: "Share" });
  await expect.element(share).toBeVisible();
  expect(box(share.element()).right).toBeLessThanOrEqual(window.innerWidth);
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(window.innerWidth);
  await expect.element(screen.getByRole("heading", { level: 1 })).toHaveTextContent(LONG);
  await expect.element(page.getByRole("button", { name: LONG })).toHaveAttribute("title", LONG);
});
