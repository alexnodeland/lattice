/**
 * Where a chat was compacted, on the thread's page (portalr ADR-0117): a line of its log, which
 * opens to what its agent has read since, as the reader may see it when they open it.
 */

import type { ArtifactrV1 } from "@portalr/client";
import { afterEach, expect, test, vi } from "vitest";
import { carriedIn } from "./on-demand/summary";
import { deliver, open, type Serve } from "./test/app";

type Compaction = Partial<ArtifactrV1.ThreadCompacted>;

const ALICE = { kind: "user", id: "alice" };
const RUNNER = { kind: "system", name: "artifactr.runner" };

const at = (seq: number, event: unknown, actor: unknown = ALICE) => ({
  ...{ type: "event", seq, id: `evt_${seq}`, ts: "2026-10-20T09:30:00Z", workspace_id: "notes" },
  ...{ actor, event },
});
const said = (seq: number, content: string) =>
  at(seq, { type: "message_posted", thread_id: "thr_1", message_id: `m${seq}`, content });

const compaction = (change: Compaction = {}) => ({
  ...{ type: "thread_compacted", thread_id: "thr_1", compaction_id: "cmp_1" },
  ...{ clears_to: "2026-10-20T09:00:00Z", tokens_before: 26_000, tokens_after: 9000 },
  ...{ summarizes_to: "run_2", how: "newest" },
  ...change,
});

const GOAL: ArtifactrV1.SummaryLine = {
  section: "goal",
  text: "The launch is moved to Tuesday.",
  quote: "Let's go on Tuesday, not Monday",
  origin: "person",
};
const PRICE: ArtifactrV1.SummaryLine = {
  section: "facts",
  text: "The venue costs 1,200 euros.",
  quote: "Total: EUR 1,200.00",
  origin: "tool",
};
const REPLY: ArtifactrV1.SummaryLine = {
  section: "replies",
  text: "",
  quote: "I've drafted the invitation.",
  origin: "agent",
};

const LINE = "Compacted here, about 17,000 tokens saved";

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

/** The page of a chat compacted at 3, whose log, as it is read again, has `now` there. */
async function chat(
  now: Compaction | null,
  { streamed = now ?? {}, actor = ALICE }: { streamed?: Compaction; actor?: unknown } = {},
) {
  const asked: URLSearchParams[] = [];
  const events = [now];
  const serve: Serve = async (request, path) => {
    if (path === "/grantr/v1/checks") {
      const checks: unknown[] = await request.json();
      return Response.json(checks.map(() => true));
    }
    if (path === "/artifactr/v1/workspaces/notes/events") {
      asked.push(new URL(request.url).searchParams);
      const next = events.length > 1 ? events.shift() : events[0];
      return next ? Response.json([at(3, compaction(next), actor)]) : Response.json([]);
    }
    return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
  };
  const { screen } = await open("/t/acme/w/notes/threads/thr_1", serve, () => null, {
    artifactrLog: [
      at(1, { type: "thread_created", thread_id: "thr_1", title: "Launch" }),
      said(2, "Plan it"),
      at(3, compaction(streamed), actor),
      said(4, "And now?"),
    ],
  });
  const log = screen.getByRole("log", { name: "Messages" });
  await expect.element(log.getByText("And now?")).toBeVisible();
  const show = async (line = LINE) => {
    await screen.getByRole("button", { name: line }).click();
    return screen.getByRole("dialog");
  };
  return { screen, log, asked, events, show };
}

const terms = (dialog: Awaited<ReturnType<Awaited<ReturnType<typeof chat>>["show"]>>) =>
  Object.fromEntries(
    [...dialog.element().querySelectorAll("dl > div")].map((row) => [
      row.querySelector("dt")?.textContent,
      row.querySelector("dd")?.textContent,
    ]),
  );

test("a compaction is a line where it happened, and what it says is read only as it is opened", async () => {
  const { log, asked, show } = await chat({ lines: [GOAL, PRICE, REPLY] });
  const order = [...log.element().querySelectorAll("li")].map((entry) => entry.textContent);
  const line = order.findIndex((text) => text?.includes(LINE));
  expect(order[line - 1]).toContain("Plan it");
  expect(order[line + 1]).toContain("And now?");
  expect(asked).toEqual([]);

  const dialog = await show();
  await expect.element(dialog).toHaveAccessibleName("Summary for the agent");
  await expect
    .element(dialog.getByRole("region", { name: "What people want" }))
    .toHaveTextContent(
      "What people wantThe launch is moved to Tuesday.A person: “Let's go on Tuesday, not Monday”",
    );
  await expect
    .element(dialog.getByRole("region", { name: "Exact values" }))
    .toHaveTextContent("Exact valuesThe venue costs 1,200 euros.A tool: “Total: EUR 1,200.00”");
  // No model wrote it: the reply's own first words, which need nobody's name.
  await expect
    .element(dialog.getByRole("region", { name: "How its other replies began" }))
    .toHaveTextContent("How its other replies began“I've drafted the invitation.”");
  expect(dialog.getByRole("region", { name: "Decided" }).elements()).toEqual([]);
  expect(Object.fromEntries(asked[0] ?? [])).toEqual({
    ...{ thread_id: "thr_1", after_seq: "2", before_seq: "4" },
  });
});

