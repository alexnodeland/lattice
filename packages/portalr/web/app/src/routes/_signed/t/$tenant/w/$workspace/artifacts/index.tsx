import {
  Ago,
  EmptyState,
  FileCard,
  FileCards,
  factsOf,
  glanceAt,
  PageHeader,
  RowLink,
  SegmentedFilter,
} from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { type ComponentProps, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type FileGroup, GROUPS, groupOf, iconOf } from "../../../../../../../file-kinds";
import { useFirstPages } from "../../../../../../../first-pages";
import { NATIVE } from "../../../../../../../native";
import { useNear } from "../../../../../../../near";
import { newestFirst } from "../../../../../../../order";
import { RENDERERS } from "../../../../../../../renderers";
import { kindWords } from "../../../../../../../thread-artifact";
import { listedOf, titleOf } from "../../../../../../../titles";
import { Uploader } from "../../../../../../../upload";
import { Connection, useStream, useWorkspace } from "../../../../../../../workspace";

/**
 * The workspace's files, as its log holds them, the most recently made or changed first: each a
 * card with a picture of what it holds (portalr ADR-0110). The URL carries the filter (`kind`), so
 * a view is kept on reload and can be shared; finding a file by its name is the search's.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/artifacts/")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Files · ${params.workspace}`) }],
  }),
  validateSearch: ({ kind }: Record<string, unknown>): { kind?: string } =>
    typeof kind === "string" ? { kind } : {},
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

/** How far below the window a file's first page is read: about a row of cards. */
const AHEAD = "200px";

/** A card that says, by its file's id, when it comes near the window and when it leaves. */
function NearCard({
  id,
  onNear,
  ...card
}: ComponentProps<typeof FileCard> & { id: string; onNear: (id: string, near: boolean) => void }) {
  const box = useRef<HTMLLIElement>(null);
  const { near } = useNear(box, AHEAD);
  useEffect(() => {
    onNear(id, near);
    return () => onNear(id, false);
  }, [id, near, onNear]);
  return <FileCard ref={box} {...card} />;
}

function Artifacts() {
  const { tenant, workspace } = Route.useParams();
  const { kind } = Route.useSearch();
  const context = Route.useRouteContext();
  const navigate = useNavigate();
  const snapshot = useWorkspace();
  const stream = useStream();
  // Titles are read from the artifacts' data, which the log doesn't carry; the loader has them.
  const { data: read } = useQuery(context.queries.artifactr.artifacts(tenant, workspace));
  const held = useMemo(
    () =>
      new Map(
        listedOf(read).map(({ id, kind, version, data }) => [
          id,
          {
            id,
            version,
            title: titleOf(kind, data),
            glance: glanceAt(kind, data, RENDERERS),
            paged: NATIVE.has(kind) && (factsOf(data).pages ?? 0) > 0,
          },
        ]),
      ),
    [read],
  );
  const [near, setNear] = useState<ReadonlySet<string>>(new Set());
  const onNear = useCallback(
    (id: string, now: boolean) =>
      setNear((held) =>
        held.has(id) === now
          ? held
          : new Set(now ? [...held, id] : [...held].filter((each) => each !== id)),
      ),
    [],
  );
  const all = Object.values(snapshot.state.artifacts)
    .filter((artifact) => !artifact.archived)
    // The most recently made or changed first, as threads are by their activity.
    .sort(newestFirst);
  const chosen = kind !== undefined && Object.hasOwn(GROUPS, kind) ? (kind as FileGroup) : "all";
  const listed = chosen === "all" ? all : all.filter((each) => groupOf(each.kind) === chosen);
  const pages = useFirstPages(
    context,
    tenant,
    workspace,
    // In the order they are shown.
    listed.flatMap(({ id }) => (near.has(id) ? (held.get(id) ?? []) : [])),
  );
  // Only the groups there are, and the one chosen, which may have lost its last file.
  const groups = (Object.keys(GROUPS) as FileGroup[])
    .map((group) => ({
      value: group,
      label: GROUPS[group],
      count: all.filter((each) => groupOf(each.kind) === group).length,
    }))
    .filter(({ value, count }) => count > 0 || value === chosen);
  return (
    <Uploader context={context} tenant={tenant} workspace={workspace}>
      {({ button, going, taken }) => (
        // As wide as the other collections (portalr ADR-0087).
        <div className="mx-auto flex w-full max-w-300 flex-col gap-6">
          <PageHeader title="Files" actions={button} />
          {going}
          {(groups.length > 1 || chosen !== "all") && (
            <SegmentedFilter<FileGroup | "all">
              label="Show"
              line
              value={chosen}
              onValueChange={(group) =>
                void navigate({
                  to: ".",
                  search: group === "all" ? {} : { kind: group },
                  replace: true,
                })
              }
              segments={[{ value: "all", label: "All", count: all.length }, ...groups]}
            />
          )}
          <Connection snapshot={snapshot} onReconnect={stream.connectNow} waiting="the workspace" />
          {snapshot.status === "live" && all.length === 0 && (
            <EmptyState title="No files yet">
              A file appears here when the agent makes one in a chat, when someone accepts a
              proposal that creates one, or when someone uploads one.
            </EmptyState>
          )}
          {snapshot.status === "live" && all.length > 0 && listed.length === 0 && (
            <EmptyState title="No file here">None of the files is of that kind.</EmptyState>
          )}
          {listed.length > 0 && (
            <FileCards label="Files">
              {listed.map((artifact) => {
                const row = held.get(artifact.id);
                const card = {
                  icon: iconOf(artifact.kind),
                  glance: row?.glance ?? null,
                  name: (
                    <RowLink
                      aria-describedby={`${artifact.id}-meta`}
                      className="after:rounded-(--card-radius)"
                      render={
                        <Link
                          to="/t/$tenant/w/$workspace/artifacts/$artifact"
                          params={{ tenant, workspace, artifact: artifact.id }}
                        />
                      }
                    >
                      {row?.title ?? <span className="font-mono">{artifact.id}</span>}
                    </RowLink>
                  ),
                  // Its kind, and when it was made or changed: its version and id are on its page.
                  meta: (
                    <span
                      id={`${artifact.id}-meta`}
                      className="flex flex-wrap justify-between gap-x-2"
                    >
                      {kindWords(artifact.kind)}
                      <span className="sr-only">, </span>
                      <Ago at={artifact.changedAt} />
                    </span>
                  ),
                };
                return row?.paged ? (
                  <NearCard
                    key={artifact.id}
                    id={artifact.id}
                    {...card}
                    page={near.has(artifact.id) ? pages.get(artifact.id) : null}
                    onNear={onNear}
                  />
                ) : (
                  <FileCard key={artifact.id} {...card} />
                );
              })}
            </FileCards>
          )}
          {taken}
        </div>
      )}
    </Uploader>
  );
}
