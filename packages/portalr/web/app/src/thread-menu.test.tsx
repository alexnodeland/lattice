import type { ThreadContext } from "@portalr/client";
import axe from "axe-core";
import { expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { type Fill, ThreadMenu } from "./thread-menu";

const done = { outcome: "done", result: { seq: 1 } } as never;

const FORTY: ThreadContext = {
  fill: {
    basis: "measured",
    estimated_tokens: 0,
    fraction: 0.4,
    used_tokens: 4000,
    window: { tokens: 10_000, source: "operator" },
  },
};

const fillOf = (rest: Partial<Fill> = {}): Fill => ({
  size: { read: FORTY, failed: false },
  offered: [],
  onOpen: () => undefined,
  ...rest,
});

test("the menu offers what may be done: sharing, and restricting by whether it is", async () => {
  const share = vi.fn();
  const restrict = vi.fn(async () => done);
  const screen = await render(
    <ThreadMenu restricted={false} onRestrict={restrict} onShare={share} fill={fillOf()} />,
  );
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await screen.getByRole("menuitem", { name: "Restrict" }).click();
  expect(restrict).toHaveBeenCalledOnce();
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await screen.getByRole("menuitem", { name: "Share…" }).click();
  expect(share).toHaveBeenCalledOnce();
});

test("a restricted thread's item lifts it, and a refusal is said", async () => {
  const screen = await render(
    <ThreadMenu
      restricted
      onRestrict={async () => ({ outcome: "refused", status: 403, reasons: ["not yours"] })}
      onShare={null}
      fill={fillOf()}
    />,
  );
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await expect.element(screen.getByRole("menuitem", { name: "Share…" })).not.toBeInTheDocument();
  await screen.getByRole("menuitem", { name: "Lift restriction" }).click();
  await expect.element(screen.getByRole("alert")).toHaveTextContent("That wasn't done: not yours");
});

test("someone who may do nothing sees no menu", async () => {
  const screen = await render(
    <ThreadMenu restricted={null} onRestrict={vi.fn()} onShare={null} fill={fillOf()} />,
  );
  await expect.element(screen.getByRole("button")).not.toBeInTheDocument();
});

test("the menu asks for how full the chat is as it opens and not before, says it, and is described by it", async () => {
  const onOpen = vi.fn();
  const menuOf = (fill: Partial<Fill>) => (
    <ThreadMenu
      restricted={false}
      onRestrict={vi.fn()}
      onShare={vi.fn()}
      fill={fillOf({ onOpen, ...fill })}
    />
  );
  const screen = await render(menuOf({ size: { read: undefined, failed: false } }));
  await expect.element(screen.getByRole("button", { name: "Chat actions" })).toBeVisible();
  expect(onOpen).not.toHaveBeenCalled();
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await expect.element(screen.getByText("Checking how full this chat is…")).toBeVisible();
  expect(onOpen).toHaveBeenCalledOnce();
  await screen.rerender(menuOf({}));
  await expect.element(screen.getByText("4,000 of 10,000 tokens used (40%).")).toBeVisible();
  // The menu stays what it was: its items, and the figure above them.
  const menu = screen.getByRole("menu");
  await expect.element(menu.getByRole("menuitem")).toHaveLength(2);
  expect(menu.element().querySelector("[aria-hidden] > div > [style]")).not.toBeNull();
  // Announced as the menu opens: the menu is described by the sentence.
  const said = menu.element().getAttribute("aria-describedby") ?? "";
  expect(document.getElementById(said)?.textContent).toBe("4,000 of 10,000 tokens used (40%).");
  const { violations } = await axe.run(menu.element(), { resultTypes: ["violations"] });
  expect(violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.failureSummary}`))).toEqual([]);
  // Nothing in it takes the arrow keys: the first arrow goes to an item.
  await userEvent.keyboard("{ArrowDown}");
  await expect.element(menu.getByRole("menuitem", { name: "Share…" })).toHaveFocus();
  // Closing it asks nothing.
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("menu")).not.toBeInTheDocument();
  expect(onOpen).toHaveBeenCalledOnce();
});

test("a read that is refused says so in the menu, and the menu still works", async () => {
  const share = vi.fn();
  const screen = await render(
    <ThreadMenu
      restricted={false}
      onRestrict={vi.fn()}
      onShare={share}
      fill={fillOf({ size: { read: undefined, failed: true } })}
    />,
  );
  await screen.getByRole("button", { name: "Chat actions" }).click();
  await expect.element(screen.getByText("How full this chat is couldn't be read.")).toBeVisible();
  await screen.getByRole("menuitem", { name: "Share…" }).click();
  expect(share).toHaveBeenCalledOnce();
});
