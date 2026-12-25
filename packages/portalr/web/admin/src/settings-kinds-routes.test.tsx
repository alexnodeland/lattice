/**
 * Settings of the kinds a chat's limits need (lattice ADR-0051), as a route over a stubbed grantr:
 * a switch, told by its words and never by a colour, and a number for each model. Each is set at
 * the version read, narrowed by a layer above, refused in the page's words, and unset.
 */

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { open as opened } from "./test/admin";

const at = "2026-12-24T09:00:00Z";
const by = { kind: "user", id: "alice" } as const;
const FAST = "anthropic/fast";
const STANDARD = "openai/gpt-5.2";

type Layer = { value: boolean | Record<string, number> | null; version: number };

/** The rows grantr keeps, by setting and level: the tenant's under "", a workspace's by name. */
const rows = new Map<string, Layer>();
/** Each change sent: its setting, level, If-Match and body. */
const sent: string[] = [];
/** The status grantr answers the next change with, where it isn't carried out. */
let refusing: number | null = null;

const at_ = (key: string, level: string | null) => rows.get(`${key} ${level ?? ""}`) ?? null;

const layer = (row: Layer | null, clamped = false) =>
  row === null || row.value === null
    ? null
    : { value: row.value, version: row.version, by, at, clamped };

/** compact:auto at a level, as grantr decides it: a layer below only turns it off. */
function switchOf(workspace: string | null) {
  const tenant = at_("compact:auto", null);
  const here = workspace === null ? null : at_("compact:auto", workspace);
  const onTenant = tenant?.value !== false;
  const effective = workspace === null ? onTenant : onTenant && here?.value !== false;
  const mine = workspace === null ? tenant : here;
  return {
    key: "compact:auto",
    description: "Whether a long chat is compacted by itself.",
    kind: { type: "switch", low: null, high: null, universe: null },
    default: true,
    lowest: "person",
    operator: null,
    tenant: layer(tenant),
    workspace: workspace === null ? null : layer(here, here?.value === true && !onTenant),
    version: mine?.version ?? 0,
    ceiling: workspace === null ? true : onTenant,
    ceiling_set_by: workspace !== null && !onTenant ? "tenant" : "default",
    effective,
  };
}

const CEILING: Record<string, number> = { [FAST]: 100_000 };

/** context-max at a level: each name's lower of the layers that have it. */
function amountsOf(workspace: string | null) {
  const tenant = at_("context-max", null);
  const here = workspace === null ? null : at_("context-max", workspace);
  const numbers = (row: Layer | null) =>
    row !== null && typeof row.value === "object" && row.value !== null ? row.value : {};
  const onTenant = { ...numbers(tenant) };
  const effective: Record<string, number> = { ...onTenant };
  for (const [name, amount] of Object.entries(numbers(here))) {
    effective[name] = Math.min(amount, effective[name] ?? amount);
  }
  const mine = workspace === null ? tenant : here;
  return {
    key: "context-max",
    description: "The most tokens a chat may use, for each model.",
    kind: {
      type: "amounts",
      low: 1,
      high: 200_000,
      universe: [FAST, STANDARD],
      labels: { [FAST]: "Fast", [STANDARD]: "Standard" },
    },
    default: {},
    lowest: "person",
    operator: null,
    tenant: layer(tenant),
    workspace: workspace === null ? null : layer(here),
    version: mine?.version ?? 0,
    ceiling: workspace === null ? {} : onTenant,
    ceiling_set_by: workspace === null ? "default" : "tenant",
    effective: workspace === null ? onTenant : effective,
  };
}

