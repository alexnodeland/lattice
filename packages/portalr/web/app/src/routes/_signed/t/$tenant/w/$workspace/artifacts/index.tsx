import { Ago, EmptyState, PageHeader, Row, RowLink, Rows } from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { newestFirst } from "../../../../../../../order";
import { kindWords } from "../../../../../../../thread-artifact";
import { titlesOf } from "../../../../../../../titles";
import { Uploader } from "../../../../../../../upload";
import { Connection, useStream, useWorkspace } from "../../../../../../../workspace";

/** The workspace's artifacts, as its log holds them: each by kind, and its latest version. */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/artifacts/")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Files · ${params.workspace}`) }],
  }),
  // The titles are read before the page shows, so no id turns into a title as it opens. They are
  // only names: where they can't be read, the page shows ids, and reads them again on the page.
  // What the log later says changed an artifact makes them stale (`client`'s `stale`): the page
  // reads them again, and so does this, where another page, such as the search, read them before.
  // `ensureQueryData` would take those as they are.
  loader: async ({ context, params }) => {
    await context.queryClient
      .fetchQuery({
        ...context.queries.artifactr.artifacts(params.tenant, params.workspace),
        staleTime: Number.POSITIVE_INFINITY,
      })
      .catch(() => undefined);
  },
  component: Artifacts,
});

function Artifacts() {
  const { tenant, workspace } = Route.useParams();
  const context = Route.useRouteContext();
  const { queries } = context;
  const snapshot = useWorkspace();
  const stream = useStream();
  // Titles are read from the artifacts' data, which the log doesn't carry; the loader has them.
  const { data: read } = useQuery(queries.artifactr.artifacts(tenant, workspace));
  const titles = titlesOf(read);
  const listed = Object.values(snapshot.state.artifacts)
    .filter((artifact) => !artifact.archived)
    // The most recently made or changed first, as threads are by their activity.
    .sort(newestFirst);
  return (
    <>
      <PageHeader title="Files" />
      <Connection snapshot={snapshot} onReconnect={stream.reconnect} waiting="the workspace" />
      <Uploader context={context} tenant={tenant} workspace={workspace} />
      {snapshot.status === "live" && listed.length === 0 && (
        <EmptyState title="No files yet">
          A file appears here when the agent makes one in a chat, when someone accepts a proposal
          that creates one, or when someone uploads one.
        </EmptyState>
      )}
      {listed.length > 0 && (
        <Rows label="Files">
          {listed.map((artifact) => (
            <Row
              key={artifact.id}
              name={
                <RowLink
                  aria-describedby={`${artifact.id}-meta`}
                  render={
                    <Link
                      to="/t/$tenant/w/$workspace/artifacts/$artifact"
                      params={{ tenant, workspace, artifact: artifact.id }}
                    />
                  }
                >
                  {titles.has(artifact.id) ? (
                    titles.get(artifact.id)
                  ) : (
                    <span className="font-mono">{artifact.id}</span>
                  )}
                </RowLink>
              }
              meta={
                // Its kind, its version and when it was made: its id is on its page.
                <span id={`${artifact.id}-meta`}>
                  {kindWords(artifact.kind)} · version {artifact.version} ·{" "}
                  <Ago at={artifact.changedAt} />
                </span>
              }
            />
          ))}
        </Rows>
      )}
    </>
  );
}
