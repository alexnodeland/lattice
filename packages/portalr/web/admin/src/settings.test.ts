import { expect, test } from "vitest";
import {
  amountsOf,
  brieflyIn,
  labelOf,
  nameOf,
  numberOf,
  refusedWhy,
  said,
  sayIn,
  sectionsOf,
  settersOf,
  settingRowsOf,
} from "./settings";

const RANGE = {
  type: "int_range",
  low: 0,
  high: 1000,
  universe: null,
  rule: "narrows",
} as const;

const state = (over: Partial<Parameters<typeof nameOf>[0]> = {}) => ({
  key: "connect-per-hour:freecad",
  description:
    "How many tries at code and network calls to a connected FreeCAD a workspace may make an hour.",
  kind: RANGE,
  default: 30,
  lowest: "workspace" as const,
  operator: 60,
  tenant: {
    value: 90,
    version: 3,
    by: { kind: "user" as const, id: "alice" },
    at: "2026-10-22T09:00:00Z",
    clamped: true,
  },
  workspace: null,
  version: 3,
  ceiling: 60,
  ceiling_set_by: "operator" as const,
  effective: 60,
  ...over,
});

test("a setting is named by what it limits, by its key, never the key itself", () => {
  expect(nameOf(state())).toBe("FreeCAD's tries an hour");
  expect(nameOf(state({ key: "connect-per-hour:blender" }))).toBe("Blender's tries an hour");
  expect(nameOf(state({ key: "agent-writes:direct" }))).toBe(
    "Kinds the agent edits directly in Auto",
  );
  expect(nameOf(state({ key: "new:one", description: "Days logs are kept." }))).toBe(
    "Days logs are kept",
  );
});

test("a line has a value in few words: as it is, one or two names, or how many of how many", () => {
  const of = (universe: string[] | null, type = "amounts", labels = {}) =>
    ({ ...RANGE, type, universe, labels }) as Parameters<typeof brieflyIn>[0];
  const some = of(["read", "write", "run_code", "outbound"], "superset", { run_code: "runs code" });
  expect(brieflyIn(RANGE, 64_000)).toBe("64,000");
  expect([brieflyIn(RANGE, true), brieflyIn(RANGE, false)]).toEqual(["On", "Off"]);
  expect(brieflyIn(some, [])).toBe("None");
  expect(brieflyIn(some, ["run_code", "write"])).toBe("runs code, write");
  expect(brieflyIn(some, ["read", "run_code", "write"])).toBe("3 of 4");
  // A tool's label is its risk, which doesn't say which tool it is.
  expect(brieflyIn(of(["get_view"], "subset", { get_view: "reads" }), ["get_view"])).toBe(
    "get_view",
  );
  expect(brieflyIn(of(["fast", "standard"]), {})).toBe("None");
  expect(brieflyIn(of(["fast", "standard"]), { fast: 64_000 })).toBe("1 of 2");
  // What no kind lists any more still counts, and never as more than there are.
  expect(brieflyIn(of(null), { gone: 1 })).toBe("1 of 1");
});

test("a choice is called the same on its line, in its list and in every sentence, its own words beneath", () => {
  const kind: Parameters<typeof brieflyIn>[0] = {
    ...RANGE,
    type: "choice",
    universe: ["newest", "words"],
    labels: { newest: "The newest part stays whole", words: "Nothing is ever summarized" },
    rule: "nearest",
  };
  const [row] = settingRowsOf(
    [state({ key: "compact:how", kind, tenant: null, ceiling: "newest", effective: "words" })],
    false,
    (id) => id,
  );
  expect(row).toMatchObject({
    brief: "Nothing summarized",
    effective: "Nothing summarized",
    ceiling: "Yours to choose here. Unset, it is Newest part whole: the operator's value.",
    choiceLines: { newest: "The newest part stays whole", words: "Nothing is ever summarized" },
  });
  expect(row?.kind.labels?.newest).toBe("Newest part whole");
  // A choice with no short names keeps the registry's, and says them once.
  const [other] = settingRowsOf(
    [state({ key: "new:one", kind, tenant: null, ceiling: "newest", effective: "words" })],
    false,
    (id) => id,
  );
  expect([other?.brief, other?.choiceLines]).toEqual(["Nothing is ever summarized", {}]);
});

