import { expect, test, vi } from "vitest";
import { render } from "vitest-browser-react";
import { StatCard } from "./stat-card";
import { StatusBadge } from "./status-badge";

test("a stat card is an article named by its title, with its figure and what it is", async () => {
  const screen = await render(
    <StatCard title="Members" figure="4">
      3 people and 1 service principal
    </StatCard>,
  );
  const card = screen.getByRole("article", { name: "Members" });
  await expect.element(card).toHaveAttribute("aria-busy", "false");
  await expect.element(card.getByText("4", { exact: true })).toBeVisible();
  await expect.element(card.getByText("3 people and 1 service principal")).toBeVisible();
  await expect.element(card.getByRole("link")).not.toBeInTheDocument();
});

test("a card with a page to open is its link, wherever it is pressed, but for what it can do", async () => {
  const again = vi.fn();
  const screen = await render(
    <StatCard
      title="Members"
      link={<a href="#members" />}
      figure="4"
      action={
        <button type="button" onClick={again}>
          Try again
        </button>
      }
    >
      3 people and 1 service principal
    </StatCard>,
  );
  const card = screen.getByRole("article", { name: "Members" });
  const link = card.getByRole("link", { name: "Members" }).element();
  const at = (element: Element) => {
    const { left, top, width, height } = element.getBoundingClientRect();
    return document.elementFromPoint(left + width / 2, top + height / 2);
  };
  // The figure and the line about it are under the link; the button is over it.
  expect(at(card.getByText("4", { exact: true }).element())).toBe(link);
  expect(at(card.getByText("3 people and 1 service principal").element())).toBe(link);
  await card.getByRole("button", { name: "Try again" }).click();
  expect(again).toHaveBeenCalledOnce();
});

test("a card that can't read says why, with its state as a badge", async () => {
  const screen = await render(
    <StatCard
      title="Spend"
      figure={null}
      badge={<StatusBadge tone="stopped">Not configured</StatusBadge>}
    >
      LiteLLM isn't configured.
    </StatCard>,
  );
  const card = screen.getByRole("article", { name: "Spend" });
  await expect.element(card.getByText("Not configured")).toBeVisible();
  await expect.element(card.getByText("LiteLLM isn't configured.")).toBeVisible();
});

test("a card being read is busy", async () => {
  const screen = await render(
    <StatCard title="Feedback" figure={null} busy>
      Reading…
    </StatCard>,
  );
  await expect
    .element(screen.getByRole("article", { name: "Feedback" }))
    .toHaveAttribute("aria-busy", "true");
});
