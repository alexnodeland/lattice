/**
 * What app shows where there is nothing at an address, or a read failed: the kit's states, which
 * take the focus where they stand in for the page, each with one way on (portalr ADR-0065).
 */

import { afterEach, expect, test, vi } from "vitest";
import { open } from "./test/app";

afterEach(() => {
  vi.unstubAllGlobals();
});

/** grantr allowing everything, and `answer` for the rest. */
const serving =
  (answer: (path: string) => Response | undefined) => async (request: Request, path: string) => {
    if (path === "/grantr/v1/checks") {
      const asked: unknown[] = await request.json();
      return Response.json(asked.map(() => true));
    }
    return (
      answer(path) ?? (path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined)
    );
  };

const missing = (part: string) =>
  serving((path) =>
    path.includes(part) ? Response.json({ detail: "not here" }, { status: 404 }) : undefined,
  );

test("an artifact that isn't there: its heading takes the focus, and the way on is all artifacts", async () => {
  const { screen } = await open("/t/acme/w/notes/artifacts/art_missing", missing("art_missing"));
  const heading = screen.getByRole("heading", { name: "File not found" });
  await expect.element(heading).toHaveFocus();
  await expect
    .element(screen.getByRole("link", { name: "All files" }))
    .toHaveAttribute("href", "/t/acme/w/notes/artifacts");
  await expect
    .element(screen.getByRole("link", { name: "All files" }))
    .not.toHaveAttribute("aria-current");
});

test("a rule that isn't there: its heading takes the focus, and the way on is all rules", async () => {
  const { screen } = await open("/t/acme/w/notes/rules/rul_missing", missing("rul_missing"));
  await expect.element(screen.getByRole("heading", { name: "Automation not found" })).toHaveFocus();
  await expect.poll(() => document.title).toMatch(/^Automation not found · notes/);
  await expect
    .element(screen.getByRole("link", { name: "All automations" }))
    .toHaveAttribute("href", "/t/acme/w/notes/rules");
  await expect
    .element(screen.getByRole("link", { name: "All automations" }))
    .not.toHaveAttribute("aria-current");
});

test("a read that fails outside the frame says what went wrong, and offers to start again", async () => {
  const { screen } = await open(
    "/t/acme/approvals/apr_broken",
    serving((path) =>
      path.includes("apr_broken") ? new Response("down", { status: 500 }) : undefined,
    ),
  );
  await expect.element(screen.getByRole("heading", { name: "Something went wrong" })).toBeVisible();
  await expect
    .element(screen.getByRole("link", { name: "Start again" }))
    .toHaveAttribute("href", "/");
});

test("a tenant the reader isn't a member of is not found, named so, with a way to choose another", async () => {
  const { screen } = await open(
    "/t/nosuch",
    serving(() => undefined),
  );
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "Tenant not found" }))
    .toBeVisible();
  expect(screen.getByRole("alert").elements()).toHaveLength(0);
  await expect.element(screen.getByRole("link", { name: "Choose a tenant" })).toBeVisible();
  await expect.poll(() => document.title).toMatch(/^Tenant not found · /);
  // A first load starts at the document, as a browser's does: the heading isn't focused.
  expect(document.activeElement).toBe(document.body);
});

test("an artifact that isn't there is the page's heading, in the window's title too", async () => {
  const { screen } = await open("/t/acme/w/notes/artifacts/art_missing", missing("art_missing"));
  const heading = screen.getByRole("heading", { level: 1, name: "File not found" });
  await expect.element(heading).toHaveFocus();
  await expect.poll(() => document.title).toMatch(/^File not found · notes/);
});

test("a page that isn't there in a workspace is not found inside its frame", async () => {
  const { screen } = await open(
    "/t/acme/w/notes/zzz",
    serving(() => undefined),
  );
  const heading = screen.getByRole("heading", { level: 1, name: "Page not found" });
  await expect.element(heading).toBeVisible();
  expect(document.querySelector("[data-frame-header]")).not.toBeNull();
  expect(document.querySelectorAll("main")).toHaveLength(1);
  await expect.poll(() => document.title).toMatch(/^Page not found · notes/);
  await expect
    .element(screen.getByRole("link", { name: "The workspace's Home" }))
    .toHaveAttribute("href", "/t/acme/w/notes");
  await expect
    .element(screen.getByRole("link", { name: "The workspace's Home" }))
    .not.toHaveAttribute("aria-current");
});

test("an address under a tenant with no page is not found on a plain page", async () => {
  const { screen } = await open(
    "/t/acme/w",
    serving(() => undefined),
  );
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "Page not found" }))
    .toBeVisible();
  await expect.poll(() => document.title).toMatch(/^Page not found · /);
});
