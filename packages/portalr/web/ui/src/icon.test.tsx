import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import { Button } from "./button";
import { Icon } from "./icon";
import { glyphs } from "./icons";

test("an icon is hidden, so the word beside it names the control", async () => {
  const screen = await render(
    <Button>
      <Icon icon={glyphs.plus} />
      New thread
    </Button>,
  );
  const button = screen.getByRole("button", { name: "New thread" }).element();
  const svg = button.querySelector("svg");
  expect(svg?.getAttribute("aria-hidden")).toBe("true");
  expect(svg?.getAttribute("focusable")).toBe("false");
});

test("an icon is Phosphor's path, filled in the text's colour, and marked as the kit's own", async () => {
  const screen = await render(<Icon icon={glyphs.check} />);
  const svg = screen.container.querySelector("svg");
  expect(svg?.getAttribute("viewBox")).toBe("0 0 256 256");
  expect(svg?.getAttribute("fill")).toBe("currentColor");
  expect(svg?.getAttribute("stroke")).toBeNull();
  expect(svg?.hasAttribute("data-glyph")).toBe(true);
  expect(svg?.querySelector("path")?.getAttribute("d")).toBe(glyphs.check);
});