test("it is read again each time, as the reader may see it by then, and nothing of before is shown", async () => {
  const { screen, asked, events, show } = await chat({ lines: [GOAL, PRICE] });
  events.push({ lines: [{ ...GOAL, text: "" }] });
  const dialog = await show();
  await expect.element(dialog.getByText("The venue costs 1,200 euros.")).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect.poll(() => screen.getByRole("dialog").elements()).toEqual([]);

  const again = await show();
  const goal = again.getByRole("region", { name: "What people want" });
  await expect
    .element(goal)
    .toHaveTextContent("What people wantA person: “Let's go on Tuesday, not Monday”");
  expect(again.getByText("The venue costs 1,200 euros.").elements()).toEqual([]);
  expect(asked).toHaveLength(2);
});

test("what the agent no longer reads is folded, and so is how it was made", async () => {
  const { show } = await chat({
    ...{ lines: [{ ...PRICE, faded: true }, GOAL], model: "claude-haiku-5-5" },
    ...{
      note: "Keep the prices",
      left_out: ["art_9"],
      reason: "the model failed: 500 at 10.0.0.1",
    },
    carries: [{ kind: "proposal", id: "p1" }],
  });
  const dialog = await show();
  const older = dialog.getByRole("button", { name: "1 older line the agent no longer reads" });
  await expect.element(older).toHaveAttribute("aria-expanded", "false");
  expect(dialog.getByRole("region", { name: "Exact values" }).elements()).toEqual([]);
  await older.click();
  await expect.element(dialog.getByText("The venue costs 1,200 euros.")).toBeVisible();

  await expect
    .element(dialog.getByText("1 file isn't in it: it was hidden from someone it was written for."))
    .toBeVisible();
  // That the model added nothing is said, and never its error.
  await expect.element(dialog.getByText(/^The model added no line of its own/)).toBeVisible();
  expect(dialog.element().textContent).not.toContain("10.0.0.1");

  await dialog.getByRole("button", { name: "How it was made" }).click();
  expect(terms(dialog)).toEqual({
    When: expect.stringMatching(/2026.*, by you$/),
    Messages: "About 26,000 tokens before, and about 9,000 after",
    How: "Newest part whole",
    "Written by": "claude-haiku-5-5",
    "Asked for": "Keep the prices",
    "Open then": "1 proposal",
  });
});

test("one that summarized nothing says how it was made, and what it did by itself", async () => {
  const { show } = await chat(
    {
      ...{ summarizes_to: null, how: null },
      automatic: {
        ...{ run_id: "run_1", used_tokens: 26_000 },
        ...{ start_tokens: 25_600, maximum_tokens: 32_000 },
      },
    },
    { actor: RUNNER },
  );
  const dialog = await show();
  await expect.element(dialog).toHaveAccessibleName("Left out for the agent");
  await expect.element(dialog.getByText("Newest two turns whole")).toBeVisible();
  expect(terms(dialog)).toEqual({
    When: expect.stringMatching(/, by itself, at 26,000 of 32,000 tokens$/),
    Messages: "About 26,000 tokens before, and about 9,000 after",
    How: "Newest two turns whole",
  });
});

test("a way this page doesn't know, and a summary with no line left to read, are said plainly", async () => {
  const { show } = await chat({ how: "by_topic", lines: [] });
  const dialog = await show();
  await expect.element(dialog.getByText("There are no lines.")).toBeVisible();
  await dialog.getByRole("button", { name: "How it was made" }).click();
  await expect.element(dialog.getByText("In a way this page doesn't know")).toBeVisible();
});

test("people's own words that the agent still reads are said, and someone else who compacted it", async () => {
  const { show } = await chat(
    { lines: [GOAL], words_from: "run_1", left_out: ["art_8", "art_9"], carries: [] },
    { actor: { kind: "user", id: "bob", name: "Bob" } },
  );
  const dialog = await show();
  await expect
    .element(
      dialog.getByText(
        "It also reads what people wrote in the newest of those messages, word for word.",
      ),
    )
    .toBeVisible();
  await expect
    .element(
      dialog.getByText("2 files aren't in it: they were hidden from someone it was written for."),
    )
    .toBeVisible();
  await dialog.getByRole("button", { name: "How it was made" }).click();
  expect(terms(dialog).When).toMatch(/, by Bob$/);
});

test("the line says about how many tokens a compaction saved, to two figures", async () => {
  const { show } = await chat({ tokens_before: 18_342, tokens_after: 1000 });
  await show("Compacted here, about 17,000 tokens saved");
});

test("the line of a compaction that saved nothing says only where it was", async () => {
  const { show } = await chat({ tokens_before: 900, tokens_after: 900 });
  await show("Compacted here");
});

