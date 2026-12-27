import { type Artifactr, keys, useMe } from "@portalr/client";
import {
  Alert,
  Disclosure,
  EmptyState,
  focusPageHeading,
  Heading,
  PageHeader,
  ProposalCard,
  proposedOn,
  Request,
  SectionTitle,
  TextLink,
} from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { ApprovalRows } from "../../../../../../approval-rows";
import { NativeProposal } from "../../../../../../files";
import { NATIVE } from "../../../../../../native";
import { RuleProposal } from "../../../../../../rule-proposal";
import { titlesOf } from "../../../../../../titles";
import { Connection, useStream, useWorkspace } from "../../../../../../workspace";

/**
 * What waits for the reader (portalr ADR-0105, ADR-0112), answered where it is listed: what the
 * agent of each chat asks them or needs their go-ahead for; the open proposals, each with the file
 * it would change, a native file's with how it was made, whether it is outdated, and its pages and
 * words beside the head's (portalr ADR-0050); the approvals they may give elsewhere, each a page
 * away; and, folded, the proposals already answered.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/inbox")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Inbox · ${params.workspace}`) }],
  }),
  component: Inbox,
});

/**
 * The approvals the reader may give that none of the chats here asks, as another workspace's, or a
 * call from outside a chat. One answered here isn't among them while the list is read again.
 */
function useOthers(tenant: string, asking: readonly Artifactr.Run[]) {
  const { queries, queryClient } = Route.useRouteContext();
  const read = useQuery(queries.grantr.approvals(tenant));
  const here = asking.flatMap((run) => run.requests.flatMap(({ approval }) => approval ?? []));
  const [asked, setAsked] = useState<readonly string[]>([]);
  if (here.some((id) => !asked.includes(id))) {
    setAsked([...new Set([...asked, ...here])]);
  }
  // One settled, wherever it was, or one more: what grantr lists has changed.
  const key = here.join();
  const was = useRef(key);
  useEffect(() => {
    if (was.current !== key) {
      was.current = key;
      void queryClient.invalidateQueries({ queryKey: keys.grantr.approvals(tenant) });
    }
  }, [key, queryClient, tenant]);
  return {
    others: (read.data ?? []).filter((approval) => !asked.includes(approval.id)),
    failed: read.isError,
  };
}

/** A chat that waits, and what for: two of its requests are answered one at a time. */
const asks = (run: Artifactr.Run) =>
  [run.id, ...run.requests.map((request) => request.tool_call_id)].join(" ");

/** What waits, as it is on the page: each takes the focus, though not by Tab. */
const waits = (page: HTMLElement | null) => [
  ...(page?.querySelectorAll<HTMLElement>("[data-waits]") ?? []),
];

const ITEM =
  "flex flex-col gap-2 rounded-(--card-radius) outline-offset-(--focus-offset) focus-visible:outline-(length:--focus-width) focus-visible:outline-focus";

/**
 * Where the focus goes once what held it was answered, and so left the page: to what else its chat
 * asks, to the next that waits, or to the page's heading when nothing does. To the item itself,
 * never to a button in it, so that Enter pressed twice doesn't answer what wasn't read.
 */
function useNext(waiting: readonly string[]) {
  const page = useRef<HTMLDivElement>(null);
  const held = useRef<{ readonly id: string; readonly at: number } | null>(null);
  const key = waiting.join("\n");
  useEffect(() => {
    const was = held.current;
    if (was === null || key.split("\n").includes(was.id)) {
      return;
    }
    held.current = null;
    if (document.activeElement !== document.body) {
      return;
    }
    const left = waits(page.current);
    const [chat] = was.id.split(" ");
    const next =
      left.find((item) => item.dataset.waits?.split(" ")[0] === chat) ??
      left[Math.min(was.at, left.length - 1)];
    if (next === undefined) {
      focusPageHeading();
    } else {
      next.focus();
    }
  }, [key]);
  useEffect(() => {
    const root = page.current;
    const holds = ({ target }: FocusEvent) => {
      const all = waits(root);
      const at = all.findIndex((item) => item.contains(target as Node));
      held.current = at < 0 ? null : { id: all[at]?.dataset.waits ?? "", at };
    };
    root?.addEventListener("focusin", holds);
    return () => root?.removeEventListener("focusin", holds);
  }, []);
  return page;
}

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
  const elsewhere = useOthers(tenant, asking);
  // Not before the log has caught up: until then an approval asked here would be among them.
  const others = snapshot.status === "live" ? elsewhere.others : [];
  const answered = Object.values(proposals).filter((proposal) => proposal.status !== "open");
  const page = useNext([...asking.map(asks), ...open.map(({ id }) => id)]);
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
    <div ref={page} className="mx-auto flex w-full max-w-190 flex-col gap-6 lg:gap-8">
      <PageHeader title="Inbox" />
      <Connection snapshot={snapshot} onReconnect={stream.connectNow} waiting="the workspace" />
      {snapshot.status === "live" && asking.length + open.length + others.length === 0 && (
        <EmptyState title="Nothing needs you">
          An agent's questions, what needs your go-ahead and the changes it proposes wait here.
        </EmptyState>
      )}
      {asking.length > 0 && (
        <ul aria-label="Chats that need you" className="flex flex-col gap-6">
          {asking.map((run) => (
            <li key={run.id} data-waits={asks(run)} tabIndex={-1} className={ITEM}>
              <Heading level={2} look="label" className="wrap-anywhere">
                <TextLink
                  variant="subtle"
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
                </TextLink>
              </Heading>
              {run.requests.map((request) => (
                <Request
                  key={request.tool_call_id}
                  request={request}
                  // The page is the reader's to read through: nothing in it takes the focus.
                  focus={false}
                  {...(request.approval != null && {
                    approval: (
                      <Link
                        to="/t/$tenant/approvals/$approval"
                        params={{ tenant, approval: request.approval }}
                      />
                    ),
                  })}
                  onAnswer={(answered) =>
                    stream.send({
                      type: "answer_deferred",
                      run_id: run.id,
                      tool_call_id: request.tool_call_id,
                      ...answered,
                    })
                  }
                />
              ))}
            </li>
          ))}
        </ul>
      )}
      {open.length > 0 && (
        <ul aria-label="Changes to accept or reject" className="flex flex-col gap-3">
          {open.map((proposal) => (
            <li key={proposal.id} data-waits={proposal.id} tabIndex={-1} className={ITEM}>
              {card(proposal)}
            </li>
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <section aria-labelledby="others" className="flex flex-col gap-3">
          <SectionTitle id="others">Other approvals</SectionTitle>
          <ApprovalRows label="Other approvals" tenant={tenant} approvals={others} />
        </section>
      )}
      {elsewhere.failed && (
        <Alert tone="error">
          Approvals from your other workspaces couldn't be read. Reload the page to try again.
        </Alert>
      )}
      {answered.length > 0 && (
        <Disclosure summary={`Answered, ${answered.length}`}>
          <div className="flex flex-col gap-3">{answered.map(card)}</div>
        </Disclosure>
      )}
    </div>
  );
}
