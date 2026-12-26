/**
 * Changing what a chat's agent reads, from the line that opens it (portalr ADR-0118; artifactr
 * ADR-0117): lines taken out and added as one change, and an undo that is asked about first.
 */

import type { ArtifactrV1 } from "@portalr/client";
import { afterEach, expect, test, vi } from "vitest";
import { unchanged } from "./on-demand/summary-changes";
import { type Answer, deliver, open, type Serve } from "./test/app";

type Compaction = Partial<ArtifactrV1.ThreadCompacted>;
type Command = Parameters<Answer>[0] & Readonly<Record<string, unknown>>;

const at = (seq: number, event: unknown) => ({
  ...{ type: "event", seq, id: `evt_${seq}`, ts: "2026-10-20T09:30:00Z", workspace_id: "notes" },
  ...{ actor: { kind: "user", id: "alice" }, event },
});
const said = (seq: number, content: string) =>
  at(seq, { type: "message_posted", thread_id: "thr_1", message_id: `m${seq}`, content });
const compaction = (seq: number, change: Compaction = {}) =>
  at(seq, {
    ...{ type: "thread_compacted", thread_id: "thr_1", compaction_id: `cmp_${seq}` },
    ...{ clears_to: "2026-10-20T09:00:00Z", tokens_before: 26_000, tokens_after: 9000 },
    ...{ summarizes_to: "run_2", how: "newest" },
    ...change,
  });

const GOAL: ArtifactrV1.SummaryLine = {
  ...{ id: "ln_goal", section: "goal", text: "The launch is moved to Tuesday." },
  ...{ quote: "Let's go on Tuesday, not Monday", origin: "person" },
};
const PRICE: ArtifactrV1.SummaryLine = {
  ...{ id: "ln_price", section: "facts", text: "The venue costs 1,200 euros." },
  ...{ quote: "Total: EUR 1,200.00", origin: "tool" },
};
const added = (id: string, text: string): ArtifactrV1.AddedLine => ({
  ...{ id, text, at: "2026-10-20T09:40:00Z" },
  by: { kind: "user", id: "bob", name: "Bob" },
});

const LINE = /^Compacted here/;

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

/** The page of a chat with these events from 3 on, its last opened; what is sent, and the log. */
async function chat(
  events: readonly ReturnType<typeof at>[],
  {
    answer = () => null,
    may = () => true,
    line = LINE,
  }: {
    answer?: (command: Command, send: (event: ReturnType<typeof at>) => void) => ReturnType<Answer>;
    may?: (action: string) => boolean;
    line?: string | RegExp;
  } = {},
) {
  const log = [...events];
  const sent: Command[] = [];
  const tell = (event: ReturnType<typeof at>) => {
    log.push(event);
    deliver(event);
  };
  const serve: Serve = async (request, path) => {
    if (path === "/grantr/v1/checks") {
      const checks: { action: string }[] = await request.json();
      return Response.json(checks.map(({ action }) => may(action)));
    }
    if (path === "/artifactr/v1/workspaces/notes/events") {
      const after = Number(new URL(request.url).searchParams.get("after_seq"));
      return Response.json(log.filter(({ seq }) => seq === after + 1));
    }
    return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
  };
  const { screen } = await open(
    "/t/acme/w/notes/threads/thr_1",
    serve,
    (command) => {
      sent.push(command);
      return answer(command, tell);
    },
    {
      artifactrLog: [
        at(1, { type: "thread_created", thread_id: "thr_1", title: "Launch" }),
        said(2, "Plan it"),
        ...events,
      ],
    },
  );
  await screen.getByRole("button", { name: line }).last().click();
  const dialog = screen.getByRole("dialog");
  const press = (name: string | RegExp) => dialog.getByRole("button", { name }).click();
  return { screen, dialog, press, sent, tell };
}

const refusal = (reason: string) => ({ type: "invalid_state", message: "No.", reason });