async function grantr(request: Request, path: string): Promise<Response | undefined> {
  if (path === "/artifactr/v1/workspaces") {
    return Response.json(["notes"]);
  }
  if (path === "/portalr/v1/people") {
    return Response.json({ people: { alice: "alice@acme.test" } });
  }
  const match = /^\/grantr\/v1\/tenants\/acme(?:\/workspaces\/([^/]+))?\/settings(?:\/(.+))?$/.exec(
    decodeURIComponent(path),
  );
  if (!match) {
    return undefined;
  }
  const [, workspace = null, key] = match;
  if (request.method === "PUT" && key) {
    const body = await request.text();
    const tag = request.headers.get("If-Match");
    sent.push(`${key} ${workspace ?? "tenant"} ${tag} ${body}`);
    if (refusing !== null) {
      const status = refusing;
      refusing = null;
      return Response.json(
        { detail: { type: "invalid", message: "grantr's own words" } },
        { status },
      );
    }
    const { value } = JSON.parse(body) as { value: Layer["value"] };
    const stored = at_(key, workspace);
    rows.set(`${key} ${workspace ?? ""}`, { value, version: (stored?.version ?? 0) + 1 });
    return Response.json(key === "compact:auto" ? switchOf(workspace) : amountsOf(workspace));
  }
  return Response.json({ settings: [switchOf(workspace), amountsOf(workspace)], unknown: [] });
}

const open = (path: string) => opened(path, ["grantr:manage_settings"], grantr);

beforeEach(async () => {
  await page.viewport(1280, 1400);
  CEILING[FAST] = 100_000;
});

afterEach(() => {
  rows.clear();
  sent.length = 0;
  refusing = null;
  vi.unstubAllGlobals();
});

test("a switch is on or off in words, with what applies and who may turn it on", async () => {
  const { screen } = await open("/t/acme/settings");
  const group = screen.getByRole("radiogroup", { name: "Compact a long chat by itself" });
  await expect.element(group).toBeVisible();
  await expect.element(group.getByRole("radio", { name: "On" })).toBeChecked();
  await expect.element(group.getByRole("radio", { name: "Off" })).not.toBeChecked();
  await expect
    .element(screen.getByText("Applies: on. On or off: the default leaves it on."))
    .toBeVisible();
  expect(screen.getByText("compact:auto").elements()).toHaveLength(0);
});

test("a switch is turned off at the version read, said, and put back to what it inherits", async () => {
  const { screen } = await open("/t/acme/settings");
  const group = screen.getByRole("radiogroup", { name: "Compact a long chat by itself" });
  await group.getByRole("radio", { name: "Off" }).click();
  await screen.getByRole("button", { name: "Save Compact a long chat by itself" }).click();
  await expect
    .element(screen.getByText("Compact a long chat by itself: off applies."))
    .toBeVisible();
  await expect.element(screen.getByText(/^Set here to off by alice@acme\.test/)).toBeVisible();
  await expect.element(group.getByRole("radio", { name: "Off" })).toBeChecked();
  await screen
    .getByRole("button", { name: "Use the default for Compact a long chat by itself" })
    .click();
  await expect
    .element(screen.getByText("Applies: on. On or off: the default leaves it on."))
    .toBeVisible();
  expect(sent).toEqual([
    'compact:auto tenant "0" {"value":false}',
    'compact:auto tenant "1" {"value":null}',
  ]);
});

test("a workspace can't turn on what its tenant turned off, and says so in words", async () => {
  rows.set("compact:auto ", { value: false, version: 1 });
  const { screen } = await open("/t/acme/settings?workspace=notes");
  const group = screen.getByRole("radiogroup", { name: "Compact a long chat by itself" });
  await expect.element(group.getByRole("radio", { name: "Off" })).toBeChecked();
  await expect
    .element(screen.getByText("Applies: off. Off only: the tenant's value turned it off."))
    .toBeVisible();
  await expect.element(screen.getByText("Not allowed: the tenant turned it off.")).toBeVisible();
  await expect
    .element(screen.getByRole("button", { name: "Save Compact a long chat by itself" }))
    .toBeDisabled();
  expect(sent).toEqual([]);
});

