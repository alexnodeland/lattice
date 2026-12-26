/**
 * Home as a route, over a stubbed server: each card opens the page that says more, where the
 * reader has it on their rail, and a card whose read failed is read again when asked.
 */

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { open as opened } from "./test/admin";

/** Whether the read of the tenant's members fails. */
let down = false;

async function server(_request: Request, path: string): Promise<Response | undefined> {
  const ok = (data: unknown) => Response.json({ status: "ok", data });
  switch (path) {
    case "/grantr/v1/tenants/acme/members":
      return down
        ? Response.json({ detail: "grantr can't say" }, { status: 400 })
        : Response.json([{ kind: "user", id: "alice" }]);
    case "/artifactr/v1/workspaces":
      return Response.json(["notes"]);
    case "/portalr/v1/scores":
      return ok({ scores: [], capped: false, complete: true });
    case "/portalr/v1/metrics":
      return ok([{ time: 1, value: 3 }]);
    case "/portalr/v1/spend":
      return ok({ spend: 5, max_budget: null, budget_duration: null });
    case "/portalr/v1/deployment/tenants":
      return Response.json({ tenants: ["acme"], spend: { status: "ok", data: [] } });
    default:
      return undefined;
  }
}

const EVERY = ["grantr:add_member", "portalr:read_telemetry", "portalr:read_spend"];
const open = (path: string, allowed: readonly string[] = EVERY) => opened(path, allowed, server);

beforeEach(async () => {
  down = false;
  await page.viewport(1280, 900);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("each card opens the page that says more, and Workspaces, which has none, doesn't", async () => {
  const { screen } = await open("/t/acme");
  const card = (name: string) => screen.getByRole("article", { name });
  await expect.element(card("Members")).toHaveAttribute("aria-busy", "false");
  for (const [name, href] of [
    ["Members", "/t/acme/access/members"],
    ["Feedback", "/t/acme/feedback"],
    ["Failed turns", "/t/acme/logs?health=24"],
    ["Spend", "/t/acme/usage"],
  ] as const) {
    await expect
      .element(card(name).getByRole("link", { name, exact: true }))
      .toHaveAttribute("href", href);
  }
  await expect.element(card("Workspaces").getByText("1", { exact: true })).toBeVisible();
  await expect.element(card("Workspaces").getByRole("link")).not.toBeInTheDocument();
});

test("a card opens nothing the reader hasn't on their rail", async () => {
  const { screen } = await open("/t/acme", []);
  const spend = screen.getByRole("article", { name: "Spend" });
  await expect.element(spend.getByText("$5.00")).toBeVisible();
  await expect.element(screen.getByRole("main").getByRole("link")).not.toBeInTheDocument();
});

test("a card whose read failed is read again when asked, and the focus isn't lost", async () => {
  down = true;
  const { screen } = await open("/t/acme");
  const members = screen.getByRole("article", { name: "Members" });
  await expect.element(members.getByText("This couldn't be read.")).toBeVisible();
  down = false;
  await members.getByRole("button", { name: "Try again to read Members" }).click();
  await expect.element(members.getByText("1 person and 0 service principals")).toBeVisible();
  await expect.element(members.getByRole("button")).not.toBeInTheDocument();
  await expect.element(screen.getByRole("heading", { level: 1, name: "acme" })).toHaveFocus();
});

test("an operator's cards open the list of tenants", async () => {
  const { screen } = await open("/deployment");
  for (const name of ["Tenants", "Spend"]) {
    await expect
      .element(screen.getByRole("article", { name }).getByRole("link", { name, exact: true }))
      .toHaveAttribute("href", "/deployment/tenants");
  }
});

test("the rail groups what manages the tenant and what watches it, where the reader has any", async () => {
  const { screen } = await open("/t/acme", ["portalr:read_telemetry", "grantr:read_audit"]);
  const rail = screen.getByRole("navigation", { name: "Tenant" });
  await expect.element(rail.getByRole("link", { name: "Home" })).toBeVisible();
  const watch = rail.getByRole("list", { name: "Watch" });
  expect(
    watch
      .getByRole("link")
      .elements()
      .map((link) => link.textContent),
  ).toEqual(["Feedback", "Adoption", "Traces", "Logs", "Audit"]);
  await expect.element(rail.getByText("Manage")).not.toBeInTheDocument();
});
