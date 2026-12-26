/**
 * The Inbox, what waits for the reader (portalr ADR-0105, ADR-0112): what each chat's agent asks
 * or needs a go-ahead for, answered in place, under its chat's name; the open proposals, answered
 * in place too; the approvals the reader may give elsewhere; and, folded, what was answered.
 */

import { keys } from "@portalr/client";
import { afterEach, expect, test, vi } from "vitest";
import { deliver, open } from "./test/app";
import { agent, at, chat, paused, proposed, rejected, serve, started } from "./test/log";

const INBOX = "/t/acme/w/notes/inbox";

afterEach(() => {
  vi.unstubAllGlobals();
});

const waiting = [
  chat(1, "thr_1", "Launch"),
  chat(2, "thr_2", ""),
  started(3, "run_1", "thr_1"),
  paused(4, "run_1", "thr_1", ["question"]),
  started(5, "run_2", "thr_2"),
  paused(6, "run_2", "thr_2", ["approval", "question"]),
];

test("each chat that waits is there with what it asks, the newest first, and opens at it", async () => {
  const { screen, router } = await open(INBOX, serve, () => null, {
    artifactrLog: [
      ...waiting,
      // A chat the stream never showed the reader isn't theirs to open.
      started(7, "run_4", "thr_hidden"),
      paused(8, "run_4", "thr_hidden", ["question"]),
    ],
  });
  const chats = screen.getByRole("list", { name: "Chats that need you" });
  const names = chats.getByRole("heading", { level: 2 });
  await expect.element(names.first()).toBeVisible();
  expect(names.elements().map((name) => name.textContent)).toEqual(["Untitled", "Launch"]);
  await expect.element(chats.getByRole("region", { name: "Approve run_script?" })).toBeVisible();
  expect(chats.getByRole("region", { name: "The agent asks" }).elements()).toHaveLength(2);
  // The page is read from its top: none of what is asked takes the focus.
  expect(chats.element().contains(document.activeElement)).toBe(false);
  await chats.getByRole("link", { name: "Launch" }).click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes/threads/thr_1");
  expect(router.state.location.hash).toBe("request-run_1_0");
});