test("the settings are in sections in the page's order, and what no section holds is last", () => {
  const keys = ["new:one", "connect-tools:solidcraft", "compact:next", "taint:ask", "context-max"];
  const rows = settingRowsOf(
    keys.map((key) => state({ key })),
    false,
    (id) => id,
  );
  expect(sectionsOf(rows).map(({ title, rows: held }) => [title, held.map((r) => r.key)])).toEqual([
    ["Chats", ["compact:next", "context-max"]],
    ["Once an agent has read something from outside", ["taint:ask"]],
    ["Connected apps", ["connect-tools:solidcraft"]],
    ["Other", ["new:one"]],
  ]);
});

test("a clamped value says why: the settings now allow more, or less", () => {
  const [lowered] = settingRowsOf([state()], false, (id) => id);
  expect(lowered?.clamped).toBe(
    "What is set here doesn't apply: 60 does, as no more is allowed now.",
  );
  const raised = state({
    kind: { ...RANGE, low: 10 },
    tenant: {
      value: 5,
      version: 1,
      by: { kind: "user", id: "a" },
      at: "2026-10-22T09:00:00Z",
      clamped: true,
    },
    effective: 10,
  });
  expect(settingRowsOf([raised], false, (id) => id)[0]?.clamped).toBe(
    "The settings now allow at least 10: 10 applies.",
  );
});

test("a superset is at least the layer above's, and clamped when more is asked for", () => {
  const tiers = state({
    key: "approve:tiers",
    description: "Which tiers of capability need a person's approval.",
    kind: {
      type: "superset",
      rule: "narrows",
      low: null,
      high: null,
      universe: ["outbound", "read", "run_code", "write"],
    },
    default: ["outbound", "run_code"],
    operator: ["outbound", "read"],
    tenant: {
      value: ["outbound", "write"],
      version: 2,
      by: { kind: "user", id: "alice" },
      at: "2026-11-01T09:00:00Z",
      clamped: true,
    },
    ceiling: ["outbound", "read"],
    effective: ["outbound", "read", "write"],
  });
  const [row] = settingRowsOf([tiers], false, (id) => id);
  expect(row).toMatchObject({
    name: "Tiers that need approval",
    ceiling: "At least outbound, read: the operator's value.",
    clamped:
      "What is set here doesn't apply: outbound, read, write does, as more is asked for now.",
  });
  expect(nameOf(state({ key: "admin-high:different-approver" }))).toBe(
    "Admin actions a second person approves",
  );
});

test("a long list that applies whole isn't said again as the most there may be", () => {
  const offered = (ceiling: string[], effective: string[]) =>
    settingRowsOf(
      [
        state({
          key: "connect-tools:freecad",
          kind: {
            type: "subset",
            low: null,
            high: null,
            universe: ["a", "b", "c", "d"],
            rule: "narrows",
          },
          ceiling,
          effective,
        }),
      ],
      false,
      (id) => id,
    )[0]?.ceiling;
  expect(offered(["a", "b", "c"], ["a", "b", "c"])).toBe("At most these: the operator's value.");
  expect(offered(["a", "b", "c"], ["a", "b"])).toBe("At most a, b, c: the operator's value.");
  expect(offered(["a", "b"], ["a", "b"])).toBe("At most a, b: the operator's value.");
});

test("a value is said as a number, or names, or none", () => {
  expect([said(5), said(["read", "run"]), said([])]).toEqual(["5", "read, run", "none"]);
});

test("a row says what applies, its ceiling and who set it, and whether it is clamped", () => {
  const [row] = settingRowsOf([state()], false, (id) => `${id}@acme.test`);
  expect(row).toMatchObject({
    name: "FreeCAD's tries an hour",
    effective: "60",
    ceiling: "At most 60: the operator's value.",
    clamped: "What is set here doesn't apply: 60 does, as no more is allowed now.",
    version: 3,
    inherits: "the operator's",
  });
  const [unset] = settingRowsOf([state({ operator: null })], false, (id) => id);
  expect(unset?.inherits).toBe("the default");
  expect(row?.here?.value).toBe(90);
  const [inWorkspace] = settingRowsOf([state()], true, (id) => id);
  expect([inWorkspace?.here, inWorkspace?.clamped]).toEqual([null, null]);
  expect(settersOf([state()], false)).toEqual(["alice"]);
  expect(settersOf([state()], true)).toEqual([]);
});

