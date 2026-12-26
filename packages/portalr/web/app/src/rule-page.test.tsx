/**
 * A rule's page reads as a person reads a rule, the pipeline it runs, stage by stage, with its JSON
 * folded beneath, or, for a stored rule one may change, in the field that edits it, folded too; and
 * how many events it couldn't handle (portalr ADR-0017, ADR-0085, ADR-0113).
 */

import { afterEach, expect, test, vi } from "vitest";
import { open } from "./test/app";

afterEach(() => {
  vi.unstubAllGlobals();
});

/** grantr allowing nothing to change, and the rules each test names. */
const serving = (rules: Record<string, string>) => async (request: Request, path: string) => {
  if (path === "/grantr/v1/checks") {
    const asked: unknown[] = await request.json();
    return Response.json(asked.map(() => false));
  }
  const name = Object.keys(rules).find((rule) => path.endsWith(`/rules/${rule}`));
  if (name !== undefined) {
    // As text: a rule's `then` is its action, which an object literal can't name safely.
    return new Response(`{"origin":"code","version":null,"rule":${rules[name]}}`, {
      headers: { "content-type": "application/json" },
    });
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};

const TRIAGE =
  '{"name":"triage","description":"Sort a ticket.","when":{"filter":{"kind":"on","types":["portal:ticket.opened"]},"pattern":{"kind":"each"}},"scope":{"fields":["ticket"]},"then":{"action":"triage","params":{"to":"oncall"}},"retry":{"max_attempts":3},"start":"beginning","enabled":false}';

/** What a stage of the rule's pipeline says. */
const stage = (screen: Awaited<ReturnType<typeof open>>["screen"], name: string) =>
  screen
    .getByRole("list", { name: "The automation, stage by stage" })
    .getByText(name, { exact: true })
    .element().nextElementSibling?.textContent;

test("a code rule is shown as its pipeline, its JSON folded under it", async () => {
  const { screen } = await open("/t/acme/w/notes/rules/triage", serving({ triage: TRIAGE }));
  await expect.element(screen.getByText("portal:ticket.opened", { exact: true })).toBeVisible();
  expect(stage(screen, "event types")).toBe("portal:ticket.opened");
  expect(stage(screen, "pattern")).toBe("each event");
  expect(stage(screen, "scope")).toBe("per ticket");
  expect(stage(screen, "action")).toBe('triageto: "oncall"');
  expect(stage(screen, "retries")).toMatch(/^up to 3 attempts/);
  expect(stage(screen, "more")).toBe('start: "beginning"');
  await expect.element(screen.getByText("Disabled", { exact: true })).toBeVisible();
  const json = screen.getByRole("button", { name: "The automation, as JSON" });
  await expect.element(json).toHaveAttribute("aria-expanded", "false");
  await json.click();
  const folded = screen.getByRole("region", { name: "automation's JSON" });
  await expect.element(folded).toBeVisible();
  expect(folded.element().textContent).toContain("max_attempts 3");
});

test("a rule of another shape shows that part as JSON, in its place, and the defaults it leaves", async () => {
  const tidy = '{"name":"tidy","when":{"all":[]},"then":{"action":"notify"}}';
  const { screen } = await open("/t/acme/w/notes/rules/tidy", serving({ tidy }));
  await expect.element(screen.getByText("when.all: []")).toBeVisible();
  expect(stage(screen, "action")).toBe("notify");
  expect(stage(screen, "scope")).toBe("one scope");
  expect(stage(screen, "retries")).toMatch(/^up to 5 attempts/);
  expect(stage(screen, "more")).toBe("when.all: []");
  await expect.element(screen.getByText("Enabled", { exact: true })).toBeVisible();
});

test("a stored rule shows its pipeline above the field that edits its JSON, folded", async () => {
  const stored = async (request: Request, path: string) => {
    if (path === "/grantr/v1/checks") {
      const asked: unknown[] = await request.json();
      return Response.json(asked.map(() => true));
    }
    if (path.endsWith("/rules/triage")) {
      return new Response(`{"origin":"stored","version":2,"rule":${TRIAGE}}`, {
        headers: { "content-type": "application/json" },
      });
    }
    return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
  };
  const { screen } = await open("/t/acme/w/notes/rules/triage", stored);
  await expect.element(screen.getByText("per ticket")).toBeVisible();
  const field = screen.getByRole("textbox", { name: "Automation, as reflexr's JSON" });
  // Folded until asked, under what it does.
  await expect.element(screen.getByRole("button", { name: "Archive" })).toBeVisible();
  expect(field.elements()).toHaveLength(0);
  await screen.getByRole("button", { name: "Edit its JSON…" }).click();
  await expect.element(field).toBeVisible();
  const pipeline = screen.getByRole("list", { name: "The automation, stage by stage" }).element();
  expect(
    pipeline.compareDocumentPosition(field.element()) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

test("how many events it couldn't handle is said, and never why, which may hold what someone wrote", async () => {
  const serve = serving({ triage: TRIAGE });
  const asked: string[] = [];
  let unread = 2;
  const { screen, queryClient } = await open(
    "/t/acme/w/notes/rules/triage",
    async (request, path) => {
      asked.push(path);
      return path === "/reflexr/v1/workspaces/notes/rules"
        ? Response.json([
            { rule: "other", dead_letters: 9 },
            { rule: "triage", dead_letters: unread },
          ])
        : serve(request, path);
    },
  );
  await expect
    .element(screen.getByText("It couldn't handle 2 events, so it did nothing about them."))
    .toBeVisible();
  unread = 1;
  await queryClient.invalidateQueries();
  await expect
    .element(screen.getByText("It couldn't handle 1 event, so it did nothing about it."))
    .toBeVisible();
  unread = 0;
  await queryClient.invalidateQueries();
  await expect.poll(() => screen.getByText(/couldn't handle/).elements().length).toBe(0);
  expect(asked.filter((path) => path.includes("dead-letters"))).toEqual([]);
});
