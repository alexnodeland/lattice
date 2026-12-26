import { keys, type SettingValue } from "@portalr/client";
import {
  Alert,
  Badge,
  Button,
  CheckboxGroup,
  ChoiceList,
  Disclosure,
  EmptyState,
  Minute,
  PageHeader,
  Rows,
  SectionTitle,
  TextField,
} from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import {
  createFileRoute,
  type ErrorComponentProps,
  notFound,
  type SearchSchemaInput,
} from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";
import { useNames } from "../../../../access";
import type { Context } from "../../../../context";
import { type Level, levelOf } from "../../../../integrations";
import { ReadFailed } from "../../../../read-failed";
import {
  amountsOf,
  anywhere,
  labelOf,
  MOST_ASKED,
  numberOf,
  type Places,
  rangeOf,
  refusedWhy,
  type SettingRow,
  said,
  sayIn,
  sectionsOf,
  settersOf,
  settingRowsOf,
  settingsPlaces,
} from "../../../../settings";
import { Top } from "../../../../title-line";
import { Where } from "../../../../where";

const title = "Settings";
const meta = "What applies here. A tenant or a workspace may lower a limit, never raise it.";

/**
 * A tenant's settings, for whoever may narrow them somewhere in it: its owners and admins on the
 * tenant and in each workspace, a workspace's admins in theirs (issue 627). The level is chosen in the
 * address, of those the reader may narrow. Each setting is a line that says what applies, in a
 * section of its own kind, and opens to how far this level may go and which layer says so, what is
 * set here and by whom, and its field: it is lowered or narrowed at that level, never past the
 * layer above, or set back to what it inherits (lattice ADR-0030, portalr ADR-0067, ADR-0069,
 * ADR-0115).
 */
