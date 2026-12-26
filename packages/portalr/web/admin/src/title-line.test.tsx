/**
 * What acts on a page or a section is at the end of its title's line, wherever in the tree it is
 * written, on a wide window and on the narrowest phone.
 */

import { expect, onTestFinished, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { Folded, Toolbar } from "./folded";
import { Period } from "./period";
import { OnTitle, SectionTop, TitleLine, Top } from "./title-line";

type Shown = { element: () => Element };

const box = (one: Shown) => one.element().getBoundingClientRect();

/** Whether two things are on one line: neither ends above where the other begins. */
const together = (one: Shown, other: Shown) => {
  const [a, b] = [box(one), box(other)];
  return a.top < b.bottom && b.top < a.bottom;
};

/** The window's width for this test alone. */
async function width(px: number) {
  await page.viewport(px, 800);
  onTestFinished(() => page.viewport(414, 896));
}

test.each([1280, 320])(
  "at %i pixels a toolbar's button is on the page's title's line, and its form is under both",
  async (px) => {
    await width(px);
    const screen = await render(
      <TitleLine>
        <Top title="Feedback" meta="What people said" />
        <div>
          <Toolbar>
            <Folded
              title="Find"
              action="Find…"
              kind="filter"
              said="24 hours, chat thr_01hzxw4m2k9q8v7n6b5c4d3f2g"
            >
              <input aria-label="Chat" />
            </Folded>
          </Toolbar>
          <p>The table</p>
        </div>
      </TitleLine>,
    );
    const title = screen.getByRole("heading", { name: "Feedback" });
    const button = screen.getByRole("button", { name: "Find…" });
    expect(together(title, button)).toBe(true);
    // The title keeps to one line, and what is in effect is cut short before it is.
    expect(box(title).height).toBeLessThan(45);
    const said = screen.getByTitle(/^24 hours, chat/);
    expect(together(said, button)).toBe(true);
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(px);
    // With no form open, the toolbar takes no room where it is written.
    const table = screen.getByText("The table");
    const closed = box(table).top;
    await button.click();
    const form = screen.getByRole("region", { name: "Find" });
    await expect.element(form).toBeVisible();
    expect(box(form).top).toBeGreaterThanOrEqual(box(button).bottom);
    expect(box(table).top).toBeGreaterThan(closed);
  },
);

test("a section with a title of its own keeps what acts on it, and the page's stays the page's", async () => {
  await width(1280);
  const screen = await render(
    <TitleLine>
      <Top title="Logs" meta="What was written" />
      <OnTitle>
        <button type="button">Of the page</button>
      </OnTitle>
      <section aria-labelledby="records">
        <TitleLine>
          <SectionTop id="records">Records</SectionTop>
          <OnTitle>
            <button type="button">Of the section</button>
          </OnTitle>
        </TitleLine>
      </section>
    </TitleLine>,
  );
  const ofPage = screen.getByRole("button", { name: "Of the page" });
  const ofSection = screen.getByRole("button", { name: "Of the section" });
  expect(together(screen.getByRole("heading", { name: "Logs" }), ofPage)).toBe(true);
  expect(together(screen.getByRole("heading", { name: "Records" }), ofSection)).toBe(true);
  expect(
    screen.getByRole("region", { name: "Records" }).element().contains(ofSection.element()),
  ).toBe(true);
  expect(together(ofPage, ofSection)).toBe(false);
});

test("a title that comes after another holds what is on the line then", async () => {
  await width(1280);
  const at = (title: string) => (
    <TitleLine>
      <Top key={title} title={title} meta="A page" />
      <OnTitle key={`${title} actions`}>
        <button type="button">Act on {title}</button>
      </OnTitle>
    </TitleLine>
  );
  const screen = await render(at("Usage"));
  await expect.element(screen.getByRole("button", { name: "Act on Usage" })).toBeVisible();
  await screen.rerender(at("Audit"));
  const button = screen.getByRole("button", { name: "Act on Audit" });
  await expect.element(button).toBeVisible();
  expect(together(screen.getByRole("heading", { name: "Audit" }), button)).toBe(true);
  expect(screen.getByRole("button").elements()).toHaveLength(1);
});

test.each([
  [1280, true],
  [320, false],
])("at %i pixels a page's window of days is on its title's line: %s", async (px, beside) => {
  await width(px);
  const chosen = vi.fn();
  const screen = await render(
    <TitleLine>
      <Top title="Feedback" meta="What people said" />
      <Period days={7} onDays={chosen} />
    </TitleLine>,
  );
  const group = screen.getByRole("radiogroup", { name: "Window" });
  const title = screen.getByRole("heading", { name: "Feedback" });
  expect(together(title, group)).toBe(beside);
  expect(box(title).height).toBeLessThan(45);
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(px);
  await group.getByRole("radio", { name: "30 days" }).click();
  expect(chosen).toHaveBeenCalledWith("30");
});
