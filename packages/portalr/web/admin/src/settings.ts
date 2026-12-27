/**
 * Settings' words (portalr ADR-0067): each setting at a level, the tenant or one of its
 * workspaces, as grantr answers it there (lattice ADR-0030): what applies, how far this level may
 * go and which layer says so, what is set here and by whom, and whether something narrower
 * applies instead.
 */

import { type createQueries, type GrantrApi, type Names, WAYS, workspaceOf } from "@portalr/client";
import { actor } from "./audit";
import { numbers } from "./format";

type SettingState = GrantrApi.components["schemas"]["SettingState"];
type Value = SettingState["effective"];

/** What a value is said from: a setting's own, or names a field holds. */
export type Said = Value | readonly string[];

/** Whether a value is names: `Array.isArray` doesn't tell a readonly array from an object. */
const isNames = (value: Said): value is readonly string[] => Array.isArray(value);

/** One setting as the page shows it. */
export interface SettingRow {
  readonly key: string;
  /** Its name, for its field's label: what it limits, never its key. */
  readonly name: string;
  readonly description: string;
  readonly kind: SettingState["kind"];
  /** What each of a choice's names means, where its name here is a short one of admin's. */
  readonly choiceLines: Readonly<Record<string, string>>;
  /** What applies at this level, in as few words as a line has room for. */
  readonly brief: string;
  /** What applies at this level, said, and as it is. */
  readonly effective: string;
  readonly effectiveValue: Value;
  /**
   * How far this level may go, and which layer says so: at most, or a superset's at least. A
   * preference may be anything: nothing above bounds it (lattice ADR-0052).
   */
  readonly ceiling: string;
  readonly ceilingValue: Value;
  /** Who sets the ceiling, for a choice it leaves out: "the operator", "the tenant". */
  readonly ceilingBy: string;
  /** What is set at this level, or null where nothing is. */
  readonly here: { readonly value: Value; readonly by: string; readonly at: string } | null;
  /** Why what is set here doesn't apply, where something else does; null where it applies. */
  readonly clamped: string | null;
  /** The lowest and highest values its kind takes, where it is a number, or a number for each name. */
  readonly low: number | null;
  readonly high: number | null;
  /** The version a change names: what this level's setting was read at. */
  readonly version: number;
  /** What unsetting it here falls back to: the tenant's value, the operator's, or the default. */
  readonly inherits: string;
}

/**
 * A value as a sentence says it: on or off, a number, a name, names joined, or each name's number.
 * A switch is said in words, never by a colour or a mark alone.
 */
export function said(value: Said): string {
  if (typeof value === "boolean") {
    return value ? "on" : "off";
  }
  if (typeof value === "number") {
    return numbers.format(value);
  }
  if (typeof value === "string") {
    return value;
  }
  if (isNames(value)) {
    return value.length > 0 ? value.join(", ") : "none";
  }
  const amounts = Object.entries(value).sort(([a], [b]) => a.localeCompare(b));
  return amounts.length > 0
    ? amounts.map(([name, n]) => `${name}: ${numbers.format(n)}`).join(", ")
    : "none";
}

/** A setting's value said as its own choice names it: a choice by its label, where it has one. */
export const sayIn = (kind: SettingState["kind"], value: Said): string =>
  (typeof value === "string" && kind.type === "choice" && kind.labels?.[value]) || said(value);

/**
 * A value in as few words as a setting's line has room for: a switch, a number or a choice as it
 * is, one or two names in words, and more of them, or numbers for each name, as how many of how
 * many. The setting says it in full once it is opened.
 */
export function brieflyIn(kind: SettingState["kind"], value: Said): string {
  if (typeof value === "boolean") {
    return value ? "On" : "Off";
  }
  if (typeof value === "number" || typeof value === "string") {
    return sayIn(kind, value);
  }
  const names = isNames(value) ? value : Object.keys(value);
  if (names.length === 0) {
    return "None";
  }
  // A superset's labels say what each name is; a subset's, such as a tool's, only its risk.
  const words = kind.type === "superset" ? kind.labels : undefined;
  return isNames(value) && names.length < 3
    ? names.map((name) => words?.[name] ?? name).join(", ")
    : `${names.length} of ${Math.max(names.length, kind.universe?.length ?? 0)}`;
}

