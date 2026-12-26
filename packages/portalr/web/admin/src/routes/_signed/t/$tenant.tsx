import { administered } from "@portalr/client";
import { Account, ButtonLink, glyphs, NavGroup, NavLink, Plain, SideNav } from "@portalr/ui";
import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, notFound, Outlet } from "@tanstack/react-router";
import { allowedNow, anyPart, useAccess } from "../../../access";
import { Frame } from "../../../frame";
import { remember } from "../../../last";
import { anywhere, settingsPlaces } from "../../../settings";

/**
 * A tenant in admin, for its owners and admins: its areas, in admin's frame. Who may open it is
 * settled before any of its routes load, and opening it makes it admin's choice next time. Each
 * area shows only where grantr allows its reads, under what it is for: managing the tenant, or
 * watching what goes on in it (portalr ADR-0114).
 */
export const Route = createFileRoute("/_signed/t/$tenant")({
  head: ({ params, match }) => ({
    meta: [
      {
        title: match.context.title(
          match.status === "notFound" ? "Not a tenant you administer" : params.tenant,
        ),
      },
    ],
  }),
  beforeLoad: async ({ context, params }) => {
    const { queries, queryClient, user } = context;
    const memberships = await queryClient.ensureQueryData(queries.grantr.memberships(user));
    if (!administered(memberships).includes(params.tenant)) {
      throw notFound();
    }
    // What its rail shows: Access, where grantr allows one of its parts, and the other areas.
    await allowedNow(context, params.tenant);
  },
  // Entering it, or switching to another tenant on it, makes it the choice.
  onEnter: ({ params }) => remember(params.tenant),
  onStay: ({ params }) => remember(params.tenant),
  notFoundComponent: NotAdministered,
  component: Tenant,
});

/**
 * A tenant the reader doesn't administer, on a plain page. A page that isn't there, in a tenant
 * they do, is `$.tsx`'s, in the frame (portalr ADR-0068).
 */
function NotAdministered() {
  const { signed } = Route.useRouteContext();
  return (
    <Plain
      ui="admin"
      home={<Link to="/" />}
      title="Not a tenant you administer"
      account={<Account signed={signed} />}
    >
      <p>admin shows a tenant to its owners and admins alone.</p>
      <ButtonLink render={<Link to="/" />}>Choose another</ButtonLink>
    </Plain>
  );
}

function Tenant() {
  const { tenant } = Route.useParams();
  const { queries, user, signed } = Route.useRouteContext();
  const { data: memberships } = useSuspenseQuery(queries.grantr.memberships(user));
  // Whether they may see every tenant, for the switch alone: a tenant's admin needn't wait on it.
  const { data: every } = useQuery(queries.portalr.tenants(user));
  const { allowed } = useAccess(tenant);
  // A workspace's admin may narrow settings there without holding it on the tenant (issue 627): read
  // where, once a page has read the tenant's workspaces, without the rail reading them itself.
  const { data: workspaces = [] } = useQuery({
    ...queries.artifactr.workspaces(tenant),
    enabled: false,
  });
  const { data: places } = useQuery({
    ...settingsPlaces(queries, tenant, workspaces),
    enabled: !allowed.has("grantr:manage_settings") && workspaces.length > 0,
  });
  return (
    <Frame
      tenant={tenant}
      tenants={administered(memberships)}
      operator={every !== null && every !== undefined}
      signed={signed}
      nav={
        <SideNav label="Tenant">
          <NavLink
            icon={glyphs.house}
            render={<Link to="/t/$tenant" params={{ tenant }} activeOptions={{ exact: true }} />}
          >
            Home
          </NavLink>
          <NavGroup label="Manage">
            {anyPart(allowed) && (
              <NavLink
                icon={glyphs.keyRound}
                render={<Link to="/t/$tenant/access" params={{ tenant }} />}
              >
                Access
              </NavLink>
            )}
            {allowed.has("grantr:manage_integrations") && (
              <NavLink
                icon={glyphs.puzzle}
                render={<Link to="/t/$tenant/integrations" params={{ tenant }} />}
              >
                Integrations
              </NavLink>
            )}
            {(allowed.has("grantr:manage_settings") || (places && anywhere(places))) && (
              <NavLink
                icon={glyphs.slidersHorizontal}
                render={<Link to="/t/$tenant/settings" params={{ tenant }} />}
              >
                Settings
              </NavLink>
            )}
          </NavGroup>
          <NavGroup label="Watch">
            {allowed.has("reflexr:read_runs") && (
              <NavLink
                icon={glyphs.listChecks}
                render={<Link to="/t/$tenant/runs" params={{ tenant }} />}
              >
                Runs
              </NavLink>
            )}
            {allowed.has("portalr:read_telemetry") && (
              <NavLink
                icon={glyphs.thumbsUp}
                render={<Link to="/t/$tenant/feedback" params={{ tenant }} />}
              >
                Feedback
              </NavLink>
            )}
            {allowed.has("portalr:read_spend") && (
              <NavLink
                icon={glyphs.coins}
                render={<Link to="/t/$tenant/usage" params={{ tenant }} />}
              >
                Usage
              </NavLink>
            )}
            {allowed.has("portalr:read_telemetry") && (
              <NavLink
                icon={glyphs.usersRound}
                render={<Link to="/t/$tenant/adoption" params={{ tenant }} />}
              >
                Adoption
              </NavLink>
            )}
            {allowed.has("portalr:read_telemetry") && (
              <NavLink
                icon={glyphs.route}
                render={<Link to="/t/$tenant/traces" params={{ tenant }} />}
              >
                Traces
              </NavLink>
            )}
            {allowed.has("portalr:read_telemetry") && (
              <NavLink
                icon={glyphs.terminal}
                render={<Link to="/t/$tenant/logs" params={{ tenant }} />}
              >
                Logs
              </NavLink>
            )}
            {allowed.has("grantr:read_audit") && (
              <NavLink
                icon={glyphs.scrollText}
                render={<Link to="/t/$tenant/audit" params={{ tenant }} />}
              >
                Audit
              </NavLink>
            )}
          </NavGroup>
        </SideNav>
      }
    >
      <Outlet />
    </Frame>
  );
}
