import { type Artifactr, useMe } from "@portalr/client";
import {
  ButtonLink,
  Disclosure,
  EmptyState,
  PageHeader,
  ProposalCard,
  proposedOn,
  Row,
  RowLink,
  Rows,
  TextLink,
} from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { NativeProposal } from "../../../../../../files";
import { NATIVE } from "../../../../../../native";
import { RuleProposal } from "../../../../../../rule-proposal";
import { titlesOf } from "../../../../../../titles";
import { Connection, useStream, useWorkspace } from "../../../../../../workspace";

/**
 * What waits for the reader in the workspace (portalr ADR-0105): the chats whose agent asks them
 * something or needs their go-ahead, then the open proposals, each with the file it would change,
 * a native file's with how it was made, whether it is outdated, and its pages and words beside the
 * head's (portalr ADR-0050); and, folded, those already answered.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/inbox")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Inbox · ${params.workspace}`) }],
  }),
  component: Inbox,
});

/** What a paused turn asks, in words. */
const asks = (run: Artifactr.Run) => {
  const approvals = run.requests.filter((request) => request.kind === "approval").length;
  const questions = run.requests.length - approvals;
  return [
    ...(approvals > 0
      ? [approvals === 1 ? "Needs your go-ahead" : `Needs your go-ahead ${approvals} times`]
      : []),
    ...(questions > 0
      ? [questions === 1 ? "Asks you a question" : `Asks you ${questions} questions`]
      : []),
  ].join(" · ");
};

function Inbox() {
  const { tenant, workspace } = Route.useParams();
  const context = Route.useRouteContext();
  const me = useMe(context.queries, context.user, tenant);
  const stream = useStream();
  // Each artifact's link is named by its title, as the artifacts' list names it, or its id.
  const { data: read } = useQuery(context.queries.artifactr.artifacts(tenant, workspace));
  const titles = titlesOf(read);
  const snapshot = useWorkspace();
  const { runs, threads, proposals } = snapshot.state;
  const asking = Object.values(runs)
    .filter((run) => run.status === "paused" && threads[run.threadId] !== undefined)
    .sort((a, b) => b.started - a.started);
  const open = Object.values(proposals).filter((proposal) => proposal.status === "open");
  const answered = Object.values(proposals).filter((proposal) => proposal.status !== "open");
  const card = (proposal: Artifactr.Proposal) => {
    const artifact = proposedOn(proposal);
    const native = artifact && NATIVE.get(snapshot.state.artifacts[artifact]?.kind ?? "");
    const onRespond = (decision: "accept" | "reject") =>
      stream.send({ type: "respond_to_proposal", proposal_id: proposal.id, decision });
    const link = artifact && (
      <TextLink
        variant="subtle"
        render={
          <Link
            to="/t/$tenant/w/$workspace/artifacts/$artifact"
            params={{ tenant, workspace, artifact }}
          />
        }
      >
        {titles.get(artifact) ?? <span className="font-mono">{artifact}</span>}
      </TextLink>
    );
    return artifact && native ? (
      <NativeProposal
        key={proposal.id}
        place={{ context, tenant, workspace, artifact }}
        native={native}
        me={me}
        proposal={proposal}
        onRespond={onRespond}
      >
        {link}
      </NativeProposal>
    ) : (
      <ProposalCard key={proposal.id} proposal={proposal} onRespond={onRespond}>
        {link}
        <RuleProposal
          proposal={proposal}
          kind={artifact ? snapshot.state.artifacts[artifact]?.kind : undefined}
          place={{ context, tenant, workspace }}
        />
      </ProposalCard>
    );
  };
  return (
    <div className="mx-auto flex w-full max-w-190 flex-col gap-6 lg:gap-8">
      <PageHeader
        title="Inbox"
        actions={
          <ButtonLink
            variant="ghost"
            render={<Link to="/t/$tenant/approvals" params={{ tenant }} />}
          >
            Approvals everywhere
          </ButtonLink>
        }
      />
      <Connection snapshot={snapshot} onReconnect={stream.reconnect} waiting="the workspace" />
      {snapshot.status === "live" && asking.length + open.length === 0 && (
        <EmptyState title="Nothing needs you">
          An agent's questions, what needs your go-ahead and the changes it proposes wait here.
        </EmptyState>
      )}
      {asking.length > 0 && (
        <Rows label="Chats that need you">
          {asking.map((run) => (
            <Row
              key={run.id}
              name={
                <RowLink
                  render={
                    <Link
                      to="/t/$tenant/w/$workspace/threads/$thread"
                      params={{ tenant, workspace, thread: run.threadId }}
                      // The chat opens at what it asks first.
                      hash={`request-${run.requests[0]?.tool_call_id}`}
                    />
                  }
                >
                  {threads[run.threadId]?.title || "Untitled"}
                </RowLink>
              }
              meta={asks(run)}
            />
          ))}
        </Rows>
      )}
      {open.length > 0 && <div className="flex flex-col gap-3">{open.map(card)}</div>}
      {answered.length > 0 && (
        <Disclosure summary={`Answered, ${answered.length}`}>
          <div className="flex flex-col gap-3">{answered.map(card)}</div>
        </Disclosure>
      )}
    </div>
  );
}