/**
 * What each name of a choice is called here, by its setting's key: the registry's own words for it
 * are a sentence, which is said beneath once the setting is opened. A test holds that every choice
 * lattice-core declares has them.
 */
const CHOICES: Readonly<Record<string, Readonly<Record<string, string>>>> = {
  "compact:how": WAYS,
};

const SETTERS = {
  default: "the default",
  operator: "the operator's value",
  tenant: "the tenant's value",
} as const;

/**
 * Each setting's name, by its key: what it limits, for its field's label and for every sentence
 * that names it, never its key. A test holds that every setting lattice-core declares has one.
 */
const LABELS: Readonly<Record<string, string>> = {
  "connect-per-hour:freecad": "FreeCAD's tries an hour",
  "connect-per-hour:blender": "Blender's tries an hour",
  "connect-tools:freecad": "FreeCAD's tools",
  "connect-tools:blender": "Blender's tools",
  "agent-writes:direct": "Kinds the agent edits directly in Auto",
  "approve:tiers": "Tiers that need approval",
  "approve-within": "Minutes an approval waits for an answer",
  "taint:ask": "Calls that then need approval",
  "taint:narrow": "Calls that may then be made only narrowed",
  "taint:deny": "Calls that may then not be made",
  "admin-high:different-approver": "Admin actions a second person approves",
  "chat:name": "Name a new chat by itself, from what began it",
  "compact:auto": "Compact a long chat by itself",
  "compact:at": "How full a chat gets, in percent, before it is compacted",
  "compact:how": "How a long chat is made shorter",
  "compact:keep": "How much of a chat stays whole when it is compacted, in percent",
  "context-max": "Most tokens a chat may use, for each model",
  "turn-requests": "Most requests to the model one turn of a chat may make",
};

/**
 * The page's sections, in order, each with how the keys it holds begin: by its start, so another
 * app's settings, or another of a chat's, joins its section without a change here.
 */
const SECTIONS: readonly (readonly [title: string, starts: readonly string[]])[] = [
  ["Chats", ["chat:", "compact:", "context-max", "turn-requests"]],
  ["Approvals", ["approve", "admin-high:", "agent-writes:"]],
  ["Once an agent has read something from outside", ["taint:"]],
  ["Connected apps", ["connect-"]],
];

/** The rows in their sections, each in grantr's order; what no section holds is under "Other". */
export function sectionsOf(
  rows: readonly SettingRow[],
): { readonly title: string; readonly rows: readonly SettingRow[] }[] {
  const titled = rows.map((row) => ({
    row,
    title:
      SECTIONS.find(([, starts]) => starts.some((start) => row.key.startsWith(start)))?.[0] ??
      "Other",
  }));
  return [...SECTIONS.map(([title]) => title), "Other"]
    .map((title) => ({
      title,
      rows: titled.filter((each) => each.title === title).map((each) => each.row),
    }))
    .filter((section) => section.rows.length > 0);
}

/** A setting's name: its label, or, for one this admin doesn't know yet, its sentence, less its stop. */
export const nameOf = (state: SettingState): string =>
  LABELS[state.key] ?? state.description.replace(/\.$/u, "");

/**
 * Why what is set here doesn't apply: the settings now allow no less than it, or a layer above,
 * or the settings, allow no more, or, for a superset, a layer above asks for more.
 */
function clampedOf(state: SettingState, value: Value): string {
  const low = state.kind.low;
  if (typeof value === "number" && low != null && value < low) {
    return `The settings now allow at least ${low}: ${said(state.effective)} applies.`;
  }
  if (state.kind.type === "choice") {
    return `What is set here is no longer one of its choices: ${sayIn(state.kind, state.effective)} applies.`;
  }
  if (state.kind.type === "superset") {
    return `What is set here doesn't apply: ${said(state.effective)} does, as more is asked for now.`;
  }
  if (state.kind.type === "switch") {
    return `What is set here doesn't apply: it is ${said(state.effective)}, as a layer above turned it off.`;
  }
  return `What is set here doesn't apply: ${said(state.effective)} does, as no more is allowed now.`;
}

