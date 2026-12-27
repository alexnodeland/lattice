import { ButtonLink, Composer, ComposerDock, glyphs, Icon, PageHeader } from "@portalr/ui";
import {
  createFileRoute,
  Link,
  redirect,
  useNavigate,
  useRouterState,
} from "@tanstack/react-router";
import { useEffect } from "react";
import { shownIn } from "../../../../../../shown";
import { useChats, waitingIn } from "../../../../../../side";
import { useStart } from "../../../../../../start";
import { Connection, useStream, useWorkspace } from "../../../../../../workspace";

/**
 * Home, where a workspace opens: a chat started from what is written, and beneath it the few ways
 * to carry on (portalr ADR-0105). The main chat takes its place when there is one (lattice
 * RFC-0020). A link kept from when the chats were listed here goes to their list, its filter kept.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/")({
  validateSearch: shownIn,
  beforeLoad: ({ params, search }) => {
    // Read again: here `search` holds what the address had, not only what this route makes of it.
    const kept = shownIn(search);
    if (kept.show) {
      throw redirect({ to: "/t/$tenant/w/$workspace/chats", params, search: kept, replace: true });
    }
  },
  component: Home,
});

function Home() {
  const params = Route.useParams();
  const { tenant, workspace } = params;
  const { user } = Route.useRouteContext();
  const snapshot = useWorkspace();
  const stream = useStream();
  const start = useStart(tenant, workspace);
  const [last] = useChats();
  // Asked for as a new chat ("#new"), the words take the focus, and the address is Home's own
  // again, so it can be asked for again.
  const navigate = useNavigate();
  const asked = useRouterState({ select: (state) => state.location.hash === "new" });
  useEffect(() => {
    if (asked) {
      document.querySelector<HTMLElement>("[data-composer-dock] textarea")?.focus();
      void navigate({ to: ".", hash: "", replace: true });
    }
  }, [asked, navigate]);
  return (
    // In the page's middle on a wide window; on a phone the words are at the foot, in reach.
    <div className="mx-auto flex w-full max-w-190 flex-1 flex-col justify-center gap-6 lg:pb-24">
      <div className="phone:my-auto">
        <PageHeader title="What should we work on?" centred />
      </div>
      <Connection snapshot={snapshot} onReconnect={stream.connectNow} waiting="the workspace" />
      {/* Shown whatever the connection's state, so words kept through its closing stay in view, to
          send once it is connected again or to copy; disabled until it is live. */}
      <ComposerDock>
        <Composer
          disabled={snapshot.status !== "live"}
          onSend={start}
          placeholder="Ask for anything"
          keep
          key={`${tenant}/${workspace}`}
          draft={`${tenant}/${user}/${workspace}`}
        />
      </ComposerDock>
      <ul aria-label="Carry on" className="flex flex-wrap justify-center gap-2 phone:hidden">
        {last && (
          <li className="min-w-0">
            <ButtonLink
              variant="secondary"
              size="sm"
              className="max-w-full"
              render={
                <Link
                  to="/t/$tenant/w/$workspace/threads/$thread"
                  params={{ ...params, thread: last.id }}
                />
              }
            >
              <Icon icon={glyphs.messageSquare} />
              <span className="truncate">Carry on with {last.title || "Untitled"}</span>
            </ButtonLink>
          </li>
        )}
        {waitingIn(snapshot.state) > 0 && (
          <li>
            <ButtonLink
              variant="secondary"
              size="sm"
              render={<Link to="/t/$tenant/w/$workspace/inbox" params={params} />}
            >
              <Icon icon={glyphs.inbox} />
              See what needs you
            </ButtonLink>
          </li>
        )}
        {Object.keys(snapshot.state.artifacts).length > 0 && (
          <li>
            <ButtonLink
              variant="secondary"
              size="sm"
              render={<Link to="/t/$tenant/w/$workspace/artifacts" params={params} />}
            >
              <Icon icon={glyphs.files} />
              Open a file
            </ButtonLink>
          </li>
        )}
      </ul>
    </div>
  );
}
