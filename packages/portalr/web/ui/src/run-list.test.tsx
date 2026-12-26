import { expect, test } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { Button } from "./button";
import { RowLink } from "./rows";
import { RunList, type RunParts } from "./run-list";

const RUN: RunParts = {
  key: "run_1",
  name: "Turn run_1",
  status: "Done",
  title: "Launch plan",
  started: <time dateTime="2026-10-23T09:00:00Z">Oct 23 09:00</time>,
  feedback: null,
  actions: null,
};

test("a list's runs say when each started, in a column of its own", async () => {
  await page.viewport(1280, 900);
  const screen = await render(
    <RunList caption="Turns" title="Chat" runs={[RUN]} started attempts={false} feedback={false} />,
  );
  const table = screen.getByRole("table", { name: "Turns" });
  await expect.element(table.getByRole("columnheader", { name: "Started" })).toBeVisible();
  await expect
    .element(table.getByRole("row", { name: "Turn run_1" }).getByText("Oct 23 09:00"))
    .toBeVisible();
});

test("a list with no runs says so, rather than draw a table with no rows", async () => {
  await page.viewport(1280, 900);
  const screen = await render(
    <RunList
      caption="Automations' runs"
      title="Automation"
      runs={[]}
      attempts
      feedback={false}
      empty={{
        title: "No automation runs yet",
        body: "An automation's runs are listed here as it fires.",
      }}
    />,
  );
  await expect.element(screen.getByText("No automation runs yet")).toBeVisible();
  expect(screen.getByRole("table").elements()).toHaveLength(0);
});

test("thumbs are quiet: shown in the table as the row is hovered, and in a phone's row's menu", async () => {
  await page.viewport(1280, 900);
  const thumbs = { given: null, onThumbs: async () => ({ outcome: "done" }) as const };
  const runs = [
    { ...RUN, attempts: 1, feedback: thumbs, actions: <Button>Cancel</Button> },
    { ...RUN, key: "run_2", name: "Run run_2", attempts: 3, feedback: thumbs },
  ];
  const list = <RunList caption="Runs" title="Automation" runs={runs} attempts feedback />;
  const screen = await render(list);
  const row = screen.getByRole("row", { name: "Turn run_1" });
  const quiet = row.getByRole("group", { name: "Feedback" }).element().parentElement as Element;
  expect(getComputedStyle(quiet).opacity).toBe("0");
  await row.hover();
  await expect.poll(() => getComputedStyle(quiet).opacity).toBe("1");
  // The first attempt goes without saying; a third is said.
  expect(row.element().querySelector("[data-num]")?.textContent).toBe("");
  await expect.element(screen.getByRole("row", { name: "Run run_2" }).getByText("3")).toBeVisible();
  await page.viewport(390, 900);
  await screen.rerender(
    <RunList
      caption="Runs"
      title="Automation"
      runs={[
        ...runs,
        // One with nothing left to do, whose name is a link.
        {
          ...RUN,
          key: "run_3",
          name: "Turn run_3",
          title: <RowLink href="#done">Done</RowLink>,
          actions: null,
          feedback: thumbs,
        },
      ]}
      attempts
      feedback
    />,
  );
  const phone = screen.getByRole("list", { name: "Runs" });
  await expect.element(phone.getByText("Attempt 3")).toBeVisible();
  expect(phone.getByText("Attempt 1").elements()).toHaveLength(0);
  // The menu is in each run's top corner, in line from run to run, not on a line of its own.
  const corner = (name: string) => {
    const box = phone.getByRole("button", { name: `Feedback on ${name}` }).element();
    const row = box.closest("li")?.getBoundingClientRect() as DOMRect;
    const { top, right } = box.getBoundingClientRect();
    return [top - row.top, row.right - right];
  };
  expect(corner("Turn run_1")[0]).toBeLessThan(16);
  expect(corner("Turn run_3")).toEqual(corner("Turn run_1"));
  await phone.getByRole("button", { name: "Feedback on Turn run_1" }).click();
  await expect.element(page.getByRole("menuitemcheckbox", { name: "Helpful" })).toBeVisible();
});
