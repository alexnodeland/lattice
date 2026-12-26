/**
 * A row's own menu (portalr ADR-0108), in the kit's `Row` and in the panel's `SideItem`: its "…"
 * button is there for a mouse where the row is hovered or holds the focus, takes its room always,
 * and is no part of the row's link.
 */

import { expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { RowMenu } from "./menu";
import { Row, RowLink, Rows } from "./rows";
import { SideItem, SideList } from "./side-list";

const menu = (onSelect = () => undefined) => (
  <RowMenu label="Options for Kitchen plan" items={[{ label: "Rename…", onSelect }]} />
);
const shown = (button: Element) => Number.parseFloat(getComputedStyle(button).opacity);

function List() {
  return (
    <Rows label="Chats">
      <Row name={<RowLink href="#kitchen">Kitchen plan</RowLink>} corner={menu()} />
      <Row name={<RowLink href="#garden">Garden</RowLink>} />
    </Rows>
  );
}

test("a row's menu button shows as the row is hovered, and goes again, taking its room all the while", async () => {
  const screen = await render(<List />);
  const button = screen.getByRole("button", { name: "Options for Kitchen plan" });
  const row = screen.getByRole("listitem").first();
  const place = button.element().getBoundingClientRect();
  expect(place.width).toBeGreaterThan(0);
  await expect.poll(() => shown(button.element())).toBe(0);
  await userEvent.hover(row);
  await expect.poll(() => shown(button.element())).toBe(1);
  // Nothing moved as it showed.
  expect(button.element().getBoundingClientRect().toJSON()).toEqual(place.toJSON());
  await userEvent.unhover(row);
  await expect.poll(() => shown(button.element())).toBe(0);
});

test("the keyboard reaches a row's link, then its button, which shows while the focus is on either", async () => {
  const screen = await render(<List />);
  const button = screen.getByRole("button", { name: "Options for Kitchen plan" });
  await userEvent.tab();
  expect(document.activeElement).toBe(screen.getByRole("link", { name: "Kitchen plan" }).element());
  await expect.poll(() => shown(button.element())).toBe(1);
  await userEvent.tab();
  expect(document.activeElement).toBe(button.element());
  await expect.poll(() => shown(button.element())).toBe(1);
  await userEvent.tab();
  await expect.poll(() => shown(button.element())).toBe(0);
});

test("the button is beside the row's link, never inside it, and above the link that covers the row", async () => {
  const screen = await render(<List />);
  const button = screen.getByRole("button", { name: "Options for Kitchen plan" }).element();
  expect(button.closest("a")).toBeNull();
  const box = button.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  expect(hit?.closest("button")).toBe(button);
});

test("while its menu is open the button stays, wherever the pointer goes", async () => {
  const onSelect = vi.fn();
  const screen = await render(
    <Rows label="Chats">
      <Row name={<RowLink href="#kitchen">Kitchen plan</RowLink>} corner={menu(onSelect)} />
    </Rows>,
  );
  const button = screen.getByRole("button", { name: "Options for Kitchen plan" });
  await button.click();
  await userEvent.unhover(button);
  await expect.element(screen.getByRole("menu")).toBeVisible();
  await expect.poll(() => shown(button.element())).toBe(1);
  await screen.getByRole("menuitem", { name: "Rename…" }).click();
  expect(onSelect).toHaveBeenCalledOnce();
});

function Side() {
  return (
    <SideList label="Chats">
      <SideItem render={<a href="#kitchen" />} menu={menu()}>
        A very long name of a chat that goes on and on and on and on and on
      </SideItem>
      <SideItem render={<a href="#garden" />}>Garden</SideItem>
    </SideList>
  );
}

test("in the panel the button is at the item's end, its name cut short of it, hidden or shown", async () => {
  const screen = await render(<Side />);
  const button = screen.getByRole("button", { name: "Options for Kitchen plan" });
  const link = screen.getByRole("link", { name: /^A very long/ }).element();
  const item = screen.getByRole("listitem").first();
  expect(button.element().closest("a")).toBeNull();
  await expect.poll(() => shown(button.element())).toBe(0);
  const words = link.querySelector("span") as HTMLElement;
  // The name stops where the button starts, hidden or shown: nothing moves.
  expect(words.getBoundingClientRect().right).toBeLessThanOrEqual(
    button.element().getBoundingClientRect().left,
  );
  expect(words.scrollWidth).toBeGreaterThan(words.clientWidth);
  const before = words.getBoundingClientRect().toJSON();
  await userEvent.hover(item);
  await expect.poll(() => shown(button.element())).toBe(1);
  expect(words.getBoundingClientRect().toJSON()).toEqual(before);
  await userEvent.tab();
  expect(document.activeElement).toBe(link);
  await userEvent.tab();
  expect(document.activeElement).toBe(button.element());
});

test("an item with no menu has none of it: no button, and its name keeps the whole line", async () => {
  const screen = await render(<Side />);
  expect(screen.getByRole("button").elements()).toHaveLength(1);
  const garden = screen.getByRole("link", { name: "Garden" }).element();
  expect(Number.parseFloat(getComputedStyle(garden).paddingInlineEnd)).toBeLessThan(
    Number.parseFloat(
      getComputedStyle(screen.getByRole("link", { name: /^A very long/ }).element())
        .paddingInlineEnd,
    ),
  );
});

test("a name too long to break never pushes a row's menu button out of the row", async () => {
  const screen = await render(
    <div style={{ width: 300 }}>
      <Rows label="Chats">
        <Row name={<RowLink href="#long">{"x".repeat(200)}</RowLink>} corner={menu()} meta="said" />
      </Rows>
    </div>,
  );
  const row = screen.getByRole("listitem").element().getBoundingClientRect();
  const box = screen.getByRole("button").element().getBoundingClientRect();
  expect(box.width).toBeGreaterThanOrEqual(32);
  expect(box.right).toBeLessThanOrEqual(row.right);
});
