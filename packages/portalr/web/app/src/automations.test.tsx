/**
 * The Automations page (portalr ADR-0113): each by what it is for, with only what is out of the
 * ordinary at its row's end; one switch between them and their runs; and a page that can't be
 * read, or isn't the reader's to see, which says so in its frame.
 */

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { open, type Serve } from "./test/app";

const AT = "/reflexr/v1/workspaces/notes";
const AUTOMATIONS = "/t/acme/w/notes/rules";

beforeEach(async () => {
  // Wide, with the panel beside the page.
  await page.viewport(1280, 800);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const status = (rule: string, more: Record<string, unknown> = {}) => ({
  rule,
  origin: "code",
  version: null,
  description: "",
  enabled: true,
  cursor: 12,
  lag: 0,
  generation: 0,
  dead_letters: 0,
  ...more,
});

/** grantr allowing nothing to change, and what reflexr answers for the rules and schedules. */
const serving =
  (rules: () => Response, schedules: readonly unknown[] = []): Serve =>
  async (request, path) => {
    if (path === "/grantr/v1/checks") {
      const asked: unknown[] = await request.json();
      return Response.json(asked.map(() => false));
    }
    if (path === `${AT}/rules`) {
      return rules();
    }
    if (path === `${AT}/schedules`) {
      return Response.json(schedules);
    }
    return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
  };

test("an automation is listed by what it is for, and only what is out of the ordinary is said", async () => {
  const { screen } = await open(
    AUTOMATIONS,
    serving(() =>
      Response.json([
        status("ops:page", { description: "Page on-call when severe tickets pile up." }),
        status("ops:tidy", { origin: "stored", version: 3, enabled: false }),
        status("ops:slow", { description: "  ", lag: 1, dead_letters: 2 }),
      ]),
    ),
  );
  const row = (name: string) => screen.getByRole("listitem", { name: `Automation ${name}` });
  const paged = row("ops:page").getByRole("link", {
    name: "Page on-call when severe tickets pile up.",
  });
  await expect.element(paged).toHaveAttribute("href", `${AUTOMATIONS}/ops%3Apage`);
  // On, and keeping up: nothing more is said of it.
  expect(row("ops:page").element().textContent).toBe(
    "Page on-call when severe tickets pile up.ops:page, in code",
  );
  // Its author gave no words, so its name leads; blank ones are none.
  await expect.element(row("ops:tidy").getByRole("link", { name: "ops:tidy" })).toBeVisible();
  expect(row("ops:tidy").element().textContent).toBe("ops:tidystored, version 3Disabled");
  expect(row("ops:slow").element().textContent).toBe(
    "ops:slowin code1 event behind, couldn't handle 2 events",
  );
  // With no schedule there is nothing to say of them.
  expect(screen.getByRole("heading", { name: "Schedules" }).elements()).toHaveLength(0);
});

test("a schedule says when it ticks next and last did; with no automation, the page says what one is", async () => {
  const next = "2026-12-27T02:00:00Z";
  const { screen } = await open(
    AUTOMATIONS,
    serving(
      () => Response.json([]),
      [
        { schedule: "ops:nightly", next_tick: next, last_tick: null },
        { schedule: "ops:hourly", next_tick: next, last_tick: "2026-12-27T01:00:00Z" },
        { schedule: "ops:new", next_tick: null, last_tick: null },
      ],
    ),
  );
  await expect.element(screen.getByText("No automations yet")).toBeVisible();
  const row = (name: string) =>
    screen.getByRole("listitem", { name: `Schedule ${name}` }).element().textContent;
  expect(row("ops:nightly")).toMatch(/^ops:nightlyNext (?!.*last)/);
  expect(row("ops:hourly")).toMatch(/^ops:hourlyNext .*, last /);
  expect(row("ops:new")).toBe("ops:newNot started yet");
});

test("one switch goes between the automations and their runs, and says which is open", async () => {
  const { screen, router } = await open(
    AUTOMATIONS,
    serving(() => Response.json([])),
  );
  const pages = screen.getByRole("navigation", { name: "Automations and their runs" });
  const current = () =>
    pages
      .getByRole("link")
      .elements()
      .filter((link) => link.getAttribute("aria-current") === "page")
      .map((link) => link.textContent);
  await expect.poll(current).toEqual(["Automations"]);
  await pages.getByRole("link", { name: "Runs" }).click();
  await expect.element(screen.getByRole("heading", { level: 1, name: "Runs" })).toBeVisible();
  expect(router.state.location.pathname).toBe("/t/acme/w/notes/runs");
  await expect.poll(current).toEqual(["Runs"]);
  // The automations' own runs are first.
  const ours = screen.getByRole("heading", { name: "Automations' runs" }).element();
  const turns = screen.getByRole("heading", { name: "The agent's turns" }).element();
  expect(ours.compareDocumentPosition(turns) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("a page the reader may not see says so in its frame, with a way on, and the places are still there", async () => {
  const { screen, router } = await open(
    AUTOMATIONS,
    serving(() => Response.json({ detail: { type: "forbidden" } }, { status: 403 })),
  );
  const heading = screen.getByRole("heading", { level: 1, name: "You can't see this page" });
  await expect.element(heading).toHaveFocus();
  await expect
    .element(screen.getByText("Someone who manages notes can give you access."))
    .toBeVisible();
  // Reading it again would be refused again.
  expect(screen.getByRole("button", { name: "Try again" }).elements()).toHaveLength(0);
  const places = screen.getByRole("navigation", { name: "Places" });
  await places.getByRole("link", { name: "Files" }).click();
  await expect.element(screen.getByRole("heading", { level: 1, name: "Files" })).toBeVisible();
  expect(router.state.location.pathname).toBe("/t/acme/w/notes/artifacts");
  await places.getByRole("link", { name: "Automations" }).click();
  await expect.element(heading).toBeVisible();
  const home = screen.getByRole("link", { name: "The workspace's Home" });
  await expect.element(home).not.toHaveAttribute("aria-current");
  await home.click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes");
});

test("a page that couldn't be read is read again when asked, and the focus is on its heading each time", async () => {
  let answer: () => Response = () => Response.json({ detail: "down" }, { status: 400 });
  let reads = 0;
  const { screen } = await open(
    AUTOMATIONS,
    serving(() => {
      reads += 1;
      return answer();
    }),
  );
  const failed = screen.getByRole("heading", { level: 1, name: "This page couldn't be read" });
  await expect.element(failed).toHaveFocus();
  const before = reads;
  await screen.getByRole("button", { name: "Try again" }).click();
  await expect.poll(() => reads).toBeGreaterThan(before);
  await expect.element(failed).toHaveFocus();
  answer = () => Response.json([status("ops:page")]);
  await screen.getByRole("button", { name: "Try again" }).click();
  await expect.element(screen.getByRole("link", { name: "ops:page" })).toBeVisible();
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "Automations" }))
    .toHaveFocus();
});