export const Route = createFileRoute("/_signed/t/$tenant/settings")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Settings · ${params.tenant}`) }],
  }),
  validateSearch: (search: Level & SearchSchemaInput): Level => levelOf(search),
  beforeLoad: async ({ context, params }) => {
    if (!anywhere(await placesIn(context, params.tenant))) {
      throw notFound();
    }
  },
  loaderDeps: ({ search }: { search: Level }) => ({ workspace: search.workspace }),
  loader: async ({ context, params, deps }) => {
    const { queries, queryClient } = context;
    const places = await placesIn(context, params.tenant);
    const level = levelIn(places, deps.workspace);
    if (level.mine) {
      await queryClient.ensureQueryData(queries.grantr.settings(params.tenant, level.workspace));
    }
  },
  component: SettingsPage,
  notFoundComponent: () => (
    <>
      <PageHeader title={title} meta={meta} />
      <EmptyState focus title="Settings aren't yours to change here">
        Settings are lowered by a tenant's owners and admins, and in a workspace by its admins.
      </EmptyState>
    </>
  ),
  errorComponent: ({ error, reset }: ErrorComponentProps) => (
    <ReadFailed
      title="Settings couldn't be read"
      header={<PageHeader title={title} meta={meta} />}
      error={error}
      reset={reset}
    />
  ),
});

/** Where the reader may narrow settings in the tenant: one read of grantr's checks, cached. */
async function placesIn(
  { queries, queryClient }: Pick<Context, "queries" | "queryClient">,
  tenant: string,
): Promise<Places> {
  const workspaces = await queryClient.ensureQueryData(queries.artifactr.workspaces(tenant));
  const asked = settingsPlaces(queries, tenant, workspaces);
  return asked.select(await queryClient.ensureQueryData(asked));
}

/**
 * The level shown: the one the address names, or with none named, the tenant, or for a
 * workspace's admin who may not narrow the tenant's, their first workspace; and whether it is
 * one the reader may narrow.
 */
function levelIn(places: Places, asked: string | undefined) {
  const workspace = asked ?? (places.tenant ? undefined : places.workspaces[0]);
  const mine = workspace === undefined ? places.tenant : places.workspaces.includes(workspace);
  return { workspace, mine };
}

/** The page: its level, chosen in the address of those the reader may narrow, and its settings. */
function SettingsPage() {
  const { tenant } = Route.useParams();
  const asked = Route.useSearch().workspace;
  const { queries } = Route.useRouteContext();
  const { data: workspaces } = useSuspenseQuery(queries.artifactr.workspaces(tenant));
  const { data: places } = useSuspenseQuery(settingsPlaces(queries, tenant, workspaces));
  const navigate = Route.useNavigate();
  const { workspace, mine } = levelIn(places, asked);
  const known = workspace === undefined || workspaces.includes(workspace);
  return (
    <div className="flex flex-col gap-6">
      <Top title={title} meta={meta} focus />
      <Where
        value={workspace ?? ""}
        onChange={(chosen) => void navigate({ search: levelOf({ workspace: chosen }) })}
        options={[
          ...(places.tenant ? [{ value: "", label: "The tenant" }] : []),
          ...(mine || workspace === undefined ? [] : [{ value: workspace, label: workspace }]),
          ...places.workspaces.map((name) => ({ value: name, label: `Workspace ${name}` })),
        ]}
      />
      {places.cut && (
        <p className="text-muted text-sm">
          {`Only the first ${MOST_ASKED} workspaces by name are checked here; a later one's settings are changed through grantr's API.`}
        </p>
      )}
      {mine ? (
        <LevelSettings key={workspace ?? ""} tenant={tenant} workspace={workspace} />
      ) : known ? (
        <EmptyState title="Not a workspace you administer">
          You may change settings in the workspaces listed above. Choose one of them.
        </EmptyState>
      ) : (
        <EmptyState title="No such workspace">
          This tenant has no workspace by that name. Choose one of those listed above.
        </EmptyState>
      )}
    </div>
  );
}

/** A level's settings, each narrowed there. */
function LevelSettings({ tenant, workspace }: { tenant: string; workspace: string | undefined }) {
  const { queries } = Route.useRouteContext();
  const { data: view } = useSuspenseQuery(queries.grantr.settings(tenant, workspace));
  const inWorkspace = workspace !== undefined;
  const names = useNames(tenant, settersOf(view.settings, inWorkspace));
  const rows = settingRowsOf(view.settings, inWorkspace, names);
  return (
    <div className="flex flex-col gap-6">
      {sectionsOf(rows).map((section) => (
        <section key={section.title} className="flex flex-col gap-3">
          <SectionTitle>{section.title}</SectionTitle>
          <Rows label={`${section.title}, ${inWorkspace ? `in ${workspace}` : "on the tenant"}`}>
            {section.rows.map((row) => (
              // Kept by its key alone, so a change read back keeps what has the focus.
              <Setting key={row.key} row={row} tenant={tenant} workspace={workspace} />
            ))}
          </Rows>
        </section>
      ))}
      {view.unknown.length > 0 && (
        <Alert tone="info">
          {`Also stored here, but no longer a setting, so never applied: ${view.unknown.join(", ")}.`}
        </Alert>
      )}
    </div>
  );
}

/**
 * Focus something of a row's, only where the reader hasn't moved on: from nowhere, or from within
 * the row's form; never from another row they have started on.
 */
function focusWithin(form: HTMLFormElement | null, target: Element | null) {
  const active = document.activeElement;
  const free = active === null || active === document.body || form?.contains(active);
  if (free && target instanceof HTMLElement) {
    target.focus();
  }
}

/** A field's first control: the number's box, a radio, or the first box that may be checked. */
function controlOf(form: HTMLFormElement | null, field: string, draft: Draft) {
  switch (draft.kind) {
    case "names":
      return form?.querySelector('[role="checkbox"]:not([data-disabled])') ?? null;
    case "switch":
    case "choice":
      return form?.querySelector('[role="radio"]:not([data-disabled])') ?? null;
    case "amounts":
      // The box a refusal is about, else the first.
      return (
        form?.querySelector('input[aria-invalid="true"]') ?? form?.querySelector("input") ?? null
      );
    case "number":
      return document.getElementById(field);
  }
}

/** A setting's value as a change sends it: on or off, a number, a name, names, amounts, or null. */
type Sent = SettingValue;

/** What a field holds before it is sent: a number's text, on or off, a name, names, or amounts' texts. */
type Draft =
  | { readonly kind: "number"; readonly text: string }
  | { readonly kind: "switch"; readonly on: boolean }
  | { readonly kind: "choice"; readonly name: string }
  | { readonly kind: "names"; readonly names: readonly string[] }
  | { readonly kind: "amounts"; readonly texts: Readonly<Record<string, string>> };

/**
 * What a row's field starts from: what is set here, or, unset, what applies. A subset starts from
 * those the layer above still offers, so none is checked that can't be unchecked; a superset
 * starts with those the layer above asks for, which stay checked (lattice ADR-0038). A switch and
 * a choice start from what applies, and amounts from what is set here alone: a blank box says nothing.
 */
function draftOf(row: SettingRow): Draft {
  const value = row.here?.value ?? row.effectiveValue;
  switch (row.kind.type) {
    case "switch":
      return { kind: "switch", on: value === true };
    case "choice":
      // What applies, not what is set: a name the registry no longer has can't be chosen.
      return { kind: "choice", name: said(row.effectiveValue) };
    case "amounts": {
      const set = row.here !== null && typeof row.here.value === "object" ? row.here.value : {};
      const texts: Record<string, string> = {};
      for (const name of row.kind.universe ?? []) {
        const amount = (set as Readonly<Record<string, number>>)[name];
        texts[name] = amount === undefined ? "" : `${amount}`;
      }
      return { kind: "amounts", texts };
    }
    case "subset":
    case "superset": {
      const names = Array.isArray(value) ? (value as readonly string[]) : [];
      const above = Array.isArray(row.ceilingValue) ? (row.ceilingValue as readonly string[]) : [];
      if (row.kind.type === "superset") {
        return { kind: "names", names: [...new Set([...names, ...above])].sort() };
      }
      const offered = new Set(above);
      return { kind: "names", names: names.filter((name) => offered.has(name)) };
    }
    default:
      return { kind: "number", text: row.here === null ? "" : said(row.here.value) };
  }
}

/** A draft that holds for one version of a setting: what the reader typed, or kept after a 409. */
type Held = { readonly version: number; readonly draft: Draft } | null;

/**
 * One setting at a level: a line with what applies, and, opened, why, and its field to narrow it,
 * or unset it. A send that is refused, or that someone else was before, opens it again, so what
 * came of it is never said where nobody sees it.
 */
function Setting({
  row,
  tenant,
  workspace,
}: {
  row: SettingRow;
  tenant: string;
  workspace: string | undefined;
}) {
  const { commands, queryClient, queries } = Route.useRouteContext();
  // What the field holds, for the version read: what the reader typed at it, or what they tried,
  // kept after someone else changed it first, at the version that came back; else what is set.
  const [edited, setEdited] = useState<Held>(null);
  const [kept, setKept] = useState<Held>(null);
  const draft =
    edited?.version === row.version
      ? edited.draft
      : kept?.version === row.version
        ? kept.draft
        : draftOf(row);
  const setDraft = (next: Draft) => setEdited({ version: row.version, draft: next });
  const [error, setErrorText] = useState<string | null>(null);
  // The name whose box a refusal is about, for a number for each name; the first otherwise.
  const [errorAt, setErrorAt] = useState<string | null>(null);
  // Each refusal is counted, so the same words again still take the field's focus, and are
  // read out again.
  const [refusals, setRefusals] = useState(0);
  const setError = (said: string | null, at: string | null = null) => {
    setErrorText(said);
    setErrorAt(at);
    if (said !== null) {
      setRefusals((count) => count + 1);
      setOpen(true);
    }
  };
  const [done, setDone] = useState("");
  const [open, setOpen] = useState(false);
  const [stale, setStale] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const sending = useRef(false);
  const field = useId();
  const warning = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (stale) {
      focusWithin(form.current, warning.current);
    }
  }, [stale]);
  useEffect(() => {
    if (refusals > 0) {
      focusWithin(form.current, controlOf(form.current, field, draftOf(row)));
    }
  }, [refusals, field, row]);

  /** Send a value, or unset with null, at the version read, once, and say what came of it. */
  async function send(value: Sent) {
    if (sending.current) {
      return;
    }
    sending.current = true;
    setSaving(true);
    setError(null);
    setStale(null);
    setDone("");
    try {
      await sent(value);
    } finally {
      sending.current = false;
      setSaving(false);
    }
  }

  /** What came of a send, said, with the setting read back. */
  async function sent(value: Sent) {
    const answer = await commands.grantr.setSetting(tenant, row.key, value, row.version, workspace);
    if (answer.outcome === "done") {
      setDone(`${row.name}: ${sayIn(row.kind, answer.result.effective)} applies.`);
      if (value === null) {
        // Its unset button goes once nothing is set here: the field keeps the focus instead.
        focusWithin(form.current, controlOf(form.current, field, draft));
      }
    } else if (answer.status === 409) {
      const tried = draft;
      await queryClient.invalidateQueries({ queryKey: keys.grantr.settings(tenant) });
      const now = queryClient
        .getQueryData(queries.grantr.settings(tenant, workspace).queryKey)
        ?.settings.find((state) => state.key === row.key);
      if (now !== undefined) {
        setKept({ version: now.version, draft: tried });
      }
      setOpen(true);
      const here = workspace === undefined ? now?.tenant : now?.workspace;
      const what = value === null ? "unset it" : `set ${sayIn(row.kind, value)}`;
      setStale(
        `${row.name} was changed by someone else since you read it: ${
          here ? `it is set here to ${sayIn(row.kind, here.value)} now` : "nothing is set here now"
        }, and ${now ? sayIn(row.kind, now.effective) : "what it was"} applies. You tried to ${what}, which wasn't saved: save again if you still want it.`,
      );
    } else {
      setError(refusedWhy(row, answer.status, value));
    }
    if (answer.outcome === "done") {
      await queryClient.invalidateQueries({ queryKey: keys.grantr.settings(tenant) });
    }
  }

  const low = row.low ?? 0;
  // Nothing above bounds a preference but its own range (lattice ADR-0052).
  const ceiling =
    typeof row.ceilingValue !== "number"
      ? 0
      : row.kind.rule === "nearest"
        ? (row.high ?? row.ceilingValue)
        : row.ceilingValue;
  const save = () => {
    switch (draft.kind) {
      case "switch":
        void send(draft.on);
        return;
      case "choice":
        void send(draft.name);
        return;
      case "names":
        void send(draft.names);
        return;
      case "amounts": {
        const read = amountsOf(draft.texts, low, row.high ?? low, (name) => labelOf(row, name));
        if ("error" in read) {
          setError(read.error, read.at);
          return;
        }
        void send(read.value);
        return;
      }
      case "number": {
        const read = numberOf(draft.text, low, row.high ?? ceiling);
        if ("error" in read) {
          setError(read.error);
          return;
        }
        void send(read.value);
        return;
      }
    }
  };

  const above = new Set(Array.isArray(row.ceilingValue) ? (row.ceilingValue as string[]) : []);
  const superset = row.kind.type === "superset";
  // Off above, a switch can only stay off: nothing on this level turns it on again.
  const locked = row.kind.type === "switch" && row.ceilingValue === false;
  // Its line has said its name: the field has it for a screen reader alone.
  const named = <span className="sr-only">{row.name}</span>;
  const changed = JSON.stringify(draft) !== JSON.stringify(draftOf(row));
  return (
    <li>
      <Disclosure
        look="block"
        open={open}
        onOpenChange={setOpen}
        triggerClassName="items-center px-(--list-row-pad-x) py-(--list-row-pad-y) text-sm"
        panelClassName="data-open:pt-0"
        summary={
          <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-4 gap-y-0.5">
            <span className="min-w-0 break-words font-medium">{row.name}</span>
            <span className="flex min-w-0 items-center gap-2 text-muted">
              {row.here && <Badge>{row.clamped ? "Set here, doesn't apply" : "Set here"}</Badge>}
              <span className="min-w-0 truncate tabular-nums">{row.brief}</span>
            </span>
          </span>
        }
      >
        <div className="flex flex-col gap-3 ps-[calc(var(--list-row-pad-x)+var(--space-4)+var(--disclosure-gap))] pe-(--list-row-pad-x) pb-4 text-sm">
          <div className="flex flex-col gap-0.5 text-muted">
            {/* One this admin has no name for is named by its own sentence, which needs no second saying. */}
            {!row.description.startsWith(row.name) && <p>{row.description}</p>}
            <p>{`Applies: ${row.effective}. ${row.ceiling}`}</p>
            {row.here && (
              <p>
                {`Set here to ${sayIn(row.kind, row.here.value)} by ${row.here.by}, `}
                <Minute at={row.here.at} />.
              </p>
            )}
            {row.clamped && <p>{row.clamped}</p>}
          </div>
          <form
            ref={form}
            className="flex flex-col gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              save();
            }}
          >
            {stale && (
              <div ref={warning} tabIndex={-1}>
                <Alert tone="warn">{stale}</Alert>
              </div>
            )}
            {draft.kind === "number" && (
              <TextField
                id={field}
                label={named}
                hint={`Enter ${rangeOf(low, Math.max(low, ceiling))}.`}
                inputMode="numeric"
                value={draft.text}
                onChange={(event) => setDraft({ kind: "number", text: event.currentTarget.value })}
                error={error}
              />
            )}
            {draft.kind === "switch" && (
              <ChoiceList
                label={row.name}
                value={draft.on ? "on" : "off"}
                disabled={locked}
                onChange={(chosen) => setDraft({ kind: "switch", on: chosen === "on" })}
                options={[
                  {
                    value: "on",
                    label: "On",
                    line: locked
                      ? `Not allowed: ${row.ceilingBy} turned it off.`
                      : "It can still be turned off below this.",
                  },
                  { value: "off", label: "Off", line: "It can't be turned on below this." },
                ]}
              />
            )}
            {draft.kind === "choice" && (
              <ChoiceList
                label={row.name}
                value={draft.name}
                onChange={(name) => setDraft({ kind: "choice", name })}
                options={(row.kind.universe ?? []).map((name) => ({
                  value: name,
                  label: row.kind.labels?.[name] ?? name,
                  line: row.choiceLines[name],
                }))}
              />
            )}
            {draft.kind === "names" && (
              <CheckboxGroup
                legend={named}
                hint={
                  superset
                    ? `Checked ones are asked for here. One ${row.ceilingBy} asks for can't be unchecked.`
                    : `Checked tools are offered here. A tool ${row.ceilingBy} doesn't offer can't be checked.`
                }
                value={draft.names}
                onValueChange={(names) => setDraft({ kind: "names", names })}
                error={error}
                choices={(row.kind.universe ?? []).map((name) => {
                  const label = row.kind.labels?.[name];
                  // A subset's name outside the layer above can't be checked; a superset's inside it
                  // can't be unchecked.
                  const fixed = superset ? above.has(name) : !above.has(name);
                  const why = superset
                    ? `Asked for by ${row.ceilingBy}`
                    : `Not offered by ${row.ceilingBy}`;
                  return {
                    value: name,
                    label: label === undefined ? name : `${name} (${label})`,
                    ...(fixed ? { disabled: true, description: why } : {}),
                  };
                })}
              />
            )}
            {draft.kind === "amounts" && (
              <fieldset className="flex flex-col gap-2">
                <legend className="sr-only">{row.name}</legend>
                {Object.keys(draft.texts).map((name, at) => (
                  <TextField
                    key={name}
                    id={at === 0 ? field : `${field}-${at}`}
                    label={labelOf(row, name)}
                    hint={`Enter ${rangeOf(low, row.high ?? low)}, or leave it blank for no maximum here.${
                      row.ceilingValue !== null &&
                      typeof row.ceilingValue === "object" &&
                      !Array.isArray(row.ceilingValue) &&
                      name in row.ceilingValue
                        ? ` At most ${said((row.ceilingValue as Readonly<Record<string, number>>)[name] ?? 0)} here.`
                        : ""
                    }`}
                    inputMode="numeric"
                    value={draft.texts[name] ?? ""}
                    onChange={(event) =>
                      setDraft({
                        kind: "amounts",
                        texts: { ...draft.texts, [name]: event.currentTarget.value },
                      })
                    }
                    error={
                      error !== null && (errorAt === null ? at === 0 : errorAt === name)
                        ? error
                        : null
                    }
                  />
                ))}
              </fieldset>
            )}
            {(draft.kind === "switch" || draft.kind === "choice") && error !== null && (
              <Alert tone="warn">{error}</Alert>
            )}
            {/* There before anything is said, so what is said is announced as it changes. */}
            <p role="status" className="text-muted text-sm">
              {done}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button
                type="submit"
                variant={changed ? "primary" : "secondary"}
                pending={saving}
                disabled={locked}
              >
                Save<span className="sr-only"> {row.name}</span>
              </Button>
              {row.here && (
                <Button variant="secondary" pending={saving} onClick={() => void send(null)}>
                  {`Use ${row.inherits}`}
                  <span className="sr-only"> for {row.name}</span>
                </Button>
              )}
            </div>
          </form>
        </div>
      </Disclosure>
    </li>
  );
}
