import {
  type Artifactr,
  type ArtifactrV1,
  allowedIn,
  TURN_REQUESTS,
  thumbs,
  useMe,
  usePeople,
} from "@portalr/client";
import {
  Alert,
  ASK_FORM,
  ASK_USER,
  askedOf,
  type Beside,
  Button,
  ButtonLink,
  Composer,
  ComposerDock,
  firedOf,
  Message,
  Messages,
  ModeSwitch,
  moveDraft,
  NotFound as NotFoundPage,
  PageHeader,
  ProposalCard,
  ProposalLine,
  prefetchStreaming,
  proposalTitle,
  proposedOn,
  Questions,
  Request,
  Revealing,
  RunFailed,
  RunLimited,
  RunSteps,
  RunStrip,
  reachWaiting,
  rendererFor,
  StatusBadge,
  Streaming,
  ThumbBar,
  Tray,
  useLoaded,
  useStoredSetting,
  type Waiting,
} from "@portalr/ui";
import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useRouterState } from "@tanstack/react-router";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { author, unnamedPeople } from "../../../../../../../author";
import { CHAT_ACTIONS, prefetchAccess, threadOf } from "../../../../../../../chat-access";
import { chatCommands } from "../../../../../../../chat-commands";
import { useChatModel } from "../../../../../../../chat-model";
import { AnsweredBy, ChatOptions, loadSize, type Showing } from "../../../../../../../chat-options";
import { standing, useChatSize, useCompacting } from "../../../../../../../chat-standing";
import { ChatTop } from "../../../../../../../chat-top";
import { CompactedLine } from "../../../../../../../compacted";
import { NativeProposal } from "../../../../../../../files";
import { NATIVE } from "../../../../../../../native";
import type { SetsLimit } from "../../../../../../../on-demand/chat-size";
import type { Refusal } from "../../../../../../../on-demand/full-chat";
import type { ChangesSummary } from "../../../../../../../on-demand/summary-changes";
import { fullOf, loadFull, usePosting } from "../../../../../../../posting";
import { RENDERERS } from "../../../../../../../renderers";
import { RuleProposal } from "../../../../../../../rule-proposal";
import { opensSearch, SearchChat, useChatSearch } from "../../../../../../../search-chat";
import { markSeen } from "../../../../../../../seen";
import { ThreadArtifact } from "../../../../../../../thread-artifact";
import {
  type Asking,
  GO_ON,
  goOnOf,
  RETRY_TAKEN,
  retryOf,
  threadLog,
} from "../../../../../../../thread-log";
import { Uploader } from "../../../../../../../upload";
import { Connection, useStream, useWorkspace } from "../../../../../../../workspace";

/** From this width a chat has a pane beside it, for one of its files (portalr ADR-0109). */
const SPLIT = "(min-width: 1100px)";
const splitChanges = (changed: () => void) => {
  const query = matchMedia(SPLIT);
  query.addEventListener("change", changed);
  return () => query.removeEventListener("change", changed);
};

/** Whether the person closed the pane, in this browser, as the side panel stays folded. */
const PANE = {
  key: "portalr:file-pane",
  parse: (stored: string | null) => stored !== "closed",
  serialise: (open: boolean) => (open ? null : "closed"),
  apply: () => undefined,
};

