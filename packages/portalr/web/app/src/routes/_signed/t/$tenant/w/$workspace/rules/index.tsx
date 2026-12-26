import { allowedIn, keys, refusal, workspaceOf } from "@portalr/client";
import {
  Button,
  ButtonLink,
  Card,
  Disclosure,
  Moment,
  PageHeader,
  Row,
  RowLink,
  Rows,
  SectionTitle,
  StatusBadge,
  TextField,
} from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useActionState, useMemo, useState } from "react";
import { read, SKELETON } from "../../../../../../../rules";
import { Connection, useAutomation, useAutomationStream } from "../../../../../../../workspace";

const ACTIONS = ["reflexr:install_rule"] as const;

/**
 * The workspace's rules, code rules first, each with how far it has read the log, and the
 * schedules that tick into it; and, where grantr allows, a stored rule installed from its JSON.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/rules/")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Automations · ${params.workspace}`) }],
  }),
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(
        context.queries.reflexr.rules(params.tenant, params.workspace),
      ),
      context.queryClient.ensureQueryData(
        context.queries.reflexr.schedules(params.tenant, params.workspace),
      ),
      context.queryClient.ensureQueryData(
        allowedIn(context.queries, params.tenant, workspaceOf(params.workspace), ACTIONS),
      ),
    ]),
  component: Rules,
});

/** A time the server gave, in the reader's own zone, how long ago on hover; or never. */
function When({ at }: { at: string | null }) {
  return at === null ? "never" : <Moment at={at} />;
}

function Rules() {
  const { tenant, workspace } = Route.useParams();
  const { queries, commands, queryClient } = Route.useRouteContext();
  const checks = useMemo(
    () => allowedIn(queries, tenant, workspaceOf(workspace), ACTIONS),
    [queries, tenant, workspace],
  );
  const { data: allowed } = useSuspenseQuery(checks);
  const { data: rules } = useSuspenseQuery(queries.reflexr.rules(tenant, workspace));
  const { data: schedules } = useSuspenseQuery(queries.reflexr.schedules(tenant, workspace));
  // The list is read again as the log says a rule changed (`WorkspaceStreams`).
  const automation = useAutomation();
  const automationStream = useAutomationStream();

  // The field is held here, not by the form, which a sent action resets.
  const [text, setText] = useState(SKELETON);
  const [refused, install, pending] = useActionState(async () => {
    const parsed = read(text);
    if ("refused" in parsed) {
      return parsed.refused;
    }
    const answer = await commands.reflexr.send(tenant, workspace, {
      type: "install_rule",
      rule: parsed.rule,
      provenance: {},
    });
    if (answer.outcome === "refused") {
      return refusal("The automation wasn't installed", answer);
    }
    await queryClient.invalidateQueries({ queryKey: keys.reflexr.rules(tenant, workspace) });
    setText(SKELETON);
    return null;
  }, null);

  return (
    <>
      <PageHeader
        title="Automations"
        actions={
          <ButtonLink
            variant="ghost"
            render={<Link to="/t/$tenant/w/$workspace/runs" params={{ tenant, workspace }} />}
          >
            Runs
          </ButtonLink>
        }
      />
      <Connection
        snapshot={automation}
        onReconnect={automationStream.reconnect}
        waiting="the latest changes to the automations"
      />
      <Rows label="Automations">
        {rules.map((rule) => (
          <Row
            key={rule.rule}
            aria-label={`Automation ${rule.rule}`}
            name={
              <RowLink
                className="font-mono"
                render={
                  <Link
                    to="/t/$tenant/w/$workspace/rules/$rule"
                    params={{ tenant, workspace, rule: rule.rule }}
                  />
                }
              >
                {rule.rule}
              </RowLink>
            }
            meta={rule.origin === "code" ? "in code" : `stored, version ${rule.version}`}
            end={
              <>
                {/* Its state and how far behind it is, kept on one line where the row wraps. */}
                <span className="flex items-center gap-3">
                  <StatusBadge tone={rule.enabled ? "done" : "stopped"}>
                    {rule.enabled ? "Enabled" : "Disabled"}
                  </StatusBadge>
                  <span className="text-muted text-xs">
                    {rule.lag === 0 ? "caught up" : `${rule.lag} behind`}
                  </span>
                </span>
                {rule.dead_letters > 0 && (
                  <span className="text-muted text-xs">
                    {rule.dead_letters === 1
                      ? "1 dead letter"
                      : `${rule.dead_letters} dead letters`}
                  </span>
                )}
              </>
            }
          />
        ))}
      </Rows>
      <section aria-labelledby="schedules" className="flex flex-col gap-3">
        <SectionTitle id="schedules">Schedules</SectionTitle>
        {schedules.length === 0 ? (
          <p>No schedules tick into this workspace.</p>
        ) : (
          <Rows label="Schedules">
            {schedules.map((schedule) => (
              <Row
                key={schedule.schedule}
                aria-label={`Schedule ${schedule.schedule}`}
                name={<code className="font-mono">{schedule.schedule}</code>}
                meta={
                  <>
                    next <When at={schedule.next_tick} />, last <When at={schedule.last_tick} />
                  </>
                }
              />
            ))}
          </Rows>
        )}
      </section>
      {allowed.has("reflexr:install_rule") && (
        // Folded until asked (portalr ADR-0085): installing is a rare act, its JSON long.
        <Disclosure summary="Install an automation…" className="flex flex-col">
          <Card
            render={<form aria-labelledby="install" action={install} />}
            className="flex flex-col gap-3"
          >
            <SectionTitle id="install">Install an automation</SectionTitle>
            <TextField
              label="Automation, as reflexr's JSON"
              value={text}
              onValueChange={setText}
              error={refused}
              render={
                <textarea rows={14} wrap="off" className="w-full font-mono" spellCheck={false} />
              }
              required
            />
            <Button type="submit" pending={pending} className="self-start">
              Install
            </Button>
          </Card>
        </Disclosure>
      )}
    </>
  );
}
