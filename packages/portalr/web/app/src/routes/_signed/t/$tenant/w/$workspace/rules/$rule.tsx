import { allowedIn, keys, Refused, refusal } from "@portalr/client";
import {
  Alert,
  Button,
  ButtonLink,
  ConfirmDialog,
  Disclosure,
  NotFound as NotFoundPage,
  PageHeader,
  RulePipeline,
  rule,
  StatusBadge,
  TextField,
} from "@portalr/ui";
import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, notFound, useNavigate } from "@tanstack/react-router";
import { useActionState, useMemo, useState } from "react";
import { events, read } from "../../../../../../../rules";

const ACTIONS = ["reflexr:update_rule", "reflexr:archive_rule"] as const;

/** The rule a page is about, as grantr names it: the server checks its commands on it. */
const resource = (workspace: string, rule: string) =>
  ({ kind: "rule", workspace, id: rule }) as const;

/**
 * One of the workspace's rules: a code rule, read only, or a stored rule's current version,
 * which, where grantr allows, is edited as JSON or archived. Each change names the version it
 * replaces, so one made over someone else's is refused, not lost.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/rules/$rule")({
  head: ({ params, match }) => ({
    meta: [
      {
        title: match.context.title(
          `${match.status === "notFound" ? "Automation not found" : params.rule} · ${params.workspace}`,
        ),
      },
    ],
  }),
  // Another rule's page starts its editor afresh.
  remountDeps: ({ params }) => params.rule,
  loader: async ({ context, params }) => {
    const { tenant, workspace, rule } = params;
    await context.queryClient.ensureQueryData(
      allowedIn(context.queries, tenant, resource(workspace, rule), ACTIONS),
    );
    try {
      await context.queryClient.ensureQueryData(
        context.queries.reflexr.rule(tenant, workspace, rule),
      );
    } catch (error) {
      if (error instanceof Refused && error.status === 404) {
        throw notFound();
      }
      throw error;
    }
  },
  notFoundComponent: NotFound,
  component: RulePage,
});

/** A rule as its editor starts: indented JSON. */
const shown = (rule: unknown) => `${JSON.stringify(rule, null, 2)}\n`;

function RulePage() {
  const { tenant, workspace, rule: name } = Route.useParams();
  const { queries, commands, queryClient } = Route.useRouteContext();
  const navigate = useNavigate();
  const checks = useMemo(
    () => allowedIn(queries, tenant, resource(workspace, name), ACTIONS),
    [queries, tenant, workspace, name],
  );
  const { data: allowed } = useSuspenseQuery(checks);
  // Read again as the log says the rule changed (`WorkspaceStreams`).
  const { data: held } = useSuspenseQuery(queries.reflexr.rule(tenant, workspace, name));
  const current = held.version ?? 0;
  // How many events it couldn't handle is in the list's word on it, said once that is read.
  const { data: rules } = useQuery(queries.reflexr.rules(tenant, workspace));
  const unread = rules?.find((status) => status.rule === name)?.dead_letters ?? 0;

  // The field is held here, not by the form, which a sent action resets; and the version its
  // text was opened at, or last saved or loaded as, which a change says it replaces.
  const [text, setText] = useState(() => shown(held.rule));
  const [base, setBase] = useState(current);
  const [refused, save, saving] = useActionState(async () => {
    const parsed = read(text);
    if ("refused" in parsed) {
      return parsed.refused;
    }
    if (parsed.rule.name !== name) {
      return `The automation's name is ${name}; install a new automation to rename it.`;
    }
    const answer = await commands.reflexr.send(tenant, workspace, {
      type: "update_rule",
      rule: parsed.rule,
      expected_version: base,
      provenance: {},
    });
    if (answer.outcome === "refused") {
      return refusal("The automation wasn't saved", answer);
    }
    const outcome = answer.result.outcome;
    if (outcome?.type === "rule_version") {
      setBase(outcome.version);
    }
    await queryClient.invalidateQueries({ queryKey: keys.reflexr.rule(tenant, workspace, name) });
    return null;
  }, null);
  const [unarchived, setUnarchived] = useState<string | null>(null);
  async function archive() {
    const answer = await commands.reflexr.send(tenant, workspace, {
      type: "archive_rule",
      rule: name,
      expected_version: base,
    });
    if (answer.outcome === "refused") {
      setUnarchived(refusal("The automation wasn't archived", answer));
      return;
    }
    await navigate({ to: "/t/$tenant/w/$workspace/rules", params: { tenant, workspace } });
  }

  const stored = held.origin === "stored";
  return (
    <section aria-labelledby="rule" className="mx-auto flex w-full max-w-190 flex-col gap-6">
      <PageHeader
        id="rule"
        title={name}
        meta={
          stored
            ? `Stored in this workspace, version ${held.version}.`
            : "In the application's code, the same in every workspace."
        }
        actions={
          stored &&
          allowed.has("reflexr:archive_rule") && (
            <ConfirmDialog
              label="Archive"
              look="danger-soft"
              title={`Archive ${name}?`}
              confirm="Archive the automation"
              onConfirm={archive}
            >
              Version {held.version} stops reacting to events in {workspace}. Its runs stay in the
              log.
            </ConfirmDialog>
          )
        }
      />
      {unarchived && <Alert tone="error">{unarchived}</Alert>}
      <StatusBadge tone={held.rule.enabled === false ? "stopped" : "done"} className="self-start">
        {held.rule.enabled === false ? "Disabled" : "Enabled"}
      </StatusBadge>
      {/* Never why: an error may hold what someone wrote (portalr ADR-0032, ADR-0113). */}
      {unread > 0 && (
        <p className="text-muted text-sm">
          It couldn't handle {events(unread)}, so it did nothing about{" "}
          {unread === 1 ? "it" : "them"}.
        </p>
      )}
      {/* What it is for and does, as the pipeline it runs: above its JSON, folded, or the field
          that edits it (portalr ADR-0017). */}
      {stored && allowed.has("reflexr:update_rule") ? (
        <>
          <RulePipeline rule={held.rule as Record<string, unknown>} />
          {current > base && (
            <Alert tone="info">
              <span className="flex flex-wrap items-center gap-2">
                Version {current} was saved since you opened this.
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setText(shown(held.rule));
                    setBase(current);
                  }}
                >
                  Load version {current}
                </Button>
              </span>
            </Alert>
          )}
          {/* Folded until asked: what it does is above, and its JSON is long (portalr ADR-0113). */}
          <Disclosure summary="Edit its JSON…" className="flex flex-col">
            <form aria-label="Edit the automation" className="flex flex-col gap-2" action={save}>
              <TextField
                label="Automation, as reflexr's JSON"
                value={text}
                onValueChange={setText}
                error={refused}
                render={<textarea rows={20} wrap="off" className="font-mono" spellCheck={false} />}
                required
              />
              <Button type="submit" disabled={saving} className="self-start">
                Save
              </Button>
            </form>
          </Disclosure>
        </>
      ) : (
        rule.render({ rule: held.rule })
      )}
    </section>
  );
}

function NotFound() {
  const { tenant, workspace } = Route.useParams();
  return (
    <NotFoundPage
      title="Automation not found"
      action={
        <ButtonLink
          render={
            <Link
              to="/t/$tenant/w/$workspace/rules"
              params={{ tenant, workspace }}
              activeOptions={{ exact: true }}
            />
          }
        >
          All automations
        </ButtonLink>
      }
    >
      There's no automation here by that name: it may have been archived.
    </NotFoundPage>
  );
}