/**
 * How far a level may go: at most the layer above's, or, for a superset, at least it; a switch
 * may be turned off, and on only where the layer above leaves it on; amounts are held for the
 * names the layer above has. A preference may be anything, whatever the layer above chose.
 * A long list of names is "these" where it is the one just said to apply.
 */
function boundOf(state: SettingState): string {
  const by = SETTERS[state.ceiling_set_by];
  if (state.kind.rule === "nearest") {
    return `Yours to choose here. Unset, it is ${sayIn(state.kind, state.ceiling)}: ${by}.`;
  }
  if (state.kind.type === "switch") {
    return state.ceiling === true
      ? `On or off: ${by} leaves it on.`
      : `Off only: ${by} turned it off.`;
  }
  if (state.kind.type === "amounts" && Object.keys(state.ceiling).length === 0) {
    return `Nothing above sets a maximum: ${by}.`;
  }
  const { ceiling } = state;
  const same = isNames(ceiling) && ceiling.length > 2 && said(ceiling) === said(state.effective);
  return `${state.kind.type === "superset" ? "At least" : "At most"} ${same ? "these" : said(ceiling)}: ${by}.`;
}

/** Each setting at a level as the page shows it, with who set it there named as `names` does. */
export function settingRowsOf(
  states: readonly SettingState[],
  workspace: boolean,
  names: Names,
): SettingRow[] {
  return states.map((declared) => {
    const short = CHOICES[declared.key];
    const labels = declared.kind.labels ?? {};
    const state = short
      ? { ...declared, kind: { ...declared.kind, labels: { ...labels, ...short } } }
      : declared;
    const here = workspace ? state.workspace : state.tenant;
    return {
      key: state.key,
      name: nameOf(state),
      description: state.description,
      kind: state.kind,
      choiceLines: short ? labels : {},
      brief: brieflyIn(state.kind, state.effective),
      effective: sayIn(state.kind, state.effective),
      effectiveValue: state.effective,
      ceiling: boundOf(state),
      ceilingValue: state.ceiling,
      ceilingBy: { default: "the deployment", operator: "the operator", tenant: "the tenant" }[
        state.ceiling_set_by
      ],
      here: here ? { value: here.value, by: actor(here.by, names), at: here.at } : null,
      clamped: here?.clamped ? clampedOf(state, here.value) : null,
      low: state.kind.low ?? null,
      high: state.kind.high ?? null,
      version: state.version,
      inherits: workspace
        ? "the tenant's"
        : state.operator === null
          ? "the default"
          : "the operator's",
    };
  });
}

/** The ids of the people who set each setting at a level: the ones whose emails it asks for. */
export const settersOf = (states: readonly SettingState[], workspace: boolean) =>
  states.flatMap((state) => {
    const by = (workspace ? state.workspace : state.tenant)?.by;
    return by?.kind === "user" ? [by.id] : [];
  });

/**
 * A number field's text as a value: a whole number within its kind's bounds, or a sentence saying
 * why not, before grantr is asked. It may be grouped as the page writes one, 64,000. How far this
 * level may go is grantr's to say, with the layer that sets it.
 */
export function numberOf(
  text: string,
  low: number,
  high: number,
): { value: number } | { error: string } {
  const trimmed = text.trim();
  const digits = /^\d{1,3}(,\d{3})+$/u.test(trimmed) ? trimmed.replaceAll(",", "") : trimmed;
  const value = /^\d{1,9}$/u.test(digits) ? Number(digits) : Number.NaN;
  return value >= low && value <= high ? { value } : { error: `Enter ${rangeOf(low, high)}.` };
}

/** The whole numbers a field takes, as its hint and its refusal say them. */
export const rangeOf = (low: number, high: number) =>
  `a whole number from ${numbers.format(low)} to ${numbers.format(high)}`;

/** A name of an amounts setting as its field is labelled: its label in words, with its name. */
export function labelOf(row: SettingRow, name: string): string {
  const label = row.kind.labels?.[name];
  return label === undefined ? name : `${label} (${name})`;
}

/**
 * A group of number fields, one for each name, as a value: each field with something typed is a
 * whole number within the range, and a blank one says nothing of its name. Or the first name
 * that isn't, with a sentence saying why.
 */
