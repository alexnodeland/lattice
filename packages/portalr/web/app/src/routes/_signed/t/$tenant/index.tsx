import { EmptyState, PageHeader, Row, RowLink, Rows } from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { TenantShell } from "../../../../tenant-shell";

/**
 * The workspaces the caller can open in the tenant, as grantr lists them, in order, each a row
 * that opens its Home; the tenant's other place, the approvals waiting in any of them, is in the
 * frame (portalr ADR-0105). Nothing is read per workspace.
 */
export const Route = createFileRoute("/_signed/t/$tenant/")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Workspaces · ${params.tenant}`) }],
  }),
  loader: ({ context }) =>
    context.queryClient.ensureQueryData(context.queries.grantr.memberships(context.user)),
  component: Workspaces,
});

function Workspaces() {
  const { tenant } = Route.useParams();
  const { queries } = Route.useRouteContext();
  const { data: me } = useSuspenseQuery(queries.grantr.me(tenant));
  return (
    <TenantShell tenant={tenant} at="/t/$tenant">
      <div className="mx-auto flex w-full max-w-190 flex-col gap-6 lg:gap-8">
        <PageHeader title={tenant} />
        {me.workspaces.length === 0 ? (
          <EmptyState title="No workspaces">There is no workspace here you can open.</EmptyState>
        ) : (
          <Rows label="Workspaces">
            {[...me.workspaces].sort().map((workspace) => (
              <Row
                key={workspace}
                name={
                  <RowLink
                    render={<Link to="/t/$tenant/w/$workspace" params={{ tenant, workspace }} />}
                  >
                    {workspace}
                  </RowLink>
                }
              />
            ))}
          </Rows>
        )}
      </div>
    </TenantShell>
  );
}