/**
 * A thread's chat: its messages, its runs as they go, its proposals, and a message to post where
 * grantr allows; and its menu, to restrict and share it, for those who may (portalr ADR-0022).
 * What grantr allows is asked again on focus, on a reconnect, and when a post is refused, so a
 * thread restricted while it's open says so.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/threads/$thread")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Chat · ${params.workspace}`) }],
  }),
  loader: async ({ context, params }) => {
    const { tenant, workspace, thread } = params;
    const { queries, queryClient } = context;
    const checks = allowedIn(queries, tenant, threadOf(workspace, thread), CHAT_ACTIONS);
    const allowed = checks.select(await queryClient.ensureQueryData(checks));
    await prefetchAccess(context, tenant, workspace, allowed);
  },
  component: Chat,
});

function Chat() {
  const { tenant, workspace, thread: id } = Route.useParams();
  const context = Route.useRouteContext();
  const { queries, queryClient, user, config } = context;
  const me = useMe(queries, user, tenant);
  const checks = useMemo(
    () => allowedIn(queries, tenant, threadOf(workspace, id), CHAT_ACTIONS),
    [queries, tenant, workspace, id],
  );
  const { data: allowed } = useSuspenseQuery(checks);
  const stream = useStream();
  const snapshot = useWorkspace();
  // Ask grantr again on a reconnect: access may have changed while the connection was down.
  const wasLive = useRef(false);
  useEffect(() => {
    if (snapshot.status === "live") {
      if (wasLive.current) {
        void queryClient.invalidateQueries({ queryKey: checks.queryKey });
      }
      wasLive.current = true;
    }
  }, [snapshot.status, queryClient, checks.queryKey]);
  const { threads, runs, proposals, artifacts } = snapshot.state;
  const thread = threads[id];
  const { posting, post, known } = usePosting(id);
  // The chat's page as the one a message was sent from: its composer is there to take its words
  // back, and to say why, where it was refused.
  const here = useRef<object | null>(null);
  useEffect(() => {
    here.current = {};
    return () => {
      here.current = null;
    };
  }, [id]);
  const wide = useSyncExternalStore(splitChanges, () => matchMedia(SPLIT).matches);
  const [paneOpen, setPaneOpen] = useStoredSetting(PANE);
  // The file someone put in the pane, and in which chat: another chat starts at its latest.
  const [put, setPut] = useState({ thread: "", artifact: "" });
  const paneButton = useRef<HTMLButtonElement>(null);
  // Files dropped on the composer, for the uploader it holds (portalr ADR-0080).
  const [dropped, setDropped] = useState<FileList | null>(null);
  // The model the next message names, or null for the default (portalr ADR-0086): the models are
  // read the first time the composer takes the focus, never as the page loads.
  const [focused, setFocused] = useState(false);
  const composer = useRef<HTMLDivElement>(null);
  // After every render, not once: the composer is drawn only once the thread is, and may go.
  useEffect(() => {
    const box = composer.current;
    if (focused || box === null) {
      return;
    }
    const heard = () => setFocused(true);
    box.addEventListener("focusin", heard);
    return () => box.removeEventListener("focusin", heard);
  });
  const place = { api: context.api, tenant, workspace };
  const chosen = useChatModel(place, id, focused);
  const { model } = chosen;
  // The chat's size, read then too, and as a turn ends: what is near is said before it happens.
  const size = useChatSize(place, id, model, {
    wanted: focused,
    rested: Object.values(runs).filter((run) => run.threadId === id && run.status !== "running")
      .length,
    resized: thread?.resized ?? 0,
  });
  const stands = size.read && standing(size.read);
  // What the box's options show, if they are open: opened from their button, or by a command, and
  // for the thread they were opened in alone.
  const [shown, setShown] = useState<{ readonly thread: string; readonly what: Showing } | null>(
    null,
  );
  /** Something that shows the size or the models was opened, by a press that may focus nothing. */
  const look = () => {
    setFocused(true);
    size.again();
  };
  const { compacting, compact, forget } = useCompacting(id, (note) =>
    stream.send({ type: "compact_thread", thread_id: id, ...(note !== "" && { note }) }),
  );
  // Searching what was said in the chat, where the reader may read its history (portalr ADR-0120).
  const searching = useChatSearch(id);
  const mayRead = allowed.has("artifactr:read_history");
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (mayRead && opensSearch(event)) {
        event.preventDefault();
        searching.show();
      }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  });
  const near = compacting !== null || (stands !== undefined && stands.near !== null);
  const sizing = useLoaded(loadSize, near).module;
  const toWords = () => composer.current?.querySelector("textarea")?.focus();
  // The last message this chat was too full for, until one is taken (portalr ADR-0101): said of
  // the thread, and the model, that it was sent to.
  const [full, setFull] = useState<{
    readonly thread: string;
    readonly model: string | null;
    readonly content: string;
    readonly refusal: Refusal;
    /** The thread's `resized` as it was refused: past it, the refusal may no longer hold. */
    readonly resized: number;
    /** Which refusal it is: each is a card of its own. */
    readonly nth: number;
    readonly card: Awaited<ReturnType<typeof loadFull>>;
  } | null>(null);
  // The people who posted without a name of their own, named when drawn: the stream's state
  // holds the actors as the server sent them, never an email.
  const names = usePeople(
    queries,
    config.people,
    tenant,
    unnamedPeople(
      [
        ...(thread?.messages ?? []),
        ...Object.values(runs).flatMap((run) =>
          run.threadId === id
            ? [...run.answered, ...run.questions.flatMap(({ answer }) => answer ?? [])]
            : [],
        ),
      ],
      me,
    ),
  );
  // The requests already waiting when this thread is first shown live: they don't take the focus,
  // which starts at the page's heading; one that arrives while the page is open does (portalr
  // ADR-0068). Kept with the thread's id, so another thread's page starts afresh.
  const [atLoad, setAtLoad] = useState<{
    id: string;
    waiting: ReadonlySet<string>;
    /** The log's position as the thread was shown live: what ends after it happened here. */
    seq: number;
  } | null>(null);
  useEffect(() => {
    if (snapshot.status === "live" && atLoad?.id !== id) {
      setAtLoad({
        id,
        seq: snapshot.seq,
        waiting: new Set(
          Object.values(runs)
            .filter((run) => run.threadId === id)
            .flatMap((run) => run.requests.map((request) => request.tool_call_id)),
        ),
      });
    }
  }, [snapshot.status, runs, id, atLoad]);
  // What a turn shows as it streams is loaded ahead of the first (portalr ADR-0083).
  useEffect(() => prefetchStreaming(), []);
  // The thread before a turn, as sent to the model, for its token estimate (portalr ADR-0083):
  // the characters of the messages before the turn's start, summed as the strip is drawn.
  const sentBefore = (started: number) =>
    (thread?.messages ?? []).reduce(
      (chars, message) => (message.seq < started ? chars + message.content.length : chars),
      0,
    );
  // How far this browser has read the thread: where it is active at, once shown live (portalr
  // ADR-0080), for the list's mark of what has moved since.
  const readTo = thread?.active;
  useEffect(() => {
    if (snapshot.status !== "live" || readTo === undefined) {
      return;
    }
    // A tab out of sight hasn't been read: marked as it comes into view.
    const mark = () => {
      if (document.visibilityState === "visible") {
        markSeen(tenant, workspace, id, readTo);
      }
    };
    mark();
    document.addEventListener("visibilitychange", mark);
    return () => document.removeEventListener("visibilitychange", mark);
  }, [snapshot.status, tenant, workspace, id, readTo]);
  // Opened at a request, as from Needs you (portalr ADR-0080): once the thread is shown live, the
  // page goes to it, as Go to the question does.
  const hash = useRouterState({ select: (state) => state.location.hash });
  useEffect(() => {
    if (atLoad?.id === id && hash.startsWith("request-")) {
      toRequest(hash.slice("request-".length));
    }
  }, [atLoad, id, hash]);
  if (thread === undefined) {
    return snapshot.status === "live" ? (
      <NotFoundPage
        title="Chat not found"
        action={
          <ButtonLink
            render={<Link to="/t/$tenant/w/$workspace/chats" params={{ tenant, workspace }} />}
          >
            All chats
          </ButtonLink>
        }
      >
        There's no chat here by that name, or it isn't one you can see.
      </NotFoundPage>
    ) : (
      <Connection snapshot={snapshot} onReconnect={stream.connectNow} waiting="the chat" />
    );
  }
  if (!allowed.has("artifactr:read_threads")) {
    return (
      <>
        <PageHeader title={thread.title || "Untitled"} />
        <Alert tone="error">This isn't available to you any more.</Alert>
      </>
    );
  }
  const active = Object.values(runs).filter(
    (run) => run.threadId === id && (run.status === "running" || run.status === "paused"),
  );
  const proposed = Object.values(proposals).filter((proposal) => proposal.threadId === id);
  // Those open wait in the tray; those decided are lines of the thread (portalr ADR-0092).
  const open = proposed.filter((proposal) => proposal.status === "open");
  /** The thread's open proposals that would change an artifact: the first, to review in order. */
  const waitingOn = (artifact: string) => {
    const here = open.filter((proposal) => proposedOn(proposal) === artifact);
    return here[0] ? { first: here[0].id, count: here.length } : null;
  };
  // The artifacts made here whose kind the thread shows, each once, where it was made.
  const inline = Object.values(artifacts).filter(
    (artifact) => artifact.threadId === id && rendererFor(artifact.kind, RENDERERS).inline,
  );
  const approvals = active.flatMap((run) =>
    run.requests.flatMap((request) => (request.kind === "approval" ? [{ run, request }] : [])),
  );

  const give = (message: Artifactr.Message) => (up: boolean, comment: string | null) =>
    stream.send({
      type: "give_feedback",
      feedback_type: "thumbs",
      target: { kind: "message", thread_id: id, message_id: message.id, run_id: message.runId },
      value: comment === null ? { up } : { up, comment },
    });
  const answer =
    (run: Artifactr.Run, request: ArtifactrV1.DeferredRequest) =>
    (answered: Omit<ArtifactrV1.AnswerDeferred, "type" | "run_id" | "tool_call_id">) =>
      stream.send({
        type: "answer_deferred",
        run_id: run.id,
        tool_call_id: request.tool_call_id,
        ...answered,
      });
  /** Post a message, under `messageId` where it has one already: a retry's, or one unsent. */
  const send = async (content: string, messageId?: string) => {
    // Sending something is moving on from the search: its way back isn't offered any more.
    searching.dismiss();
    const page = here.current;
    const sent = await post(
      content,
      (message_id, commandId) =>
        stream.send(
          {
            type: "post_message",
            thread_id: id,
            content,
            message_id,
            ...(model !== null && { model }),
          },
          commandId,
        ),
      messageId,
      () => page !== null && here.current === page,
    );
    if (sent.outcome === "refused") {
      // Refused, perhaps since they may no longer post or read it: ask grantr again.
      void queryClient.invalidateQueries({ queryKey: checks.queryKey });
    }
    const refusal = fullOf(sent);
    if (refusal !== null) {
      // Not loaded, as offline, the composer says it in a sentence of its own.
      const card = await loadFull().catch(() => null);
      if (card !== null) {
        const { resized } = thread;
        setFull((was) => ({
          ...{ thread: id, model, content, refusal, resized, card },
          nth: (was?.nth ?? 0) + 1,
        }));
        return { ...sent, said: true };
      }
    } else if (sent.outcome === "done") {
      setFull(null);
      forget();
    }
    return sent;
  };
  const log = threadLog(
    thread,
    runs,
    inline,
    artifacts,
    proposed.filter((proposal) => proposal.status !== "open"),
  );
  // Wide, one of the files drawn in the chat is read in a pane beside it (portalr ADR-0109): the one
  // put there, or else the latest. From the log, so what the pane holds is always drawn.
  const drawn = log.flatMap((entry) =>
    entry.kind === "artifact" && !entry.superseded ? [entry.artifact] : [],
  );
  const latest = drawn.at(-1);
  const given = drawn.find((each) => put.thread === id && each.id === put.artifact) ?? latest;
  const beside = wide && paneOpen ? given : undefined;
  /** The pane as one of the chat's files has it, where there is room for one. */
  const besideFor = (artifact: string): Beside | undefined => {
    const keep = () => setPut({ thread: id, artifact });
    return wide
      ? {
          shown: beside?.id === artifact,
          onShow: () => {
            keep();
            setPaneOpen(true);
          },
          onWrite: keep,
          onClose: () => {
            setPaneOpen(false);
            paneButton.current?.focus();
          },
        }
      : undefined;
  };
  // The thread's latest turn, if it failed, can be tried again by whoever may post.
  const retry = allowed.has("artifactr:post_message") ? retryOf(thread, runs, me) : null;
  // The latest turn, if it reached its limit of requests, can be gone on with by whoever may post.
  const goOn = allowed.has("artifactr:post_message") ? goOnOf(thread, runs) : null;
  const latestRequest = active.flatMap((run) => run.requests).at(-1);
  const arrived =
    latestRequest !== undefined &&
    atLoad?.id === id &&
    !atLoad.waiting.has(latestRequest.tool_call_id);
  const toQuestion = () => toRequest(latestRequest?.tool_call_id);
  // Whether the agent asks first, set where the reader may.
  const setMode = allowed.has("artifactr:set_thread_mode")
    ? (mode: Artifactr.Thread["mode"]) =>
        stream.send({ type: "set_thread_mode", thread_id: id, mode })
    : undefined;

  const compacts = allowed.has("artifactr:compact_thread") ? compact : undefined;
  const onLimit = allowed.has("artifactr:set_thread_setting")
    ? (command: SetsLimit) => stream.send({ ...command, thread_id: id })
    : undefined;
  const changes = allowed.has("artifactr:compact_thread")
    ? (command: ChangesSummary) => stream.send({ ...command, thread_id: id })
    : undefined;
  const show = (next: Showing | null) => {
    setShown(next && { thread: id, what: next });
    if (next) {
      look();
    }
  };
  const canPost = snapshot.status !== "closed" && allowed.has("artifactr:post_message");
  // A turn's strip, while it works or waits on a question: while it works, above the composer,
  // where the reader writes and stops it (portalr ADR-0087); while it waits, above what it asks,
  // which a phone's thumb bar answers. An approval waits in its own card, which says so: no strip
  // above it too (ADR-0085).
  const strip = (run: Artifactr.Run) =>
    (run.status === "running" || run.requests.some((request) => request.kind !== "approval")) && (
      <RunStrip
        key={run.id}
        run={run}
        history={sentBefore(run.started)}
        {...(run.status === "running" &&
          allowed.has("artifactr:stop_run") && {
            onStop: () => stream.send({ type: "stop_run", run_id: run.id }),
          })}
        // The way to what is asked, a question up the log or a form, which may be long; an
        // approval sits short under the strip, and needs none (portalr ADR-0085).
        {...(run.requests.some((request) => request.kind !== "approval") && {
          onQuestion: toQuestion,
        })}
      />
    );
  const asked = (
    run: Artifactr.Run,
    request: ArtifactrV1.DeferredRequest,
    by: string | undefined,
  ) => (
    <div
      key={request.tool_call_id}
      id={`request-${request.tool_call_id}`}
      tabIndex={-1}
      // An approval waiting holds the window's foot, over what is above it, with the composer's
      // dock in the flow under it, so Deny and Approve are never off screen or covered (ADR-0087).
      className={
        request.kind === "approval"
          ? "as-afloat sticky bottom-0 z-10 rounded-(--card-radius) outline-none"
          : "outline-none"
      }
    >
      <Request
        request={request}
        {...(by !== undefined && { answeredBy: by })}
        // A call lattice's enforcer deferred links to its approval's page, which says who may
        // answer it (portalr ADR-0095).
        {...(request.approval != null && {
          approval: (
            <Link
              to="/t/$tenant/approvals/$approval"
              params={{ tenant, approval: request.approval }}
            />
          ),
        })}
        // The newest request waiting takes the focus if it arrived while the page was
        // open, never one already answered, nor one waiting when the page was shown.
        focus={request === latestRequest && arrived}
        onAnswer={answer(run, request)}
      />
    </div>
  );
  /** Whether a question's run waits on it. */
  const waitsFor = ({ run, question }: Asking) =>
    run.status === "paused" && question.answer === null;
  const questions = (entry: Asking) => {
    const { request, answer: given } = entry.question;
    return (
      <Questions
        request={request}
        answer={given?.value ?? null}
        answeredBy={given ? author(given.actor, me, names) : null}
        focus={request === latestRequest && arrived}
        onAnswer={(value) => answer(entry.run, request)({ answer: value })}
      />
    );
  };
  // What waits for the reader, as one tray above the composer: the questions asked, the forms
  // to fill in, and the proposals to review (portalr ADR-0092).
  const waiting: Waiting[] = [
    ...log.flatMap((entry): Waiting[] =>
      entry.kind === "question" && waitsFor(entry)
        ? [
            {
              label: askedOf(entry.question.request),
              children: (
                <div
                  key={entry.question.request.tool_call_id}
                  id={`request-${entry.question.request.tool_call_id}`}
                  tabIndex={-1}
                  className="outline-none"
                >
                  {questions(entry)}
                </div>
              ),
            },
          ]
        : [],
    ),
    ...active.flatMap((run) =>
      run.requests
        .filter((request) => request.kind !== "approval" && request.tool_name !== ASK_USER)
        .map((request) => ({ label: askedOf(request), children: asked(run, request, undefined) })),
    ),
    ...open.map((proposal) => {
      const artifact = proposedOn(proposal);
      const kind = artifact === null ? undefined : artifacts[artifact]?.kind;
      const native = NATIVE.get(kind ?? "");
      const card = {
        key: proposal.id,
        // Where a file created blank links to the change that fills it.
        id: `proposal-${proposal.id}`,
        proposal,
        onRespond: (decision: "accept" | "reject") =>
          stream.send({ type: "respond_to_proposal", proposal_id: proposal.id, decision }),
      };
      return {
        label: proposalTitle(proposal),
        // A native file's says what it does and compares it with the head (portalr ADR-0050).
        children:
          artifact !== null && native ? (
            <NativeProposal
              {...card}
              place={{ context, tenant, workspace, artifact }}
              native={native}
              me={me}
            />
          ) : (
            <ProposalCard {...card}>
              <RuleProposal
                proposal={proposal}
                kind={kind}
                place={{ context, tenant, workspace }}
              />
            </ProposalCard>
          ),
      };
    }),
  ];
  return (
    <section
      aria-labelledby="thread"
      data-portalr-replay="block"
      // The composer at the window's foot, under however few messages (portalr ADR-0087).
      className={`flex min-w-0 flex-1 flex-col gap-6 ${beside ? "as-beside-pane" : ""}`}
    >
      <ChatTop
        key={id}
        id="thread"
        title={thread.title || "Untitled"}
        tenant={tenant}
        workspace={workspace}
        thread={id}
        allowed={allowed}
        rename={
          allowed.has("artifactr:post_message")
            ? {
                name: thread.title,
                standIn: thread.standIn,
                send: (title) => stream.send({ type: "rename_thread", thread_id: id, title }),
              }
            : undefined
        }
        search={mayRead ? () => searching.show() : undefined}
        file={latest}
        pane={
          wide
            ? {
                open: beside !== undefined,
                onToggle: () => setPaneOpen(!paneOpen),
                ref: paneButton,
              }
            : undefined
        }
      />
      <div className="mx-auto flex w-full max-w-190 flex-1 flex-col gap-6">
        <Connection snapshot={snapshot} onReconnect={stream.connectNow} waiting="the chat" />
        {(mayRead || searching.open) && (
          <SearchChat
            search={searching}
            tenant={tenant}
            workspace={workspace}
            thread={id}
            log={log}
            compacting={compacting}
            allowed={mayRead}
            onDenied={() => void queryClient.invalidateQueries({ queryKey: checks.queryKey })}
          />
        )}
        <Revealing value={searching.visit}>
          <Messages>
            {log.map((entry) => {
              switch (entry.kind) {
                case "message":
                  return (
                    <Message
                      key={entry.message.id}
                      message={entry.message}
                      author={author(entry.message.actor, me, names)}
                      mine={entry.message.actor.kind === "user" && entry.message.actor.id === me}
                      thumbs={thumbs(entry.message.feedback, me)}
                      {...(entry.message.runId !== null && { onThumbs: give(entry.message) })}
                    />
                  );
                case "tools":
                  return (
                    <RunSteps
                      key={entry.tools[0]?.[0]}
                      tools={entry.tools}
                      running={entry.run.status === "running"}
                    />
                  );
                case "question":
                  // One that waits is in the tray, until it is answered.
                  return waitsFor(entry) ? null : (
                    <li
                      key={entry.question.request.tool_call_id}
                      id={`request-${entry.question.request.tool_call_id}`}
                      tabIndex={-1}
                      className="outline-none"
                    >
                      {questions(entry)}
                    </li>
                  );
                case "compacted":
                  return (
                    <CompactedLine
                      key={`compacted-${entry.seq}`}
                      compacted={entry}
                      {...{ context, me, tenant, workspace, thread: id }}
                      onChange={changes}
                      mayStop={onLimit !== undefined}
                    />
                  );
                case "proposal":
                  return <ProposalLine key={entry.proposal.id} proposal={entry.proposal} />;
                case "artifact":
                  return (
                    <ThreadArtifact
                      // The one that is live is the same card as it moves down to an update, so
                      // beside the chat, or in full view, it stays there, and the focus with it.
                      key={entry.superseded ? `was:${entry.seq}` : `art:${entry.artifact.id}`}
                      context={context}
                      me={me}
                      tenant={tenant}
                      workspace={workspace}
                      artifact={entry.artifact}
                      fired={firedOf(Object.values(proposals), entry.artifact.id)}
                      waiting={waitingOn(entry.artifact.id)}
                      {...(entry.superseded
                        ? { superseded: entry.superseded }
                        : { beside: besideFor(entry.artifact.id) })}
                    />
                  );
                case "partial":
                  return [
                    (entry.run.text !== "" || entry.run.live.thinking !== "") && (
                      <Streaming
                        key={`${entry.run.id}-partial`}
                        text={entry.run.text}
                        live={entry.run.live}
                        ended={entry.run.status}
                        author="Assistant"
                      />
                    ),
                    // A line of the log, which announces it: the one end nothing else says, as the
                    // status mark and word the Runs page shows (portalr ADR-0085).
                    entry.run.status === "stopped" && entry.run.reason !== TURN_REQUESTS && (
                      <li key={`${entry.run.id}-stopped`} className="self-start">
                        <StatusBadge tone="stopped">Stopped</StatusBadge>
                      </li>
                    ),
                    // A turn that reached its limit kept its work, and says so, in its own words.
                    entry.run.status === "stopped" && entry.run.reason === TURN_REQUESTS && (
                      <RunLimited
                        key={`${entry.run.id}-limited`}
                        limit={entry.run.limit}
                        {...(goOn?.run === entry.run.id && { onGoOn: () => send(GO_ON, goOn.id) })}
                      />
                    ),
                  ];
                case "failed":
                  return (
                    <RunFailed
                      key={entry.run.id}
                      reason={entry.run.reason}
                      // What it failed with, which may name the reader's own words, is its author's.
                      error={entry.run.actsFor === me ? entry.run.error : null}
                      // One that failed while the page was open is announced, whoever started it.
                      live={(atLoad?.id === id && (entry.run.ended ?? 0) > atLoad.seq) || undefined}
                      {...(retry?.run === entry.run.id &&
                        (retry.id === null
                          ? { retryRefused: RETRY_TAKEN }
                          : { onRetry: () => send(retry.content, retry.id) }))}
                    />
                  );
                default:
                  return entry satisfies never;
              }
            })}
            {posting.map(({ id: posted, content, unsent }) => (
              <Message
                key={posted}
                message={{
                  id: posted,
                  seq: snapshot.seq,
                  actor: { kind: "user", id: me },
                  content,
                  kind: "message",
                  runId: null,
                  feedback: [],
                }}
                author="You"
                mine
                sending
                {...(unsent && { onSendAgain: () => send(content, posted) })}
              />
            ))}
            {active
              .filter((run) => run.status === "running")
              .map((run) => (
                <Streaming key={run.id} text={run.text} live={run.live} author="Assistant" />
              ))}
          </Messages>
        </Revealing>
        {active.map((run) => (
          // In the thread's own flow, so a waiting approval's card can hold the window's foot.
          <div key={run.id} className="contents">
            {(!canPost || run.status !== "running") && strip(run)}
            {focused && <AnsweredBy offered={chosen.offered} run={run} />}
            {[
              // An approval waits in its own card, which holds the window's foot (ADR-0085).
              ...run.requests
                .filter((request) => request.kind === "approval")
                .map((request) => ({ request, by: undefined })),
              // A form stays where it was asked once it is answered, until its run ends, and says by whom.
              ...run.answered
                .filter(({ request }) => request.tool_name === ASK_FORM)
                .map(({ request, actor }) => ({ request, by: author(actor, me, names) })),
            ].map(({ request, by }) => asked(run, request, by))}
          </div>
        ))}
        {canPost && (
          // While an approval waits in the column, the dock stays in the flow under it, so it never
          // covers Deny and Approve (portalr ADR-0087).
          <ComposerDock pinned={approvals.length === 0} className="mt-auto flex flex-col gap-2">
            <Tray waiting={waiting} reach={arrived ? latestRequest?.tool_call_id : undefined} />
            {active.filter((run) => run.status === "running").map(strip)}
            {full?.thread === id && full.model === model && (
              <full.card.FullChat
                key={full.nth}
                refusal={full.refusal}
                changed={thread.resized > full.resized}
                place={place}
                onRoom={(command) => stream.send({ ...command, thread_id: id })}
                onDone={toWords}
                // With the words, which the Threads page's composer then has.
                newChat={
                  <ButtonLink
                    size="sm"
                    render={
                      <Link
                        to="/t/$tenant/w/$workspace"
                        params={{ tenant, workspace }}
                        hash="new"
                        // This page is under it, and isn't it.
                        activeOptions={{ exact: true }}
                      />
                    }
                    onClick={() =>
                      moveDraft(
                        `${tenant}/${user}/${id}`,
                        `${tenant}/${user}/${workspace}`,
                        full.content,
                      )
                    }
                  >
                    New chat
                  </ButtonLink>
                }
                parts={{ Alert, Button }}
              />
            )}
            {near && sizing && full?.thread !== id && (
              <sizing.Nearing
                stands={stands}
                compacting={compacting}
                onCompact={compacts}
                onRest={toWords}
                parts={{ Button }}
              />
            )}
            {/* The composer's first focus reads the models (portalr ADR-0086). */}
            <div className="contents" ref={composer}>
              <Composer
                onSend={send}
                known={known}
                held={posting.filter((each) => !each.done).map((each) => each.content)}
                onFiles={setDropped}
                commands={chatCommands({
                  compacting,
                  compact: compacts,
                  read: size.settled,
                  onLimit,
                  onShow: show,
                  // With no words, what was typed before is left in the field.
                  onSearch: mayRead
                    ? (words) => searching.show(words === "" ? undefined : words)
                    : undefined,
                })}
                // Each thread's words are its own: another thread's page starts with its draft.
                key={id}
                draft={`${tenant}/${user}/${id}`}
                attach={
                  <Uploader
                    context={context}
                    tenant={tenant}
                    workspace={workspace}
                    thread={id}
                    attach
                    files={dropped}
                  />
                }
                options={
                  <>
                    <ChatOptions
                      models={chosen}
                      running={active.length > 0}
                      mode={thread.mode}
                      live={snapshot.status === "live"}
                      size={size}
                      onMode={setMode}
                      compacting={compacting}
                      onCompact={compacts}
                      onLimit={onLimit}
                      showing={shown?.thread === id ? shown.what : null}
                      onShow={show}
                    />
                    {/* A phone's thumb bar: the request's next step, at the row's end (portalr ADR-0082). */}
                    {latestRequest !== undefined && (
                      <ThumbBar target={`request-${latestRequest.tool_call_id}`} />
                    )}
                  </>
                }
              />
            </div>
          </ComposerDock>
        )}
        {!canPost && <Tray waiting={waiting} />}
        {snapshot.status !== "closed" && !allowed.has("artifactr:post_message") && (
          <>
            {/* Who may set the mode but not post has it on its own, where the composer would be. */}
            {setMode && (
              <ModeSwitch
                mode={thread.mode}
                disabled={snapshot.status !== "live"}
                onChange={setMode}
              />
            )}
            <Uploader context={context} tenant={tenant} workspace={workspace} thread={id} />
          </>
        )}
      </div>
    </section>
  );
}

/** To a request's own named part, such as "The agent asks", or else to where it is. */
function toRequest(toolCallId: string | undefined) {
  reachWaiting(`request-${toolCallId}`);
}
