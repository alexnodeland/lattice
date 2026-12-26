/**
 * Approvals that wait for the reader, each a row (grantr ADR-0040): what is asked, by whom, where
 * and when. The tenant's page lists them all, and an Inbox those that none of its chats asks.
 */

import { type Approval, askedBy, confirmPage, peopleIn, usePeople } from "@portalr/client";
import { Ago, Row, RowLink, Rows } from "@portalr/ui";
import { Link, useRouteContext } from "@tanstack/react-router";

/**
 * A row opens the approval's page; a confirmation of the reader's own `admin_high` call opens
 * admin's confirm page instead, the only page that answers it (lattice RFC-0014).
 */
export function ApprovalRows({
  label,
  tenant,
  approvals,
}: {
  label: string;
  tenant: string;
  approvals: readonly Approval[];
}) {
  const { config, queries, user } = useRouteContext({ from: "/_signed" });
  const names = usePeople(
    queries,
    config.people,
    tenant,
    approvals.flatMap((approval) => peopleIn(approval, user)),
  );
  return (
    <Rows label={label}>
      {approvals.map((approval) => (
        <Row
          key={approval.id}
          name={
            approval.answerers.confirmation ? (
              <RowLink href={confirmPage(approval.id)}>{approval.rendering.title}</RowLink>
            ) : (
              <RowLink
                render={
                  <Link
                    to="/t/$tenant/approvals/$approval"
                    params={{ tenant, approval: approval.id }}
                  />
                }
              >
                {approval.rendering.title}
              </RowLink>
            )
          }
          meta={
            <>
              {`Asked by ${askedBy(approval, user, names)} in ${approval.scope.workspace_id}, `}
              <Ago at={approval.asked_at} />
              {approval.answerers.confirmation ? ". Yours to confirm, in admin." : ""}
            </>
          }
        />
      ))}
    </Rows>
  );
}
