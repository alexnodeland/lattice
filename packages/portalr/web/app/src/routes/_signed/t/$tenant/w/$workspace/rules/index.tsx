import { allowedIn, keys, type ReflexrApi, refusal, workspaceOf } from "@portalr/client";
import {
  Button,
  Card,
  Disclosure,
  EmptyState,
  Minute,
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
import { type ReactNode, useActionState, useMemo, useState } from "react";
import { AutomationsSwitch } from "../../../../../../../automations-switch";
import { events, read, SKELETON } from "../../../../../../../rules";
import { Connection, useAutomation, useAutomationStream } from "../../../../../../../workspace";

const ACTIONS = ["reflexr:install_rule"] as const;

/**
 * The workspace's rules, code rules first, each by what it is for (portalr ADR-0113), and the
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

/** When a schedule ticks next, and last did, in the reader's own zone. */
function ticks({ next_tick, last_tick }: ReflexrApi.components["schemas"]["ScheduleStatus"]) {
  if (next_tick === null) {
    return "Not started yet";
  }
  return (
    <>
      Next <Minute at={next_tick} />
      {last_tick !== null && (
        <>
          , last <Minute at={last_tick} />
        </>
      )}
    </>
  );
}

/**
 * What is out of the ordinary about a rule, or nothing: one that is on and keeps up says nothing,
 * so that the one that doesn't is seen (portalr ADR-0113).
 */
function unusual(rule: ReflexrApi.components["schemas"]["RuleStatus"]): ReactNode {
  const said = [
    rule.lag > 0 && `${events(rule.lag)} behind`,
    rule.dead_letters > 0 && `couldn't handle ${events(rule.dead_letters)}`,
  ].filter((words) => words !== false);
  return (
    (!rule.enabled || said.length > 0) && (
      <>
        {!rule.enabled && <StatusBadge tone="stopped">Disabled</StatusBadge>}
        {said.length > 0 && <span className="text-muted text-xs">{said.join(", ")}</span>}
      </>
    )
  );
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
        actions={<AutomationsSwitch tenant={tenant} workspace={workspace} />}
      />
      <Connection
        snapshot={automation}
        onReconnect={automationStream.connectNow}
        waiting="the latest changes to the automations"
      />
      {rules.length === 0 ? (
        <EmptyState title="No automations yet">
          An automation runs an agent or a function when something happens in the workspace.
        </EmptyState>
      ) : (
        <Rows label="Automations">
          {rules.map((rule) => {
            const purpose = rule.description.trim();
            return (
              <Row
                key={rule.rule}
                aria-label={`Automation ${rule.rule}`}
                name={
                  <RowLink
                    {...(!purpose && { className: "font-mono" })}
                    render={
                      <Link
                        to="/t/$tenant/w/$workspace/rules/$rule"
                        params={{ tenant, workspace, rule: rule.rule }}
                      />
                    }
                  >
                    {purpose || rule.rule}
                  </RowLink>
                }
                meta={
                  <>
                    {purpose && (
                      <>
                        <span className="font-mono">{rule.rule}</span>,{" "}
                      </>
                    )}
                    {rule.origin === "code" ? "in code" : `stored, version ${rule.version}`}
                  </>
                }
                end={unusual(rule)}
              />
            );
          })}
        </Rows>
      )}
      {schedules.length > 0 && (
        <section aria-labelledby="schedules" className="flex flex-col gap-3">
          <SectionTitle id="schedules">Schedules</SectionTitle>
          <Rows label="Schedules">
            {schedules.map((schedule) => (
              <Row
                key={schedule.schedule}
                aria-label={`Schedule ${schedule.schedule}`}
                name={<code className="font-mono">{schedule.schedule}</code>}
                meta={ticks(schedule)}
              />
            ))}
          </Rows>
        </section>
      )}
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
