import { glyphs, NavLink, PlaceTab, PlaceTabs, SideNav, SideShell, Switcher } from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import { Link, useNavigate, useRouteContext } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { AppAccount } from "./analytics";

const PLACES = [
  { to: "/t/$tenant", label: "Workspaces", icon: glyphs.building2 },
  { to: "/t/$tenant/approvals", label: "Approvals", icon: glyphs.listChecks },
] as const;

/**
 * The app's frame outside any workspace (portalr ADR-0105): the way between tenants and
 * workspaces, the tenant's own two places, and the account. `at` is the page it frames, which
 * another tenant opens too.
 */
export function TenantShell({
  tenant,
  at,
  children,
}: {
  tenant: string;
  at: (typeof PLACES)[number]["to"];
  children: ReactNode;
}) {
  const { queries, user } = useRouteContext({ from: "/_signed" });
  const navigate = useNavigate();
  const { data: memberships } = useSuspenseQuery(queries.grantr.memberships(user));
  const { data: me } = useSuspenseQuery(queries.grantr.me(tenant));
  const tenants = [...new Set(memberships.map((membership) => membership.tenant))].sort();
  const switcher = (
    <Switcher
      tenant={tenant}
      tenants={tenants.map((id) => ({ id }))}
      workspaces={[...me.workspaces].sort().map((id) => ({ id }))}
      onTenant={(id) => void navigate({ to: at, params: { tenant: id } })}
      onWorkspace={(id) =>
        void navigate({ to: "/t/$tenant/w/$workspace", params: { tenant, workspace: id } })
      }
    />
  );
  const places = (phone: boolean) => {
    const [Nav, Each] = phone ? [PlaceTabs, PlaceTab] : [SideNav, NavLink];
    return (
      <Nav label="Places">
        {PLACES.map(({ to, label, icon }) => (
          <Each
            key={to}
            icon={icon}
            render={<Link to={to} params={{ tenant }} activeOptions={{ exact: true }} />}
          >
            {label}
          </Each>
        ))}
      </Nav>
    );
  };
  return (
    <SideShell
      switcher={switcher}
      places={places(false)}
      account={<AppAccount />}
      bar={{ start: <AppAccount />, middle: switcher }}
      tabs={places(true)}
    >
      {children}
    </SideShell>
  );
}