test("a number field takes a whole number within the level's range, and says why not", () => {
  expect(numberOf(" 12 ", 0, 30)).toEqual({ value: 12 });
  for (const text of ["", "1.5", "-1", "1e3", "twelve", "9999999999"]) {
    expect(numberOf(text, 10, 30)).toEqual({ error: "Enter a whole number from 10 to 30." });
  }
  expect(numberOf("31", 10, 30)).toEqual({ error: "Enter a whole number from 10 to 30." });
  // A long one may be grouped as the page writes it, and nothing else that has a comma is one.
  expect(numberOf(" 64,000 ", 1, 200000)).toEqual({ value: 64000 });
  for (const text of ["64,00", ",640", "6400,000", "64.000", "1,000,000,000"]) {
    expect(numberOf(text, 1, 200000)).toEqual({ error: "Enter a whole number from 1 to 200,000." });
  }
  expect(numberOf("5", 10, 30)).toHaveProperty("error");
});

test("a refused change is said from what the page shows, never in grantr's words", () => {
  const [row] = settingRowsOf(
    [state({ ceiling: 20, ceiling_set_by: "tenant", effective: 20 })],
    true,
    (id) => id,
  );
  if (row === undefined) {
    throw new Error("no row");
  }
  expect(refusedWhy(row, 422, 25)).toBe(
    `${row.name} wasn't changed: it may be at most 20 here, as the tenant set it.`,
  );
  expect(refusedWhy(row, 422, 5)).toBe(
    `${row.name} wasn't changed: that value isn't allowed here.`,
  );
  expect(refusedWhy(row, 422, null)).toBe(
    `${row.name} wasn't changed: that value isn't allowed here.`,
  );
  expect(refusedWhy(row, 403, 25)).toBe(`${row.name} wasn't changed: it can't be changed here.`);
  expect(refusedWhy(row, 401, 25)).toBe(
    `${row.name} wasn't changed: you're not signed in. Sign in, then try again.`,
  );
  expect(refusedWhy(row, 503, 25)).toBe(
    `${row.name} wasn't changed: the server couldn't do it just now. Try again in a moment.`,
  );
});

const SWITCH = {
  type: "switch",
  rule: "narrows",
  low: null,
  high: null,
  universe: null,
} as const;

const AMOUNTS = {
  type: "amounts" as const,
  rule: "narrows" as const,
  low: 1,
  high: 200000,
  universe: ["a/m", "b/m"],
  labels: { "a/m": "Fast" },
};

const rowOf = (over: Partial<Parameters<typeof nameOf>[0]>, workspace = true) => {
  const [row] = settingRowsOf([state(over)], workspace, (id) => id);
  if (row === undefined) {
    throw new Error("no row");
  }
  return row;
};

test("a switch is said on or off in words, and amounts by name in order, or none", () => {
  expect([said(true), said(false)]).toEqual(["on", "off"]);
  expect([said({ "b/m": 5, "a/m": 3000 }), said({})]).toEqual(["a/m: 3,000, b/m: 5", "none"]);
});

test("a number for each name takes the boxes with something typed, and names the first bad one", () => {
  const label = (name: string) => `Model ${name}`;
  expect(amountsOf({ "a/m": " 40 ", "b/m": "" }, 1, 100, label)).toEqual({
    value: { "a/m": 40 },
  });
  expect(amountsOf({ "a/m": "", "b/m": "  " }, 1, 100, label)).toEqual({ value: {} });
  expect(amountsOf({ "a/m": "5", "b/m": "x" }, 1, 100, label)).toEqual({
    error: "Model b/m: Enter a whole number from 1 to 100.",
    at: "b/m",
  });
  expect(amountsOf({ "a/m": "101" }, 1, 100, label)).toHaveProperty("at", "a/m");
});

test("a name of amounts is labelled in words with its name, or by its name alone", () => {
  const row = rowOf({ key: "context-max", kind: AMOUNTS, default: {}, ceiling: {}, effective: {} });
  expect([labelOf(row, "a/m"), labelOf(row, "b/m")]).toEqual(["Fast (a/m)", "b/m"]);
  expect(row.name).toBe("Most tokens a chat may use, for each model");
});

test("a switch's ceiling and a clamped value are said in words", () => {
  const off = rowOf({
    key: "compact:auto",
    kind: SWITCH,
    default: true,
    ceiling: false,
    ceiling_set_by: "tenant",
    effective: false,
    workspace: {
      value: true,
      version: 1,
      by: { kind: "user", id: "a" },
      at: "2026-12-24T09:00:00Z",
      clamped: true,
    },
  });
  expect(off.ceiling).toBe("Off only: the tenant's value turned it off.");
  expect(off.clamped).toBe(
    "What is set here doesn't apply: it is off, as a layer above turned it off.",
  );
  expect(off.name).toBe("Compact a long chat by itself");
  const on = rowOf({
    key: "compact:auto",
    kind: SWITCH,
    default: true,
    ceiling: true,
    effective: true,
  });
  expect(on.ceiling).toBe("On or off: the operator's value leaves it on.");
});

