/**
 * A file's card (portalr ADR-0110): its link is its whole target, and its picture, whatever it is
 * drawn from, is for the eye alone.
 */

import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import type { Glance } from "./artifacts";
import { FileCard, FileCards } from "./file-card";
import { glyphs } from "./icons";
import { RowLink } from "./rows";
import { axeViolations } from "./test/axe";

const card = (glance: Glance | null, page?: string | null) => (
  <FileCards label="Files">
    <FileCard
      name={<RowLink href="#plan">Moving day</RowLink>}
      meta="Note"
      icon={glyphs.fileText}
      glance={glance}
      page={page}
    />
  </FileCards>
);

/** The card's picture. */
const picture = (root: Element) => root.querySelector("li > [inert]") as HTMLElement;

const PIXEL = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";

test("the card is its link's target, over its picture too", async () => {
  const screen = await render(card({ lines: ["Start at nine", "• Pause the backup"] }));
  const link = screen.getByRole("link", { name: "Moving day", exact: true });
  await expect.element(link).toBeVisible();
  const { left, top, width } = picture(screen.container).getBoundingClientRect();
  expect(document.elementFromPoint(left + width / 2, top + 20)).toBe(link.element());
  // What is drawn is there for the eye, and not said twice.
  await expect.element(screen.getByText(/^Start at nine/)).toBeVisible();
  expect(screen.getByRole("listitem").elements()).toHaveLength(1);
  expect(await axeViolations(screen.container)).toEqual([]);
});

test("one line is read larger than several", async () => {
  const size = async (lines: string[]) => {
    const screen = await render(card({ lines }));
    const drawn = getComputedStyle(
      picture(screen.container).querySelector("p") as Element,
    ).fontSize;
    await screen.unmount();
    return Number.parseFloat(drawn);
  };
  expect(await size(["Splits a bill."])).toBeGreaterThan(await size(["One", "Two"]));
});

test("a form's questions, a dashboard's figures and a drawing are each drawn as what they are", async () => {
  const screen = await render(card({ asks: ["Weekend", "Anything else?"] }));
  await expect.element(screen.getByText("Anything else?")).toBeVisible();
  await screen.rerender(card({ figures: [{ label: "Gas, kWh", value: "980" }] }));
  await expect.element(screen.getByText("980")).toBeVisible();
  await expect.element(screen.getByText("Gas, kWh")).toBeVisible();
  await screen.rerender(card({ path: "M0 0h10v10z", box: "0 0 10 10" }));
  const drawing = picture(screen.container).querySelector("svg");
  expect(drawing?.getAttribute("viewBox")).toBe("0 0 10 10");
  expect(drawing?.querySelector("path")?.getAttribute("d")).toBe("M0 0h10v10z");
});

test("a first page takes the glance's place, an empty sheet until it comes", async () => {
  const outline = { lines: ["Kitchen quote", "Prices"] };
  const screen = await render(card(outline, null));
  await expect.element(screen.getByRole("link")).toBeVisible();
  expect(picture(screen.container).textContent).toBe("");
  expect(picture(screen.container).querySelector("[data-glyph]")).toBeNull();
  await screen.rerender(card(outline, PIXEL));
  expect(picture(screen.container).querySelector("img")?.getAttribute("src")).toBe(PIXEL);
  expect(picture(screen.container).textContent).toBe("");
  // One that won't come leaves what is known without it.
  await screen.rerender(card(outline));
  await expect.element(screen.getByText(/Prices$/)).toBeVisible();
});

test("with nothing to see of it, a file's picture is its kind's icon", async () => {
  const screen = await render(card(null));
  const drawn = picture(screen.container);
  expect(drawn.textContent).toBe("");
  expect(drawn.querySelector("[data-glyph] path")?.getAttribute("d")).toBe(glyphs.fileText);
});