test("a summary that was asked for and not made is said, and never why", async () => {
  const { show } = await chat({ summarizes_to: null, reason: "the model failed: 10.0.0.1" });
  const dialog = await show();
  await expect
    .element(
      dialog.getByText("No summary could be made this time, so only tool results are left out."),
    )
    .toBeVisible();
  expect(dialog.element().textContent).not.toContain("10.0.0.1");
});

test("a line of a part, or by someone, that this page doesn't know is shown all the same", async () => {
  const newer = { section: "risks", text: "The hall may flood.", quote: "it flooded last May" };
  const lines = [GOAL, { ...newer, origin: "app" }] as unknown as ArtifactrV1.SummaryLine[];
  const { show } = await chat({ lines });
  const dialog = await show();
  await expect
    .element(dialog.getByRole("region", { name: "Other" }))
    .toHaveTextContent("OtherThe hall may flood.“it flooded last May”");
});

test("compacted again, an earlier one says that the agent reads by the later", async () => {
  const { screen } = await chat({ lines: [GOAL] });
  deliver(at(5, compaction({ compaction_id: "cmp_2", lines: [GOAL, PRICE] })));
  const lines = screen.getByRole("button", { name: LINE });
  await expect.poll(() => lines.elements().length).toBe(2);
  await lines.first().click();
  const dialog = screen.getByRole("dialog");
  await expect
    .element(dialog)
    .toHaveAccessibleDescription(
      "The chat was compacted again after this, and the agent reads by that one now.",
    );
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect.poll(() => screen.getByRole("dialog").elements()).toEqual([]);
  await lines.last().click();
  await expect
    .element(screen.getByRole("dialog"))
    .toHaveAccessibleDescription(
      "The agent reads this in place of the older messages. They are all still in the chat.",
    );
});

test("changed by someone, it is the same line, and opens to what the agent reads now", async () => {
  const mine = { at: "2026-10-20T09:40:00Z", text: "The launch is on Wednesday.", id: "ln_1" };
  const edit: Compaction = {
    ...{ compaction_id: "cmp_2", change: "edited", made_from: "cmp_1", lines: [PRICE] },
    ...{ tokens_before: 9000, tokens_after: 8900 },
    added: [
      { ...mine, by: { kind: "user", id: "bob", name: "Bob" } },
      { ...mine, id: "ln_2", text: "Ask Dana first.", by: { kind: "user", id: "alice" } },
    ],
  };
  const { screen, asked, events, show } = await chat({ lines: [GOAL, PRICE] });
  events.splice(0, events.length, edit);
  deliver(at(5, compaction(edit)));
  deliver(said(6, "Good."));
  await expect.element(screen.getByText("Good.")).toBeVisible();
  expect(screen.getByRole("button", { name: LINE }).elements()).toHaveLength(1);

  const dialog = await show();
  await expect
    .element(dialog.getByRole("region", { name: "Added by people" }))
    .toHaveTextContent(
      "Added by peopleThe launch is on Wednesday.BobAsk Dana first.YouAbout 71 tokens of each request",
    );
  expect(dialog.getByText("The launch is moved to Tuesday.").elements()).toEqual([]);
  expect(asked[0]?.get("after_seq")).toBe("4");
  await dialog.getByRole("button", { name: "How it was made" }).click();
  expect(terms(dialog)).toMatchObject({
    Edited: expect.stringMatching(/, by you$/),
    Messages: "About 8,900 tokens now",
  });
});

test("a summary with only what people added has lines, and a change not known here is still one", async () => {
  const line = { at: "2026-10-20T09:40:00Z", text: "Ask Dana first.", id: "ln_1" };
  const { show } = await chat({
    ...{ lines: [], added: [{ ...line, by: { kind: "user", id: "bob", name: "Bob" } }] },
    ...{ change: "merged" as never, made_from: "cmp_0" },
  });
  const dialog = await show();
  await expect.element(dialog.getByText("Ask Dana first.")).toBeVisible();
  expect(dialog.getByText("There are no lines.").elements()).toEqual([]);
  await dialog.getByRole("button", { name: "How it was made" }).click();
  expect(Object.keys(terms(dialog))[0]).toBe("Changed");
});

test("one that can't be read says so, and is read again when asked", async () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  const { events, show } = await chat(null, { streamed: { lines: [GOAL] } });
  const dialog = await show();
  await expect
    .element(dialog.getByRole("alert"))
    .toHaveTextContent(
      "This couldn't be read. It isn't there: it may have been moved or archived.",
    );
  events.splice(0, events.length, { lines: [GOAL] });
  await dialog.getByRole("button", { name: "Try again" }).click();
  await expect.element(dialog.getByText("The launch is moved to Tuesday.")).toBeVisible();
});

test("what was open is counted by its kind", () => {
  expect(carriedIn([])).toBeNull();
  expect(
    carriedIn([
      { kind: "artifact", id: "a" },
      { kind: "proposal", id: "b" },
      { kind: "artifact", id: "c" },
      { kind: "approval", id: "d" },
      { kind: "question", id: "e" },
    ]),
  ).toBe("1 proposal, 1 approval, 1 question and 2 files it follows");
});
