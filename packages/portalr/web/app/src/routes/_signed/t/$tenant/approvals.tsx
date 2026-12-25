import { createFileRoute, Outlet } from "@tanstack/react-router";
import { TenantShell } from "../../../../tenant-shell";

/**
 * The tenant's approvals, in the frame the tenant's workspaces are listed in. Approvals come from
 * every workspace, so no workspace's frame holds them (grantr ADR-0040).
 */
export const Route = createFileRoute("/_signed/t/$tenant/approvals")({
  loader: ({ context }) =>
    context.queryClient.ensureQueryData(context.queries.grantr.memberships(context.user)),
  component: Approvals,
});

function Approvals() {
  const { tenant } = Route.useParams();
  return (
    <TenantShell tenant={tenant} at="/t/$tenant/approvals">
      <Outlet />
    </TenantShell>
  );
}
