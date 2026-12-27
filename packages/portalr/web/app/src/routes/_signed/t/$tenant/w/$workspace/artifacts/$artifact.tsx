import { allowedIn, keys, Refused, thumbs, useMe, workspaceOf } from "@portalr/client";
import { changes } from "@portalr/client/diff";
import {
  Ago,
  AppHostContext,
  ArtifactContent,
  BarTitle,
  ButtonLink,
  Card,
  FiredContext,
  FormHostContext,
  factsOf,
  fileSize,
  firedOf,
  NotFound as NotFoundPage,
  PageBar,
  ProposalCard,
  proposedOn,
  Revisions,
  SectionTitle,
  usePhone,
  useThumbItems,
} from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import { useAppHost } from "../../../../../../../app-host";
import { author } from "../../../../../../../author";
import { NativeFile, NativeProposal, TextChanges } from "../../../../../../../files";
import { useFormHost } from "../../../../../../../form-host";
import { KillSwitch } from "../../../../../../../kill-switch";
import { NATIVE, wordsChanged } from "../../../../../../../native";
import { RENDERERS } from "../../../../../../../renderers";
import { RuleProposal } from "../../../../../../../rule-proposal";
import { kindName, VERSIONS } from "../../../../../../../thread-artifact";
import { titleOf, untitled } from "../../../../../../../titles";
import { Connection, useStream, useWorkspace } from "../../../../../../../workspace";

/**
 * An artifact: its content, through its kind's renderer; its revisions, newest first, each with
 * who made it, when, and what it changed, readable (portalr ADR-0054); and the proposals open on
 * it. Its revisions are read over REST, again as the workspace's log moves past them.
 */
/** What a person may do on an artifact's page, beyond responding to its proposals. */
const ACTIONS = ["artifactr:give_feedback"] as const;

export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/artifacts/$artifact")({
  loader: async ({ context, params }) => {
    const { tenant, workspace, artifact } = params;
    await context.queryClient.ensureQueryData(
      allowedIn(context.queries, tenant, workspaceOf(workspace), ACTIONS),
    );
    try {
      const revisions = await context.queryClient.ensureQueryData(
        context.queries.artifactr.revisions(tenant, workspace, artifact),
      );
      if (revisions.length === 0) {
        throw notFound();
      }
    } catch (error) {
      if (error instanceof Refused && error.status === 404) {
        throw notFound();
      }
      throw error;
    }
  },
  head: ({ params, match }) => ({
    meta: [
      {
        // Not found, named as its heading is (portalr ADR-0068).
        title: match.context.title(
          `${match.status === "notFound" ? "File not found" : params.artifact} · ${params.workspace}`,
        ),
      },
    ],
  }),
  notFoundComponent: NotFound,
  component: Artifact,
});

