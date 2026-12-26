import { PageHeader } from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { type ReactElement, useState } from "react";
import { useAccess } from "../../../../access";
import { Guarded, SaidCard } from "../../../../card";
import {
  failuresSaid,
  feedbackSaid,
  membersSaid,
  spanOf,
  spendSaid,
  workspacesSaid,
} from "../../../../home";

/**
 * A tenant's Home: its members and workspaces, people's feedback, failed turns and spend, each a
 * card from one read, with its own state, so a tool that is down fails its own card alone. A card
 * opens the page that says more, where that page is on the reader's rail; no page here lists the
 * workspaces.
 */
export const Route = createFileRoute("/_signed/t/$tenant/")({ component: Home });

/** A day: Failed turns reads one point, which counts the failures in the day before it. */
const DAY = 86_400;

/** A card as its read shows it: whose tenant, and the page it opens. */
interface Opens {
  readonly tenant: string;
  readonly link: ReactElement | undefined;
}

function Home() {
  const { tenant } = Route.useParams();
  const { allowed } = useAccess(tenant);
  const reads = allowed.has("portalr:read_telemetry");
  const params = { tenant };
  const members = allowed.has("grantr:add_member") ? (
    <Link to="/t/$tenant/access/members" params={params} />
  ) : undefined;
  const feedback = reads ? <Link to="/t/$tenant/feedback" params={params} /> : undefined;
  // Logs draws them, over the day the card counts.
  const failures = reads ? (
    <Link to="/t/$tenant/logs" params={params} search={{ health: 24 }} />
  ) : undefined;
  const spend = allowed.has("portalr:read_spend") ? (
    <Link to="/t/$tenant/usage" params={params} />
  ) : undefined;
  return (
    <>
      <PageHeader title={tenant} meta="How the tenant is doing" />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        <Guarded title="Members" link={members}>
          <Members tenant={tenant} link={members} />
        </Guarded>
        <Guarded title="Workspaces">
          <Workspaces tenant={tenant} />
        </Guarded>
        <Guarded title="Feedback" link={feedback}>
          <Feedback tenant={tenant} link={feedback} />
        </Guarded>
        <Guarded title="Failed turns" link={failures}>
          <Failures tenant={tenant} link={failures} />
        </Guarded>
        <Guarded title="Spend" link={spend}>
          <Spend tenant={tenant} link={spend} />
        </Guarded>
      </div>
    </>
  );
}

function Members({ tenant, link }: Opens) {
  const { queries } = Route.useRouteContext();
  const { data } = useSuspenseQuery(queries.grantr.members(tenant));
  return <SaidCard title="Members" link={link} said={membersSaid(data)} />;
}

function Workspaces({ tenant }: Pick<Opens, "tenant">) {
  const { queries } = Route.useRouteContext();
  const { data } = useSuspenseQuery(queries.artifactr.workspaces(tenant));
  return <SaidCard title="Workspaces" said={workspacesSaid(data)} />;
}

function Feedback({ tenant, link }: Opens) {
  const { queries } = Route.useRouteContext();
  const [week] = useState(() => spanOf(new Date(), 7));
  const { data } = useSuspenseQuery(queries.portalr.scores(tenant, week));
  return <SaidCard title="Feedback" link={link} said={feedbackSaid(data)} />;
}

function Failures({ tenant, link }: Opens) {
  const { queries } = Route.useRouteContext();
  const [day] = useState(() => spanOf(new Date(), 1, DAY));
  const { data } = useSuspenseQuery(queries.portalr.metrics(tenant, "failed_turns", day));
  return <SaidCard title="Failed turns" link={link} said={failuresSaid(data)} />;
}

function Spend({ tenant, link }: Opens) {
  const { queries } = Route.useRouteContext();
  const { data } = useSuspenseQuery(queries.portalr.spend(tenant));
  return <SaidCard title="Spend" link={link} said={spendSaid(data)} />;
}
