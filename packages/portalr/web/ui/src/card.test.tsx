import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import { Card } from "./card";
import { contrast, over, token } from "./test/colours";

test("a card is a film of the surface with a lit rim, its text readable on what is under it", async () => {
  const screen = await render(<Card>Approve publish?</Card>);
  const style = getComputedStyle(screen.getByText("Approve publish?").element());
  expect(style.backgroundColor).toBe(token("card"));
  expect(style.boxShadow).toContain("inset");
  const seen = over(style.backgroundColor, token("paper"));
  expect(contrast(style.color, seen)).toBeGreaterThanOrEqual(7);
});

test("a card renders as the element it is given, such as a named section", async () => {
  const screen = await render(
    <Card render={<section aria-label="Approve publish?" />}>The agent wants to publish.</Card>,
  );
  await expect.element(screen.getByRole("region", { name: "Approve publish?" })).toBeVisible();
});
