import { glyphs, IconButton, SideShell, Switcher } from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, Outlet, useMatchRoute, useNavigate } from "@tanstack/react-router";
import { AppAccount } from "../../../../../analytics";
import { SearchButton, SearchPalette } from "../../../../../search";
import { ChatsAtHand, NewChat, Places, Waiting } from "../../../../../side";
import { WorkspaceAddons, WorkspaceStreams } from "../../../../../workspace";

/**
 * A workspace: its streams, open while any of its places is, its integrations, read as it opens,
 * and its frame, ui's SideShell (portalr ADR-0105): the way between workspaces and tenants, its
 * search, its places, its chats and the account. Integrations that can't be read are their
 * defaults, never a failed page.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace")({
  head: ({ params, match }) => ({
    meta: [
      {
        title: match.context.title(`${params.workspace} · ${params.tenant}`),
      },
    ],
  }),
  loader: ({ context, params }) => {
    // Started, not waited on: the page opens on each integration's default while grantr answers.
    void context.queryClient.prefetchQuery(
      context.queries.grantr.enabledIntegrations(params.tenant, params.workspace),
    );
    return context.queryClient.ensureQueryData(context.queries.grantr.memberships(context.user));
  },
  component: Workspace,
});

function Workspace() {
  const { tenant, workspace } = Route.useParams();
  const { config, signed, queries, user } = Route.useRouteContext();
  const navigate = useNavigate();
  const { data: memberships } = useSuspenseQuery(queries.grantr.memberships(user));
  const { data: me } = useSuspenseQuery(queries.grantr.me(tenant));
  const tenants = [...new Set(memberships.map((membership) => membership.tenant))].sort();
  const params = { tenant, workspace };
  const matches = useMatchRoute();
  const home = matches({ to: "/t/$tenant/w/$workspace", params });
  // A chat is a task of its own: on a phone its foot is its composer, not the places, and its way
  // back to them is at its top.
  const chat = matches({ to: "/t/$tenant/w/$workspace/threads/$thread", params, fuzzy: true });
  const switcher = (
    <Switcher
      tenant={tenant}
      workspace={workspace}
      tenants={tenants.map((id) => ({ id }))}
      workspaces={[...me.workspaces].sort().map((id) => ({ id }))}
      onTenant={(id) => void navigate({ to: "/t/$tenant", params: { tenant: id } })}
      onWorkspace={(id) =>
        void navigate({ to: "/t/$tenant/w/$workspace", params: { tenant, workspace: id } })
      }
      every={<Link to="/t/$tenant" params={{ tenant }} />}
    />
  );
  return (
    <WorkspaceStreams
      key={`${tenant}/${workspace}`}
      surfaces={config.surfaces}
      signed={signed}
      tenant={tenant}
      workspace={workspace}
    >
      <SearchPalette tenant={tenant} workspace={workspace}>
        <SideShell
          switcher={switcher}
          search={<SearchButton />}
          start={
            <>
              <NewChat {...params} />
              <Waiting {...params} />
            </>
          }
          places={<Places {...params} />}
          lists={<ChatsAtHand {...params} />}
          account={<AppAccount />}
          bar={
            home
              ? { start: <AppAccount />, middle: switcher, end: <SearchButton docked /> }
              : chat
                ? {
                    start: (
                      <IconButton
                        label="All chats"
                        icon={glyphs.chevronLeft}
                        render={<Link to="/t/$tenant/w/$workspace/chats" params={params} />}
                      />
                    ),
                    end: (
                      <>
                        <Waiting {...params} />
                        <SearchButton docked />
                      </>
                    ),
                  }
                : null
          }
          tabs={chat ? null : <Places {...params} phone />}
        >
          <WorkspaceAddons queries={queries} tenant={tenant} workspace={workspace}>
            <Outlet />
          </WorkspaceAddons>
        </SideShell>
      </SearchPalette>
    </WorkspaceStreams>
  );
}
