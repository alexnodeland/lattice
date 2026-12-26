/**
 * The Inbox, what waits for the reader (portalr ADR-0105): the chats whose agent asks something or
 * needs a go-ahead, each opening at what it asks; the open proposals, answered in place; and,
 * folded, what was answered.
 */

import { afterEach, expect, test, vi } from "vitest";
import { open } from "./test/app";
import { chat, paused, proposed, rejected, serve, started } from "./test/log";

const INBOX = "/t/acme/w/notes/inbox";

afterEach(() => {
  vi.unstubAllGlobals();
});

test("the chats that wait say what for, the newest first, and open at what they ask", async () => {
  const { screen, router } = await open(INBOX, serve, () => null, {
    artifactrLog: [
      chat(1, "thr_1", "Launch"),
      chat(2, "thr_2", ""),
      chat(3, "thr_3", "Garden"),
      started(4, "run_1", "thr_1"),
      paused(5, "run_1", "thr_1", ["question"]),
      started(6, "run_2", "thr_2"),
      paused(7, "run_2", "thr_2", ["approval", "question", "question"]),
      started(8, "run_3", "thr_3"),
      paused(9, "run_3", "thr_3", ["approval", "approval"]),
      // A chat the stream never showed the reader isn't theirs to open.
      started(10, "run_4", "thr_hidden"),
      paused(11, "run_4", "thr_hidden", ["question"]),
    ],
  });
  const rows = screen.getByRole("list", { name: "Chats that need you" }).getByRole("listitem");
  await expect.element(rows).toHaveLength(3);
  expect(rows.elements().map((row) => row.textContent)).toEqual([
    "GardenNeeds your go-ahead 2 times",
    "UntitledNeeds your go-ahead · Asks you 2 questions",
    "LaunchAsks you a question",
  ]);
  await rows.nth(2).getByRole("link", { name: "Launch" }).click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes/threads/thr_1");
  expect(router.state.location.hash).toBe("request-run_1_0");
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

test("the approvals of every workspace are a link away", async () => {
  const { router, screen } = await open(INBOX, serve);
  await screen.getByRole("link", { name: "Approvals everywhere" }).click();
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/approvals");
});