test("amounts say what is held above, or that nothing is", () => {
  const none = rowOf({
    key: "context-max",
    kind: AMOUNTS,
    default: {},
    ceiling: {},
    effective: {},
  });
  expect(none.ceiling).toBe("Nothing above sets a maximum: the operator's value.");
  const held = rowOf({
    key: "context-max",
    kind: AMOUNTS,
    default: {},
    ceiling: { "a/m": 9 },
    effective: { "a/m": 9 },
  });
  expect(held.ceiling).toBe("At most a/m: 9: the operator's value.");
});

test("a refused switch or amount is said from what the page shows", () => {
  const off = rowOf({
    key: "compact:auto",
    kind: SWITCH,
    default: true,
    ceiling: false,
    ceiling_set_by: "tenant",
    effective: false,
  });
  expect(refusedWhy(off, 422, true)).toBe(
    `${off.name} wasn't changed: it is off, as the tenant turned it off, and can't be turned on here.`,
  );
  expect(refusedWhy(off, 422, false)).toBe(
    `${off.name} wasn't changed: that value isn't allowed here.`,
  );
  const held = rowOf({
    key: "context-max",
    kind: AMOUNTS,
    default: {},
    ceiling: { "a/m": 9 },
    ceiling_set_by: "tenant",
    effective: { "a/m": 9 },
  });
  expect(refusedWhy(held, 422, { "a/m": 10 })).toBe(
    `${held.name} wasn't changed: an amount may be at most what the tenant set for its model: a/m: 9.`,
  );
  const open = rowOf({
    key: "context-max",
    kind: AMOUNTS,
    default: {},
    ceiling: {},
    effective: {},
  });
  expect(refusedWhy(open, 422, { "a/m": 10 })).toBe(
    `${open.name} wasn't changed: that value isn't allowed here.`,
  );
});

const DRINK = {
  type: "choice" as const,
  rule: "nearest" as const,
  universe: ["tea", "coffee", "water"],
  labels: { tea: "Tea with milk", coffee: "Coffee" },
};

test("a choice is said by its label, or by its name where it has none", () => {
  expect(said("tea")).toBe("tea");
  expect([sayIn(DRINK, "tea"), sayIn(DRINK, "water")]).toEqual(["Tea with milk", "water"]);
  expect(sayIn({ ...DRINK, labels: null }, "tea")).toBe("tea");
  expect(sayIn(RANGE, 1000)).toBe("1,000");
});

test("a preference says that it is chosen here, and what it is unset, and bounds nothing", () => {
  const row = rowOf({
    key: "drink",
    kind: DRINK,
    default: "tea",
    ceiling: "tea",
    ceiling_set_by: "tenant",
    effective: "coffee",
  });
  expect(row.effective).toBe("Coffee");
  expect(row.ceiling).toBe("Yours to choose here. Unset, it is Tea with milk: the tenant's value.");
  expect(refusedWhy(row, 422, "juice")).toBe(
    `${row.name} wasn't changed: that value isn't allowed here.`,
  );
  const cups = rowOf({
    key: "cups",
    kind: { ...RANGE, low: 1, high: 9, rule: "nearest" },
    default: 3,
    ceiling: 3,
    ceiling_set_by: "default",
    effective: 8,
  });
  expect(cups.ceiling).toBe("Yours to choose here. Unset, it is 3: the default.");
  expect(refusedWhy(cups, 422, 8)).toBe(
    `${cups.name} wasn't changed: that value isn't allowed here.`,
  );
});

test("a choice that is no longer one says what applies instead", () => {
  const row = rowOf({
    key: "drink",
    kind: DRINK,
    default: "tea",
    ceiling: "tea",
    effective: "tea",
    workspace: {
      value: "juice",
      version: 1,
      by: { kind: "user", id: "a" },
      at: "2026-12-24T09:00:00Z",
      clamped: true,
    },
  });
  expect(row.clamped).toBe(
    "What is set here is no longer one of its choices: Tea with milk applies.",
  );
});