test("lines are taken out and added as one change, which is saved and then shown", async () => {
  const { dialog, press, sent } = await chat([compaction(3, { lines: [GOAL, PRICE] })], {
    answer: (command, tell) => {
      const [first = "", second = ""] = command.adds as string[];
      tell(
        compaction(4, {
          ...{ change: "edited", made_from: "cmp_3", lines: [PRICE] },
          added: [added("ln_1", first), added("ln_2", second)],
        }),
      );
      return null;
    },
  });
  await press("Change the summary");
  await expect.element(dialog.getByText(/^Take lines out, or add your own/)).toHaveFocus();
  await expect.element(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  await press("Take out The launch is moved to Tuesday.");
  const box = dialog.getByRole("textbox", { name: "Add a line in your own words" });
  await box.fill("The launch  is on\nWednesday.");
  await press("Add another");
  await expect.element(box).toHaveValue("");
  // The one still in the box is saved too.
  await box.fill("Ask Dana first.");
  await expect
    .element(dialog.getByText("2 of at most 20 lines, about 71 tokens of each request"))
    .toBeVisible();
  await press("Save");
  expect(sent).toEqual([
    {
      ...{ type: "edit_summary", thread_id: "thr_1", of: "cmp_3", takes_out: ["ln_goal"] },
      adds: ["The launch is on Wednesday.", "Ask Dana first."],
    },
  ]);
  await expect
    .element(dialog.getByText("Saved. The agent reads it like this from its next request."))
    .toHaveFocus();
  await expect
    .element(dialog.getByRole("region", { name: "Added by people" }))
    .toHaveTextContent(
      "Added by peopleThe launch is on Wednesday.BobAsk Dana first.BobAbout 71 tokens of each request",
    );
  expect(dialog.getByText("The launch is moved to Tuesday.").elements()).toEqual([]);
});

test("what someone began is taken back line by line, or left with nothing sent", async () => {
  const { dialog, press, sent } = await chat([
    compaction(3, { lines: [GOAL], added: [added("ln_1", "Ask Dana first.")] }),
  ]);
  await press("Change the summary");
  await press("Take out Ask Dana first.");
  await expect.element(dialog.getByRole("button", { name: "Save" })).toBeEnabled();
  await press("Keep Ask Dana first.");
  await expect.element(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  await dialog.getByRole("textbox").fill("Bring cups.");
  await press("Add another");
  await expect.element(dialog.getByRole("list", { name: "Lines to add" })).toBeVisible();
  await press("Remove Bring cups.");
  await expect.element(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  await press("Cancel");
  await expect.element(dialog.getByRole("button", { name: "Change the summary" })).toBeVisible();
  expect(sent).toEqual([]);
});

test("there may be 20 lines of people's own, and those taken out make room", async () => {
  const many = Array.from({ length: 20 }, (_, n) => added(`ln_${n}`, `Line ${n}.`));
  const { dialog, press } = await chat([compaction(3, { lines: [GOAL], added: many })]);
  await press("Change the summary");
  await dialog.getByRole("textbox").fill("One more.");
  await expect.element(dialog.getByText(/^21 of at most 20 lines/)).toBeVisible();
  await expect.element(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  await press("Take out Line 7.");
  await expect.element(dialog.getByText(/^20 of at most 20 lines/)).toBeVisible();
  await expect.element(dialog.getByRole("button", { name: "Save" })).toBeEnabled();
});

test("a line that can't be taken out from here has no button, and that is said", async () => {
  const { id: _, ...old } = PRICE;
  const { dialog, press } = await chat([compaction(3, { lines: [{ ...GOAL, text: "" }, old] })]);
  await press("Change the summary");
  await expect.element(dialog.getByText(/A line with no button is one/)).toBeVisible();
  expect(dialog.getByRole("button", { name: /^Take out/ }).elements()).toEqual([]);
});

test("changed by someone else meanwhile, it is shown as it is now, and what was begun is kept", async () => {
  const { dialog, press, sent, tell } = await chat([compaction(3, { lines: [GOAL, PRICE] })], {
    answer: () => refusal("not_in_effect"),
  });
  await press("Change the summary");
  await press("Take out The launch is moved to Tuesday.");
  await press("Take out The venue costs 1,200 euros.");
  await dialog.getByRole("textbox").fill("Ask Dana first.");
  tell(compaction(4, { change: "edited", made_from: "cmp_3", lines: [PRICE] }));
  await expect.element(dialog.getByText(/^Someone changed this just now/)).toBeVisible();
  await expect.element(dialog.getByRole("textbox")).toHaveValue("Ask Dana first.");
  await press("Save");
  // Of the version that is shown, without the line that is gone from it.
  expect(sent).toMatchObject([{ of: "cmp_4", takes_out: ["ln_price"], adds: ["Ask Dana first."] }]);
  await expect.element(dialog.getByText(/^That wasn't done: someone changed this/)).toBeVisible();
});

test("an undo asked about before someone else's change takes nothing of theirs with it", async () => {
  const { dialog, press, sent, tell } = await chat([compaction(3, { lines: [GOAL] })]);
  await press("Undo the compaction");
  tell(
    compaction(4, {
      ...{ change: "edited", made_from: "cmp_3", lines: [GOAL] },
      added: [added("ln_1", "Ask Dana first.")],
    }),
  );
  await expect.element(dialog.getByText(/^Someone changed this just now/)).toBeVisible();
  await expect.element(dialog.getByRole("button", { name: /^Undo$/ })).not.toBeInTheDocument();
  await press("Look again");
  await expect.element(dialog.getByRole("button", { name: "Undo the last change" })).toBeVisible();
  expect(sent).toEqual([]);
});

test("an undone compaction says what goes with it, stays where it was, and is put back from there", async () => {
  const { screen, dialog, press, sent } = await chat(
    [compaction(3, { lines: [GOAL], added: [added("ln_1", "Ask Dana first.")] })],
    {
      answer: ({ to }, tell) => {
        tell(
          to === null
            ? compaction(4, { change: "undone", made_from: null, summarizes_to: null })
            : compaction(5, { change: "undone", made_from: "cmp_3", lines: [GOAL] }),
        );
        return null;
      },
    },
  );
  await press("Undo the compaction");
  const about = dialog.getByText(
    /^The agent will read the older messages as they were again.* 1 line that people added goes with it\.$/,
  );
  await expect.element(about).toHaveFocus();
  expect(sent).toEqual([]);
  await press(/^Undo$/);
  expect(sent).toEqual([{ type: "undo_compaction", thread_id: "thr_1", of: "cmp_3", to: null }]);
  await expect.element(dialog).toHaveAccessibleName("Compaction undone");
  await expect.element(dialog.getByText("The compaction was undone.")).toHaveFocus();
  // What it said is still here, to look at before it is put back, and isn't changed.
  await expect.element(dialog.getByText("The launch is moved to Tuesday.")).toBeVisible();
  expect(dialog.getByRole("button", { name: "Change the summary" }).elements()).toEqual([]);

  await press("Put it back");
  await expect
    .element(dialog.getByText(/^The agent will read this summary in place/))
    .toHaveFocus();
  await press("Put it back");
  expect(sent.at(-1)).toMatchObject({ of: "cmp_4", to: "cmp_3" });
  await expect.element(dialog).toHaveAccessibleName("Summary for the agent");
  await expect.element(dialog.getByText("It was put back.")).toBeVisible();
  await press("Close");
  await expect.element(screen.getByRole("button", { name: LINE })).toBeVisible();
});

test("undoing the last change counts the lines people added since, and can be undone too", async () => {
  const kept = added("ln_1", "Ask Dana first.");
  const { dialog, press, sent } = await chat(
    [
      compaction(3, { lines: [GOAL], added: [kept] }),
      compaction(4, {
        ...{ change: "edited", made_from: "cmp_3", lines: [GOAL] },
        added: [kept, added("ln_2", "Bring cups."), added("ln_3", "And plates.")],
      }),
    ],
    {
      answer: ({ to }, tell) => {
        tell(
          to === "cmp_3"
            ? compaction(5, { change: "undone", made_from: "cmp_3", lines: [GOAL], added: [kept] })
            : compaction(6, { change: "undone", made_from: "cmp_4", lines: [GOAL] }),
        );
        return null;
      },
    },
  );
  await press("Undo the last change");
  await expect
    .element(
      dialog.getByText(
        "The summary will be as it was before it. 2 lines that people added go with it.",
      ),
    )
    .toBeVisible();
  await press(/^Undo$/);
  expect(sent.at(-1)).toMatchObject({ of: "cmp_4", to: "cmp_3" });
  await expect.element(dialog.getByText("The change was undone.")).toBeVisible();
  // Its own last step is the compaction, which comes after putting the change back.
  await expect.element(dialog.getByRole("button", { name: "Undo the compaction" })).toBeVisible();
  await press("Put the change back");
  await press("Put it back");
  expect(sent.at(-1)).toMatchObject({ of: "cmp_5", to: "cmp_4" });
});

test("where the chat would compact again at once, one press stops that and undoes, by name", async () => {
  let automatic = true;
  const { dialog, press, sent } = await chat([compaction(3, { summarizes_to: null })], {
    answer: ({ type }, tell) => {
      if (type === "set_thread_setting") {
        automatic = false;
      } else if (automatic) {
        return refusal("would_compact");
      } else {
        tell(compaction(4, { change: "undone", made_from: null, summarizes_to: null }));
      }
      return null;
    },
  });
  await press("Undo the compaction");
  await press(/^Undo$/);
  await expect
    .element(
      dialog.getByText(
        /^This chat would compact again .* You can stop that for this chat, and undo\./,
      ),
    )
    .toBeVisible();
  expect(dialog.getByRole("button", { name: /^Undo$/ }).elements()).toEqual([]);
  await press("Stop compacting by itself, and undo");
  await expect
    .element(dialog.getByText("The compaction was undone. This chat no longer compacts by itself."))
    .toBeVisible();
  expect(sent.slice(1)).toEqual([
    { type: "set_thread_setting", thread_id: "thr_1", key: "compact:auto", value: false },
    { type: "undo_compaction", thread_id: "thr_1", of: "cmp_3", to: null },
  ]);
  await expect.element(dialog.getByRole("button", { name: "Put it back" })).toBeVisible();
});

test("someone who may not change the chat's limits is told who may", async () => {
  const { dialog, press } = await chat([compaction(3, { lines: [GOAL] })], {
    may: (action) => action !== "artifactr:set_thread_setting",
    answer: () => refusal("would_compact"),
  });
  await press("Undo the compaction");
  await press(/^Undo$/);
  await expect
    .element(dialog.getByText(/Someone who may change this chat's limits can stop that first\.$/))
    .toBeVisible();
  expect(dialog.getByRole("button", { name: /^Stop compacting/ }).elements()).toEqual([]);
  await press("Cancel");
  await expect.element(dialog.getByRole("button", { name: "Undo the compaction" })).toBeVisible();
});

test("each half of the two that isn't done is said, with what was", async () => {
  let refused: string[] = [];
  const { dialog, press } = await chat([compaction(3, { lines: [GOAL] })], {
    answer: ({ type }) => {
      if (type === "set_thread_setting") {
        return refused.includes(type) ? "forbidden" : null;
      }
      return refusal(refused.includes(type) ? "busy" : "would_compact");
    },
  });
  await press("Undo the compaction");
  await press(/^Undo$/);
  refused = ["set_thread_setting"];
  await press(/^Stop compacting/);
  await expect
    .element(dialog.getByRole("alert"))
    .toHaveTextContent("That wasn't done: the server refused it.");
  refused = ["undo_compaction"];
  await press(/^Stop compacting/);
  await expect
    .element(dialog.getByRole("alert"))
    .toHaveTextContent(
      "This chat no longer compacts by itself. That wasn't done: the agent is answering. Try again once it has.",
    );
  await expect.element(dialog.getByRole("button", { name: /^Undo$/ })).toBeVisible();
});

test("only what the agent reads by is changed, by whoever may", async () => {
  const two = [compaction(3, { lines: [GOAL] }), compaction(4, { lines: [GOAL, PRICE] })];
  const { screen, dialog, press, sent } = await chat(two);
  await press("Undo the compaction");
  await expect
    .element(dialog.getByText(/^The agent will read by the compaction before this one again/))
    .toBeVisible();
  await press(/^Undo$/);
  expect(sent).toMatchObject([{ of: "cmp_4", to: "cmp_3" }]);
  await press("Close");
  await expect.poll(() => screen.getByRole("dialog").elements()).toEqual([]);
  await screen.getByRole("button", { name: LINE }).first().click();
  await expect.element(dialog.getByText("The launch is moved to Tuesday.")).toBeVisible();
  expect(dialog.getByRole("button", { name: /^(Undo|Change)/ }).elements()).toEqual([]);
});

test("someone who may not compact the chat reads it, and nothing more", async () => {
  const { dialog } = await chat([compaction(3, { lines: [GOAL] })], {
    may: (action) => action !== "artifactr:compact_thread",
  });
  await expect.element(dialog.getByText("The launch is moved to Tuesday.")).toBeVisible();
  expect(dialog.getByRole("button", { name: /^(Undo|Change)/ }).elements()).toEqual([]);
});

test("why nothing changed is said in the portal's own words, never the server's", () => {
  const why = (rejection: unknown) => unchanged({ outcome: "refused", result: { rejection } });
  expect(unchanged({ outcome: "closed" })).toBe("That wasn't done: the connection closed.");
  expect(why({ reason: "no_room", message: "10.0.0.1" })).toBe(
    "That wasn't done: this chat doesn't have room for what it would put back.",
  );
  expect(why({ reason: "too_many_lines" })).toBe(
    "That wasn't saved: people may add up to 20 lines.",
  );
  expect([{ reason: "new" }, { reason: 4 }, null].map(why)).toEqual(
    Array(3).fill("That wasn't done: the server refused it."),
  );
});
