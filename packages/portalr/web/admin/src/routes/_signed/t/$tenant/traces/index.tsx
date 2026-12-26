import { TRACES_LIMIT } from "@portalr/client";
import {
  Alert,
  Button,
  CopyButton,
  duration,
  EmptyState,
  ItemTable,
  Minute,
  SegmentedFilter,
  TextField,
  TextLink,
} from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import {
  createFileRoute,
  type ErrorComponentProps,
  Link,
  type SearchSchemaInput,
} from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { opening } from "../../../../../access";
import { Folded, Toolbar } from "../../../../../folded";
import { ReadFailed } from "../../../../../read-failed";
import { Top } from "../../../../../title-line";
import {
  ID_PATTERN,
  RANGES,
  type Shown,
  shownOf,
  startedAt,
  windowOf,
} from "../../../../../traces";
import { Unanswered } from "../../../../../unanswered";

const HEADER = <Top title="Traces" meta="What the agents did, step by step" />;

/**
 * A tenant's traces from Tempo, for whoever may read its telemetry: the newest first, in the last
 * hour, day or week, or a thread's or a run's. Each opens its spans as a tree and a waterfall. The
 * window and the filters are in the address, so a view can be linked to (portalr ADR-0030).
 */
export const Route = createFileRoute("/_signed/t/$tenant/traces/")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Traces · ${params.tenant}`) }],
  }),
  // What a link may give, each of it optional; what the address gives, read with `shownOf`.
  validateSearch: (search: Shown & SearchSchemaInput): Required<Shown> => shownOf(search),
  beforeLoad: ({ context, params }) => opening(context, params.tenant, "portalr:read_telemetry"),
  // The window, worked out once, to the minute it is: the same for a minute.
  loaderDeps: ({ search }: { search: Required<Shown> }) => ({
    window: windowOf(search.hours, new Date()),
    session: search.thread,
    run: search.run,
    analytics: search.analytics,
  }),
  loader: ({ context, params, deps }) =>
    context.queryClient.ensureQueryData(
      context.queries.portalr.traces(params.tenant, deps.window, {
        session: deps.session,
        run: deps.run,
        analytics_session: deps.analytics,
      }),
    ),
  component: Traces,
  notFoundComponent: () => (
    <>
      {HEADER}
      <EmptyState focus title="Traces aren't yours to read here">
        portalr shows a tenant's traces to those who may read its telemetry, such as its owners and
        admins.
      </EmptyState>
    </>
  ),
  errorComponent: ({ error, reset }: ErrorComponentProps) => (
    <ReadFailed title="Traces couldn't be read" header={HEADER} error={error} reset={reset} />
  ),
});

/** A trace's id as the list shows it: its last 8 digits, which its padding doesn't reach. */
const shortened = (id: string) => id.slice(-8);

function Traces() {
  const { tenant } = Route.useParams();
  const shown = Route.useSearch();
  const { window, session, run, analytics } = Route.useLoaderDeps();
  const { queries } = Route.useRouteContext();
  const { data: reading } = useSuspenseQuery(
    queries.portalr.traces(tenant, window, { session, run, analytics_session: analytics }),
  );
  // What a row's copy did, said in one status for the table, not one for each of its rows.
  const [copied, setCopied] = useState("");
  if (reading.status === "unconfigured") {
    return (
      <>
        {HEADER}
        <EmptyState title="Tempo isn't configured">
          Traces are read from Tempo, which this deployment runs without.
        </EmptyState>
      </>
    );
  }
  if (reading.status === "unavailable") {
    return (
      <>
        {HEADER}
        <Unanswered tool="Tempo" reading={reading} />
      </>
    );
  }
  const traces = reading.data;
  const filtered =
    shown.thread !== undefined || shown.run !== undefined || shown.analytics !== undefined;
  return (
    <div className="flex flex-col gap-6">
      {HEADER}
      {/* Keyed by what the address holds, so the form's own fields start from it again when it changes. */}
      <Filter key={JSON.stringify(shown)} shown={shown} />
      {shown.analytics !== undefined && (
        <p className="text-muted text-sm">
          The traces of one analytics session, <code className="font-mono">{shown.analytics}</code>:
          the requests a person who shares how they use the app made in it.
        </p>
      )}
      {traces.length >= TRACES_LIMIT && (
        <Alert tone="warn">
          The newest {TRACES_LIMIT} are shown. A shorter window, or a chat or a run, finds the rest.
        </Alert>
      )}
      <ItemTable
        caption="Traces"
        columns={[
          {
            key: "trace",
            label: "Trace",
            // Its last 8 digits, since an id is padded with zeros at its start, and named and
            // copied whole. Tempo's root span names the trace, but the root may be another
            // tenant's, so isn't read.
            cell: (trace) => (
              <TextLink
                variant="subtle"
                aria-label={`Trace ${trace.trace_id}`}
                render={
                  <Link to="/t/$tenant/traces/$trace" params={{ tenant, trace: trace.trace_id }} />
                }
              >
                <code className="font-mono text-xs" title={trace.trace_id}>
                  {shortened(trace.trace_id)}
                </code>
              </TextLink>
            ),
          },
          {
            key: "at",
            label: "Began",
            cell: (trace) => <Minute at={startedAt(trace.start_ns)} />,
          },
          {
            key: "took",
            label: "Took",
            // Tempo gives a trace's duration only once its root has ended: blank until then.
            cell: (trace) => (trace.duration_ms == null ? null : duration(trace.duration_ms)),
          },
        ]}
        items={traces}
        keyOf={(trace) => trace.trace_id}
        // Beside the row, not in its first cell, which names the row.
        actions={(trace) => (
          <CopyButton
            text={trace.trace_id}
            what={`trace ${shortened(trace.trace_id)}`}
            onSaid={setCopied}
          />
        )}
        empty={
          filtered
            ? { title: "No traces match", body: "Widen the window, or clear the chat or run." }
            : {
                title: "No traces in this window",
                body: "A trace is made each time the agent takes a turn or an automation runs.",
              }
        }
      />
      <p role="status" className="sr-only">
        {copied}
      </p>
    </div>
  );
}

/** The window, and a thread's or a run's id: applying them puts them in the address. */
function Filter({ shown }: { shown: Required<Shown> }) {
  const navigate = Route.useNavigate();
  const [hours, setHours] = useState(String(shown.hours));
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    void navigate({ search: shownOf(form) });
  }
  return (
    <Toolbar>
      <Folded
        title="Find"
        action="Find…"
        kind="filter"
        said={[
          RANGES.find((range) => range.hours === shown.hours)?.label,
          shown.thread && `chat ${shown.thread}`,
          shown.run && `run ${shown.run}`,
        ]
          .filter(Boolean)
          .join(", ")}
        defaultOpen={Boolean(shown.thread || shown.run)}
      >
        <form className="grid gap-3 sm:grid-cols-3" onSubmit={apply}>
          <SegmentedFilter
            label="Window"
            showLabel
            name="hours"
            segments={RANGES.map((range) => ({ value: String(range.hours), label: range.label }))}
            value={hours}
            onValueChange={setHours}
          />
          <TextField
            label="Chat"
            name="thread"
            defaultValue={shown.thread ?? ""}
            autoComplete="off"
            spellCheck={false}
            pattern={`\\s*${ID_PATTERN}\\s*|`}
          />
          <TextField
            label="Run"
            name="run"
            defaultValue={shown.run ?? ""}
            autoComplete="off"
            spellCheck={false}
            pattern={`\\s*${ID_PATTERN}\\s*|`}
          />
          <div className="flex flex-wrap gap-2 sm:col-span-3">
            <Button type="submit">Apply</Button>
            <Button
              variant="secondary"
              onClick={() =>
                void navigate({ search: { hours: shown.hours, thread: undefined, run: undefined } })
              }
            >
              Clear
            </Button>
          </div>
        </form>
      </Folded>
    </Toolbar>
  );
}