export function amountsOf(
  texts: Readonly<Record<string, string>>,
  low: number,
  high: number,
  nameOf: (name: string) => string,
): { value: Record<string, number> } | { error: string; at: string } {
  const value: Record<string, number> = {};
  for (const [name, text] of Object.entries(texts)) {
    if (text.trim() === "") {
      continue;
    }
    const read = numberOf(text, low, high);
    if ("error" in read) {
      return { error: `${nameOf(name)}: ${read.error}`, at: name };
    }
    value[name] = read.value;
  }
  return { value };
}

/** Where a person may narrow settings: on the tenant, and in which of its workspaces. */
export interface Places {
  readonly tenant: boolean;
  readonly workspaces: readonly string[];
  /**
   * Whether some workspaces weren't asked about: one read of grantr's checks asks about the
   * tenant and the first 99 by name, so a workspace's admin of a later one isn't told of it here.
   */
  readonly cut: boolean;
}

/** The most workspaces one read of grantr's checks asks about: its batch's most, but the tenant. */
export const MOST_ASKED = 99;

/**
 * One read of grantr's checks: whether the person holds `grantr:manage_settings` on the tenant and
 * in each of its first 99 workspaces (issue 627). Held on the tenant, it covers every workspace, so
 * all of them are theirs, past the 99 too; grantr checks each change again. A workspace's admins
 * hold it in theirs alone.
 */
export function settingsPlaces(
  queries: ReturnType<typeof createQueries>,
  tenant: string,
  workspaces: readonly string[],
) {
  const sorted = [...workspaces].sort();
  const asked = sorted.slice(0, MOST_ASKED);
  const action = "grantr:manage_settings";
  const checks = [
    { action, resource: { kind: "tenant" as const } },
    ...asked.map((name) => ({ action, resource: workspaceOf(name) })),
  ];
  return {
    ...queries.grantr.checks(tenant, checks),
    select: (answers: boolean[]): Places =>
      answers[0] === true
        ? { tenant: true, workspaces: sorted, cut: false }
        : {
            tenant: false,
            workspaces: asked.filter((_name, at) => answers[at + 1] === true),
            cut: sorted.length > asked.length,
          },
  };
}

/** Whether a person may narrow settings anywhere in the tenant: whether Settings joins the rail. */
export const anywhere = (places: Places) => places.tenant || places.workspaces.length > 0;

/**
 * Why grantr refused to set a value, in the page's words from what the page shows, never grantr's
 * own (portalr ADR-0070): a number over the ceiling is told the ceiling and who set it; a choice
 * of tools, that only what the ceiling offers may be checked; any other value refused, that it
 * isn't allowed; a 403, that it can't be changed here.
 */
export function refusedWhy(row: SettingRow, status: number, tried: Said | null): string {
  return `${row.name} wasn't changed: ${whyRefused(row, status, tried)}`;
}

function whyRefused(row: SettingRow, status: number, tried: Said | null): string {
  if (status === 403) {
    return "it can't be changed here.";
  }
  if (status === 401) {
    return "you're not signed in. Sign in, then try again.";
  }
  if (status !== 422) {
    return "the server couldn't do it just now. Try again in a moment.";
  }
  if (row.kind.rule === "nearest") {
    return "that value isn't allowed here.";
  }
  if (row.kind.type === "switch") {
    return tried === true && row.ceilingValue === false
      ? `it is off, as ${row.ceilingBy} turned it off, and can't be turned on here.`
      : "that value isn't allowed here.";
  }
  if (row.kind.type === "amounts") {
    return said(row.ceilingValue) === "none"
      ? "that value isn't allowed here."
      : `an amount may be at most what ${row.ceilingBy} set for its model: ${said(row.ceilingValue)}.`;
  }
  if (isNames(row.ceilingValue)) {
    return `only what ${row.ceilingBy} offers may be checked here.`;
  }
  const over =
    typeof row.ceilingValue === "number" && typeof tried === "number" && tried > row.ceilingValue;
  return over
    ? `it may be at most ${said(row.ceilingValue)} here, as ${row.ceilingBy} set it.`
    : "that value isn't allowed here.";
}