function Artifact() {
  const { tenant, workspace, artifact: id } = Route.useParams();
  const context = Route.useRouteContext();
  const { queries, queryClient, user } = context;
  const me = useMe(queries, user, tenant);
  const checks = useMemo(
    () => allowedIn(queries, tenant, workspaceOf(workspace), ACTIONS),
    [queries, tenant, workspace],
  );
  const { data: allowed } = useSuspenseQuery(checks);
  const { data: revisions } = useSuspenseQuery(queries.artifactr.revisions(tenant, workspace, id));
  const stream = useStream();
  const snapshot = useWorkspace();
  const host = useFormHost({ queries, tenant, workspace, me, renderers: RENDERERS });
  const apps = useAppHost(context, tenant, workspace);
  const latest = useMemo(
    () =>
      revisions.reduce<(typeof revisions)[number] | undefined>(
        (newest, revision) => (newest && newest.version > revision.version ? newest : revision),
        undefined,
      ),
    [revisions],
  );
  // Each revision as the list names who made it: the reader as "You".
  const shown = useMemo(
    () =>
      revisions.map((revision) => ({
        version: revision.version,
        kind: revision.kind,
        data: revision.data,
        by: author(revision.actor, me),
        at: revision.at ?? null,
      })),
    [revisions, me],
  );
  const byVersion = useMemo(
    () => new Map(revisions.map((revision) => [revision.version, revision.data])),
    [revisions],
  );
  const logged = snapshot.state.artifacts[id]?.version;
  const read = latest?.version;
  useEffect(() => {
    if (logged !== undefined && read !== undefined && logged > read) {
      void queryClient.invalidateQueries({
        queryKey: keys.artifactr.revisions(tenant, workspace, id),
      });
    }
  }, [logged, read, queryClient, tenant, workspace, id]);
  const thumbItems = useThumbItems(
    thumbs(
      (snapshot.state.artifacts[id]?.feedback ?? []).filter((given) => given.version === read),
      me,
    ),
    allowed.has("artifactr:give_feedback") && read !== undefined
      ? (up, comment) =>
          stream.send({
            type: "give_feedback",
            feedback_type: "thumbs",
            target: { kind: "artifact", artifact_id: id, version: read },
            value: comment === null ? { up } : { up, comment },
          })
      : undefined,
  );
  // Where a native file's download goes: the row at the top, in reach however long the file is.
  const phone = usePhone();
  const [end, setEnd] = useState<HTMLElement | null>(null);
  if (latest === undefined) {
    return null; // the loader found it; it can't have no revisions
  }
  const title = titleOf(latest.kind, latest.data);
  const native = NATIVE.get(latest.kind);
  const open = Object.values(snapshot.state.proposals).filter(
    (proposal) => proposal.status === "open" && proposedOn(proposal) === id,
  );
  const content = (
    <ArtifactContent
      kind={latest.kind}
      data={untitled(latest.data, title)}
      shown={{ id, version: latest.version, archived: latest.archived }}
      renderers={RENDERERS}
    />
  );
  return (
    <section aria-labelledby="artifact" data-portalr-replay="block" className="flex flex-col gap-6">
      <PageBar
        end={
          <>
            {/* A phone's row is the title's: the versions are under the file there. */}
            {!phone && (
              // The page's own part, so the browser's own link: it isn't another place.
              <ButtonLink variant="ghost" size="sm" className="rounded-full" href={`#${VERSIONS}`}>
                Version {latest.version}
              </ButtonLink>
            )}
            <span ref={setEnd} className="contents" />
          </>
        }
      >
        {/* Its id is in its title's menu, to copy, not on the page (portalr ADR-0085). */}
        <BarTitle
          id="artifact"
          title={title ?? id}
          items={[
            { label: "Copy id", onSelect: () => void navigator.clipboard.writeText(id) },
            ...thumbItems.items,
          ]}
        />
      </PageBar>
      <div className="mx-auto flex w-full max-w-190 flex-col gap-6">
        {thumbItems.why}
        <p className="text-muted text-sm">
          {[kindName(latest.kind, latest.data), ...(native ? aboutFile(latest.data) : [])].join(
            " · ",
          )}
          {latest.at && (
            <>
              {" · "}
              <Ago at={latest.at} />
            </>
          )}
          {` · by ${author(latest.actor, me)}`}
          {latest.archived && " · archived"}
        </p>
        <Connection snapshot={snapshot} onReconnect={stream.connectNow} waiting="the workspace" />
        {open.length > 0 && (
          <section aria-labelledby="open" className="flex flex-col gap-3">
            <SectionTitle id="open">Open proposals</SectionTitle>
            {open.map((proposal) => {
              const onRespond = (decision: "accept" | "reject") =>
                stream.send({ type: "respond_to_proposal", proposal_id: proposal.id, decision });
              return native ? (
                <NativeProposal
                  key={proposal.id}
                  place={{ context, tenant, workspace, artifact: id }}
                  native={native}
                  me={me}
                  proposal={proposal}
                  onRespond={onRespond}
                />
              ) : (
                <ProposalCard key={proposal.id} proposal={proposal} onRespond={onRespond}>
                  <RuleProposal
                    proposal={proposal}
                    kind={latest.kind}
                    place={{ context, tenant, workspace }}
                  />
                </ProposalCard>
              );
            })}
          </section>
        )}
        <Card>
          {native ? (
            <section aria-label="The file">
              <NativeFile
                place={{ context, tenant, workspace, artifact: id }}
                native={native}
                me={me}
                header={end}
                told
                unserved={content}
              />
            </section>
          ) : (
            <FormHostContext value={host}>
              <AppHostContext value={apps}>
                {latest.kind === "app" && (
                  <KillSwitch queries={queries} tenant={tenant} workspace={workspace} />
                )}
                <FiredContext value={firedOf(Object.values(snapshot.state.proposals), id)}>
                  {content}
                </FiredContext>
              </AppHostContext>
            </FormHostContext>
          )}
        </Card>
        <section aria-labelledby={VERSIONS} className="flex flex-col gap-3">
          <SectionTitle id={VERSIONS}>Versions</SectionTitle>
          {/* An app's revision runs in its preview, one at a time, as the page's apps do. */}
          <AppHostContext value={apps}>
            <Revisions
              id={id}
              revisions={shown}
              renderers={RENDERERS}
              compare={changes}
              archived={latest.archived}
              more={(revision, before) => {
                const was = before === null ? undefined : byVersion.get(before);
                // A native file's words are compared apart, from the text the app read from each.
                return (
                  NATIVE.has(revision.kind) &&
                  before !== null &&
                  was !== undefined &&
                  wordsChanged(was, revision.data) && (
                    <TextChanges
                      queries={queries}
                      tenant={tenant}
                      workspace={workspace}
                      artifact={id}
                      versions={[before, revision.version]}
                    />
                  )
                );
              }}
            />
          </AppHostContext>
        </section>
      </div>
    </section>
  );
}

/** A native file's size and pages, from its manifest, where it says them. */
function aboutFile(data: Readonly<Record<string, unknown>>): string[] {
  const { size, pages } = factsOf(data);
  return [
    ...(size === null ? [] : [fileSize(size)]),
    ...(pages === null ? [] : [`${pages} ${pages === 1 ? "page" : "pages"}`]),
  ];
}

function NotFound() {
  const { tenant, workspace } = Route.useParams();
  return (
    <NotFoundPage
      title="File not found"
      action={
        <ButtonLink
          render={
            <Link
              to="/t/$tenant/w/$workspace/artifacts"
              params={{ tenant, workspace }}
              activeOptions={{ exact: true }}
            />
          }
        >
          All files
        </ButtonLink>
      }
    >
      There's no file here by that name, or it isn't one you can see.
    </NotFoundPage>
  );
}