test("a question is answered and a call approved where they wait", async () => {
  const sent: unknown[] = [];
  const { screen } = await open(
    INBOX,
    serve,
    (command) => {
      sent.push(command);
      return null;
    },
    { artifactrLog: waiting },
  );
  await screen.getByRole("button", { name: "Approve" }).click();
  await expect
    .poll(() => sent)
    .toEqual([
      expect.objectContaining({
        type: "answer_deferred",
        run_id: "run_2",
        tool_call_id: "run_2_0",
        approved: true,
      }),
    ]);
  const question = screen.getByRole("region", { name: "The agent asks" }).last();
  await question.getByRole("radio", { name: "Now" }).click();
  await question.getByRole("button", { name: "Answer" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual(
      expect.objectContaining({
        type: "answer_deferred",
        run_id: "run_1",
        tool_call_id: "run_1_0",
        answer: { answers: [{ selected: ["Now"] }] },
      }),
    );
});

test("a proposal names the file it would change by its title, and is answered in place", async () => {
  const sent: unknown[] = [];
  const { screen } = await open(
    INBOX,
    serve,
    (command) => {
      sent.push(command);
      return null;
    },
    { artifactrLog: [proposed(1, "prop_1")] },
  );
  await expect
    .element(screen.getByRole("link", { name: "Flights on Monday" }))
    .toHaveAttribute("href", "/t/acme/w/notes/artifacts/art_note");
  expect(screen.getByRole("link", { name: "art_note" }).elements()).toHaveLength(0);
  await screen.getByRole("button", { name: "Accept" }).click();
  await expect
    .poll(() => sent)
    .toEqual([
      expect.objectContaining({
        type: "respond_to_proposal",
        proposal_id: "prop_1",
        decision: "accept",
      }),
    ]);
});

test("a file the list hasn't told of yet is named by its id", async () => {
  const { screen } = await open(INBOX, serve, () => null, {
    artifactrLog: [proposed(1, "prop_1", "art_new")],
  });
  await expect.element(screen.getByRole("link", { name: "art_new" })).toBeVisible();
});

test("what was answered is folded away, counted, and nothing else needs the reader", async () => {
  const { screen } = await open(INBOX, serve, () => null, {
    artifactrLog: [proposed(1, "prop_1"), rejected(2, "prop_1")],
  });
  await expect.element(screen.getByText("Nothing needs you")).toBeVisible();
  const link = screen.getByRole("link", { name: "Flights on Monday" });
  expect(link.elements().some((each) => each.checkVisibility())).toBe(false);
  await screen.getByText("Answered, 1").click();
  await expect.element(link).toBeVisible();
});

test("an address kept from when the proposals had a page goes to the Inbox, at the one it names", async () => {
  const { router, screen } = await open("/t/acme/w/notes/proposals#prop_1", serve);
  await expect.element(screen.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
  expect(router.state.location.pathname).toBe(INBOX);
  expect(router.state.location.hash).toBe("prop_1");
});

test("once one is answered the focus is on the next that waits, and on the heading after the last", async () => {
  const { screen } = await open(INBOX, serve, () => null, {
    artifactrLog: [
      chat(1, "thr_1", "Launch"),
      chat(2, "thr_2", "Garden"),
      started(3, "run_1", "thr_1"),
      paused(4, "run_1", "thr_1", ["approval"]),
      started(5, "run_2", "thr_2"),
      paused(6, "run_2", "thr_2", ["approval"]),
    ],
  });
  const answer = (seq: number, run: string, thread: string) => {
    deliver(
      at(
        seq,
        { type: "run_ended", run_id: run, thread_id: thread, status: "completed" },
        agent(run),
      ),
    );
  };
  const chats = screen.getByRole("list", { name: "Chats that need you" }).getByRole("listitem");
  await chats.first().getByRole("button", { name: "Deny" }).click();
  answer(7, "run_2", "thr_2");
  await expect.poll(() => chats.elements().length).toBe(1);
  await expect.element(chats.first()).toHaveFocus();
  expect(chats.first().getByRole("link", { name: "Launch" }).elements()).toHaveLength(1);
  await chats.first().getByRole("button", { name: "Deny" }).click();
  answer(8, "run_1", "thr_1");
  await expect.element(screen.getByRole("heading", { level: 1, name: "Inbox" })).toHaveFocus();
});

test("a chat that asks two things keeps the focus when the first is answered", async () => {
  const { screen } = await open(INBOX, serve, () => null, { artifactrLog: waiting });
  await screen.getByRole("button", { name: "Approve" }).click();
  deliver(
    at(7, {
      type: "deferred_answered",
      run_id: "run_2",
      tool_call_id: "run_2_0",
      thread_id: "thr_2",
      approved: true,
      message: null,
      answer: null,
    }),
  );
  await expect.element(screen.getByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  const chats = screen.getByRole("list", { name: "Chats that need you" }).getByRole("listitem");
  expect(chats.elements()).toHaveLength(2);
  await expect.element(chats.first()).toHaveFocus();
});

test("one answered elsewhere leaves the focus where it is", async () => {
  const { screen } = await open(INBOX, serve, () => null, { artifactrLog: waiting });
  const link = screen.getByRole("link", { name: "Launch" });
  await expect.element(link).toBeVisible();
  (link.element() as HTMLElement).focus();
  deliver(
    at(
      7,
      { type: "run_ended", run_id: "run_2", thread_id: "thr_2", status: "completed" },
      agent("run_2"),
    ),
  );
  await expect.element(screen.getByRole("link", { name: "Untitled" })).not.toBeInTheDocument();
  await expect.element(link).toHaveFocus();
});

const APPROVALS = "/grantr/v1/tenants/acme/approvals";
const approval = (id: string, workspace: string) => ({
  id,
  scope: { tenant_id: "acme", workspace_id: workspace },
  capability: "house.unlock",
  version: "1.0.0",
  rendering: { title: `Unlock ${id}`, summary: "", arguments: {} },
  arguments_digest: "a".repeat(64),
  asked_by: { kind: "run", id: "run_9", agent: "house", on_behalf_of: "alice" },
  answerers: {
    subjects: ["alice"],
    groups: [],
    confirmation: false,
    different_approver: false,
    alone: false,
  },
  deadline: "2099-01-01T00:00:00Z",
  asked_at: "2026-11-01T09:00:00Z",
  covers: [],
  scopes_offered: [],
  read: [],
  state: "pending",
});

/** A turn of the chat that waits on an approval grantr keeps. */
const asked = [
  chat(1, "thr_1", "Launch"),
  started(2, "run_1", "thr_1"),
  at(3, {
    type: "run_paused",
    run_id: "run_1",
    thread_id: "thr_1",
    requests: [
      {
        kind: "approval",
        tool_call_id: "call_1",
        tool_name: "unlock",
        args: {},
        approval: "apr_here",
      },
    ],
  }),
];

test("approvals that no chat here asks are beneath, each opening its page, and none is there twice", async () => {
  const { screen, router } = await open(
    INBOX,
    async (request, path) => {
      if (path === APPROVALS) {
        return Response.json([approval("apr_here", "notes"), approval("apr_there", "house")]);
      }
      return serve(request, path);
    },
    () => null,
    { artifactrLog: asked },
  );
  const others = screen.getByRole("region", { name: "Other approvals" });
  await expect.element(others.getByRole("link", { name: "Unlock apr_there" })).toBeVisible();
  expect(others.getByRole("listitem").elements()).toHaveLength(1);
  await expect.element(screen.getByRole("link", { name: "Who may answer it" })).toBeVisible();
  await others.getByRole("link", { name: "Unlock apr_there" }).click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/approvals/apr_there");
});

test("one answered in its chat isn't among the others while the list is read again", async () => {
  let reads = 0;
  const { screen } = await open(
    INBOX,
    async (request, path) => {
      if (path === APPROVALS) {
        reads += 1;
        return Response.json([approval("apr_here", "notes"), approval("apr_there", "house")]);
      }
      return serve(request, path);
    },
    () => null,
    { artifactrLog: asked },
  );
  await expect.element(screen.getByRole("button", { name: "Approve" })).toBeVisible();
  await expect.element(screen.getByRole("link", { name: "Unlock apr_there" })).toBeVisible();
  const before = reads;
  deliver(
    at(
      4,
      { type: "run_ended", run_id: "run_1", thread_id: "thr_1", status: "completed" },
      agent("run_1"),
    ),
  );
  await expect.element(screen.getByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  await expect.poll(() => reads).toBeGreaterThan(before);
  // grantr still lists it, as it may for a moment.
  expect(screen.getByRole("link", { name: "Unlock apr_here" }).elements()).toHaveLength(0);
});

test("other approvals wait for the log, which says which of them a chat here asks", async () => {
  const { screen, queryClient } = await open(
    INBOX,
    async (request, path) =>
      path === APPROVALS
        ? Response.json([approval("apr_here", "notes"), approval("apr_there", "house")])
        : serve(request, path),
    () => null,
    { artifactrLog: [], replaying: "artifactr" },
  );
  const others = screen.getByRole("list", { name: "Other approvals" });
  await expect
    .poll(() => queryClient.getQueryData(keys.grantr.approvalList("acme")))
    .toHaveLength(2);
  await new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn)));
  expect(others.elements()).toHaveLength(0);
  for (const event of asked) {
    deliver(event);
  }
  deliver({ type: "replay_complete" });
  await expect.element(others.getByRole("link", { name: "Unlock apr_there" })).toBeVisible();
  expect(others.getByRole("listitem").elements()).toHaveLength(1);
});

test("approvals that can't be read are said to be, and what waits here is there all the same", async () => {
  const { screen } = await open(
    INBOX,
    async (request, path) =>
      path === APPROVALS ? new Response("no", { status: 400 }) : serve(request, path),
    () => null,
    { artifactrLog: waiting },
  );
  await expect
    .element(screen.getByText(/Approvals from your other workspaces couldn't be read/))
    .toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Approve" })).toBeVisible();
});