test("a switch grantr refuses is said in the page's words", async () => {
  const { screen } = await open("/t/acme/settings");
  refusing = 422;
  await screen.getByRole("button", { name: "Save Compact a long chat by itself" }).click();
  await expect
    .element(
      screen.getByText(
        "Compact a long chat by itself wasn't changed: that value isn't allowed here.",
      ),
    )
    .toBeVisible();
  expect(screen.getByText(/grantr's own words/).elements()).toHaveLength(0);
});

test("a number for each model is set for some, and the blank ones say nothing", async () => {
  const { screen } = await open("/t/acme/settings");
  const fast = screen.getByRole("textbox", { name: `Fast (${FAST})` });
  const standard = screen.getByRole("textbox", { name: `Standard (${STANDARD})` });
  await expect.element(fast).toHaveValue("");
  await expect.element(standard).toHaveValue("");
  await expect
    .element(
      screen.getByText(
        "Applies: none. No maximum is set above, so any amount in range: the default.",
      ),
    )
    .toBeVisible();
  await fast.fill("64000");
  await screen
    .getByRole("button", { name: "Save Most tokens a chat may use, for each model" })
    .click();
  await expect
    .element(
      screen.getByText(`Most tokens a chat may use, for each model: ${FAST}: 64000 applies.`),
    )
    .toBeVisible();
  await expect.element(fast).toHaveValue("64000");
  await expect.element(standard).toHaveValue("");
  expect(sent).toEqual([`context-max tenant "0" {"value":{"${FAST}":64000}}`]);
  await screen
    .getByRole("button", { name: "Use the default for Most tokens a chat may use, for each model" })
    .click();
  expect(sent.at(-1)).toBe('context-max tenant "1" {"value":null}');
  await expect.element(fast).toHaveValue("");
});

test("a workspace is held to the tenant's number for the names it has, and to none for the rest", async () => {
  rows.set("context-max ", { value: { [FAST]: 100_000 }, version: 1 });
  const { screen } = await open("/t/acme/settings?workspace=notes");
  await expect
    .element(
      screen.getByText(`Applies: ${FAST}: 100000. At most ${FAST}: 100000: the tenant's value.`),
    )
    .toBeVisible();
  await expect.element(screen.getByText(/At most 100000 here\./)).toBeVisible();
  await screen.getByRole("textbox", { name: `Fast (${FAST})` }).fill("40000");
  await screen.getByRole("textbox", { name: `Standard (${STANDARD})` }).fill("9000");
  await screen
    .getByRole("button", { name: "Save Most tokens a chat may use, for each model" })
    .click();
  await expect
    .element(
      screen.getByText(
        `Most tokens a chat may use, for each model: ${FAST}: 40000, ${STANDARD}: 9000 applies.`,
      ),
    )
    .toBeVisible();
  expect(sent).toEqual([`context-max notes "0" {"value":{"${FAST}":40000,"${STANDARD}":9000}}`]);
});

test("a number that isn't a whole one in range is refused at its model's box, before grantr is asked", async () => {
  const { screen } = await open("/t/acme/settings");
  const standard = screen.getByRole("textbox", { name: `Standard (${STANDARD})` });
  await standard.fill("lots");
  await screen
    .getByRole("button", { name: "Save Most tokens a chat may use, for each model" })
    .click();
  await expect
    .element(standard)
    .toHaveAccessibleDescription(
      /Standard \(openai\/gpt-5\.2\): Enter a whole number from 1 to 200000\./,
    );
  await expect.element(standard).toHaveFocus();
  expect(sent).toEqual([]);
});

test("a number grantr refuses is said in the page's words on the first box", async () => {
  rows.set("context-max ", { value: { [FAST]: 100_000 }, version: 1 });
  const { screen } = await open("/t/acme/settings?workspace=notes");
  refusing = 422;
  await screen.getByRole("textbox", { name: `Fast (${FAST})` }).fill("150000");
  await screen
    .getByRole("button", { name: "Save Most tokens a chat may use, for each model" })
    .click();
  await expect
    .element(screen.getByRole("textbox", { name: `Fast (${FAST})` }))
    .toHaveAccessibleDescription(
      new RegExp(
        `wasn't changed: an amount may be at most what the tenant set for its model: ${FAST}: 100000\\.`,
      ),
    );
  expect(screen.getByText(/grantr's own words/).elements()).toHaveLength(0);
});
