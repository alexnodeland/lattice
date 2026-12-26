import { expect, onTestFinished, test } from "vitest";
import { commands, userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { PageSwitch, PageSwitchLink } from "./page-switch";

test("a switch between pages is named, its parts are links, and the one open is marked", async () => {
  const screen = await render(
    <PageSwitch label="Automations and their runs">
      <PageSwitchLink href="#rules" aria-current="page">
        Automations
      </PageSwitchLink>
      <PageSwitchLink href="#runs">Runs</PageSwitchLink>
    </PageSwitch>,
  );
  const parts = screen
    .getByRole("navigation", { name: "Automations and their runs" })
    .getByRole("link");
  expect(parts.elements().map((part) => part.getAttribute("href"))).toEqual(["#rules", "#runs"]);
  const [open, other] = parts.elements().map((part) => getComputedStyle(part));
  expect(open?.backgroundColor).not.toBe(other?.backgroundColor);
  // Told by weight as well as by its ground.
  expect(Number(open?.fontWeight)).toBeGreaterThan(Number(other?.fontWeight));
});

/** Access's parts, the last of them open. */
const Access = () => (
  <PageSwitch label="Access">
    {["Members", "Groups", "Keys", "Roles", "Grants"].map((part) => (
      <PageSwitchLink
        key={part}
        href={`#${part}`}
        aria-current={part === "Grants" ? "page" : undefined}
      >
        {part}
      </PageSwitchLink>
    ))}
  </PageSwitch>
);

test("parts too many for their room stay on one line, which scrolls to the one open", async () => {
  const screen = await render(
    <div style={{ width: 240 }}>
      <Access />
    </div>,
  );
  const links = screen.getByRole("link").elements();
  const boxes = links.map((link) => link.getBoundingClientRect());
  expect(new Set(boxes.map((box) => Math.round(box.top))).size).toBe(1);
  const line = screen.getByRole("navigation").element().firstElementChild as HTMLElement;
  expect(line.scrollWidth).toBeGreaterThan(line.clientWidth);
  const seen = line.getBoundingClientRect();
  expect(boxes.at(-1)?.right).toBeLessThanOrEqual(seen.right);
  expect(boxes[0]?.left).toBeLessThan(seen.left);
});

test("under forced colours, where fills go, the one open keeps an outline, and its focus ring", async () => {
  onTestFinished(() => commands.forcedColors(false));
  const screen = await render(<Access />);
  await commands.forcedColors(true);
  await expect.poll(() => matchMedia("(forced-colors: active)").matches).toBe(true);
  const look = (name: string) => getComputedStyle(screen.getByRole("link", { name }).element());
  expect(look("Grants").outlineStyle).toBe("solid");
  expect(Number.parseFloat(look("Grants").outlineOffset)).toBeLessThan(0);
  expect(look("Members").outlineStyle).toBe("none");
  screen.getByRole("link", { name: "Roles" }).element().focus();
  await userEvent.keyboard("{Tab}");
  expect(document.activeElement?.textContent).toBe("Grants");
  expect(Number.parseFloat(look("Grants").outlineOffset)).toBeGreaterThan(0);
});
