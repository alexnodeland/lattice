/**
 * A chat's size on its page (portalr ADR-0107): read as the box first takes the focus or something
 * that shows it opens, never as the page loads; once more as a turn ends, and as the chat is
 * compacted or its limits change; and one read for all that shows it.
 */

import { afterEach, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { type Answer, deliver, open, type Serve } from "./test/app";
import { type Limits, limitsOf, sized } from "./test/size";

const ALICE = { kind: "user", id: "alice" };
const AGENT = { kind: "agent", id: "agent", run_id: "run_1" };
const at = (seq: number, event: unknown, actor: unknown = ALICE) => ({
  ...{ type: "event", seq, id: `evt_${seq}`, ts: "2026-10-20T00:00:00Z", workspace_id: "notes" },
  ...{ actor, event },
});
const LOG = [
  at(1, { type: "thread_created", thread_id: "thr_1", title: "Launch" }),
  at(2, { type: "message_posted", thread_id: "thr_1", message_id: "m1", content: "Plan it" }),
];
const MODELS = [
  { id: "default", label: "Default", family: "", local: false, reasoning: false, window: null },
  { id: "deep", label: "Deep", family: "anthropic", local: false, reasoning: true, window: null },
];
const CONTEXT = "/artifactr/v1/workspaces/notes/threads/thr_1/context";
const COMPACTED = { type: "thread_compacted", thread_id: "thr_1", compaction_id: "cmp_1" };

type Command = Parameters<Answer>[0] & Readonly<Record<string, unknown>>;

/** The chat's page, over a server that says it uses `uses.tokens` with `uses.limits`. */
async function chat(
  uses: { tokens: number; limits?: Limits; fails?: boolean; uncounted?: boolean },
  {
    answer = () => null,
    may = () => true,
  }: { answer?: (command: Command) => ReturnType<Answer>; may?: (action: string) => boolean } = {},
) {
  const reads: (string | null)[] = [];
  const sent: Command[] = [];
  const serve: Serve = async (request, path) => {
    if (path === "/grantr/v1/checks") {
      const asked: { action: string }[] = await request.json();
      return Response.json(asked.map(({ action }) => may(action)));
    }
    if (path === CONTEXT) {
      const model = new URL(request.url).searchParams.get("model");
      reads.push(model);
      return uses.fails
        ? Response.json({ detail: "no" }, { status: 500 })
        : Response.json({
            ...(uses.uncounted ? unknown(uses.limits) : sized(uses.tokens, uses.limits)),
            model,
          });
    }
    if (path === "/portalr/v1/models") {
      return Response.json({ models: MODELS });
    }
    return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
  };
  const { screen } = await open(
    "/t/acme/w/notes/threads/thr_1",
    serve,
    (command) => {
      sent.push(command);
      return answer(command);
    },
    { artifactrLog: LOG },
  );
  await expect.element(screen.getByText("Plan it")).toBeVisible();
  const box = screen.getByRole("textbox", { name: "Message" });
  const options = async () => {
    await screen.getByRole("button", { name: /^Chat options/ }).click();
    const panel = screen.getByRole("dialog", { name: "Chat options" });
    await expect.element(panel).toBeVisible();
    return panel;
  };
  return { screen, reads, sent, box, options };
}

const off = limitsOf({ auto: { value: false, source: "chat" } });

/** What the server says of a chat whose provider counted none of its requests (ADR-0120). */
const unknown = (limits?: Limits) => {
  const { fill, ...rest } = sized(0, limits);
  const used = { used_tokens: null, fraction: null, estimated_tokens: 900 };
  return { ...rest, fraction_of_maximum: null, fill: { ...fill, ...used, basis: "uncounted" } };
};

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

test("nothing is read as the page loads, once as the box takes the focus, and not as a message is posted", async () => {
  const { screen, reads, box, options } = await chat({ tokens: 23_300 });
  expect(reads).toEqual([]);
  await box.click();
  await expect
    .element(screen.getByText("About 2,300 tokens until this chat is compacted."))
    .toBeVisible();
  await box.fill("Hello?");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect
    .element(screen.getByRole("log", { name: "Messages" }).getByText("Hello?"))
    .toBeVisible();
  // What else shows it reads nothing of its own.
  const panel = await options();
  await expect.element(panel.getByText("23,300 of 32,000 tokens")).toBeVisible();
  expect(reads).toEqual([null]);
});

test("the options read it as they open, and a turn that ends then is one read more, for them and the line alike", async () => {
  const uses = { tokens: 14_200 };
  const { screen, reads, options } = await chat(uses);
  const panel = await options();
  await expect.element(panel.getByText("14,200 of 32,000 tokens")).toBeVisible();
  deliver(at(3, { type: "run_started", run_id: "run_1", thread_id: "thr_1" }, AGENT));
  uses.tokens = 26_000;
  deliver(
    at(4, { type: "run_ended", run_id: "run_1", thread_id: "thr_1", status: "completed" }, AGENT),
  );
  await expect.element(panel.getByText("26,000 of 32,000 tokens")).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect
    .element(screen.getByText("This chat is compacted before its next answer."))
    .toBeVisible();
  expect(reads).toHaveLength(2);
});

test("a read that failed is tried again as something that shows it opens", async () => {
  const uses = { tokens: 14_200, fails: true };
  const { screen, box, options } = await chat(uses);
  await box.click();
  const panel = await options();
  await expect.element(panel.getByText("How full this chat is couldn't be read.")).toBeVisible();
  uses.fails = false;
  await userEvent.keyboard("{Escape}");
  await options();
  await expect.element(screen.getByText("14,200 of 32,000 tokens")).toBeVisible();
});

test("it is measured against the model this browser remembers for the chat, and the one chosen after", async () => {
  localStorage.setItem("portalr:model:thr_1", "deep");
  const { reads, options } = await chat({ tokens: 14_200 });
  const panel = await options();
  await expect.element(panel.getByText("14,200 of 32,000 tokens")).toBeVisible();
  expect(new Set(reads)).toEqual(new Set(["deep"]));
  // The default, chosen, names no model.
  await panel.getByRole("radio", { name: "Default" }).click();
  await expect.poll(() => reads.at(-1)).toBeNull();
});

test("a chat nothing makes room in has Compact on the line: how it goes is said there, and the focus is then on the words", async () => {
  const uses = { tokens: 27_400, limits: off };
  const { screen, sent, reads, box } = await chat(uses, {
    answer: ({ type }) => {
      if (type === "compact_thread") {
        uses.tokens = 9000;
        deliver(at(3, COMPACTED));
      }
      return null;
    },
  });
  await box.click();
  await expect.element(screen.getByText("This chat is 86% full.")).toBeVisible();
  await screen.getByRole("button", { name: "Compact now" }).click();
  await expect.element(screen.getByText("The chat was compacted.")).toBeVisible();
  expect(sent).toEqual([{ type: "compact_thread", thread_id: "thr_1" }]);
  await expect.element(box).toHaveFocus();
  // It was read again, and that it was compacted stays said until the next message.
  await expect.poll(() => reads.length).toBe(2);
  await expect.element(screen.getByText("The chat was compacted.")).toBeVisible();
  await box.fill("Go on");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText("The chat was compacted.")).not.toBeInTheDocument();
});

test("compacted from the options, the line says how it went, and why where it came to nothing", async () => {
  const { screen, options } = await chat(
    { tokens: 14_200 },
    { answer: ({ type }) => (type === "compact_thread" ? "invalid_state" : null) },
  );
  await (await options()).getByRole("button", { name: "Compact now" }).click();
  await expect
    .element(screen.getByText("This chat can't be made any shorter just now."))
    .toBeVisible();
  await expect.element(screen.getByRole("button", { name: /^Chat options/ })).toHaveFocus();
});

test("a limit changed is this chat's, sent by name, and the panel has what holds then", async () => {
  const uses: Parameters<typeof chat>[0] = { tokens: 14_200 };
  const { sent, options } = await chat(uses, {
    answer: ({ type, key, value }) => {
      if (type === "set_thread_setting") {
        uses.limits = limitsOf({ at: { value: 60, source: "chat", tokens: 19_200 } });
        deliver(at(3, { type: "thread_setting_changed", thread_id: "thr_1", key, value }));
      }
      return null;
    },
  });
  const panel = await options();
  await panel.getByRole("button", { name: "Change limits" }).click();
  await panel.getByRole("textbox", { name: "Compact at, in percent" }).fill("60");
  await panel.getByRole("button", { name: "Save" }).click();
  await expect.element(panel.getByText("Compacts by itself at 19,200, the mark.")).toBeVisible();
  expect(sent).toEqual([
    { type: "set_thread_setting", thread_id: "thr_1", key: "compact:at", value: 60 },
  ]);
});

test("whoever may neither compact the chat nor change its limits is told of them alone", async () => {
  const { screen, box, options } = await chat(
    { tokens: 27_400, limits: off },
    { may: (action) => !/compact_thread|set_thread_setting/.test(action) },
  );
  await box.click();
  await expect.element(screen.getByText("This chat is 86% full.")).toBeVisible();
  const panel = await options();
  await expect.element(panel.getByText("27,400 of 32,000 tokens")).toBeVisible();
  expect(screen.getByRole("button", { name: /Compact now|Change limits/ }).elements()).toEqual([]);
});

test("a chat whose model doesn't count says so, offers Compact now, and has no ring or line", async () => {
  const { screen, box, options } = await chat({ tokens: 0, uncounted: true });
  await box.click();
  const panel = await options();
  await expect
    .element(
      panel.getByText(
        "The model that answered last didn't say how many tokens it used, so how full this chat is isn't known, and it isn't compacted by itself.",
      ),
    )
    .toBeVisible();
  await expect.element(panel.getByRole("button", { name: "Compact now" })).toBeVisible();
  expect(panel.element().textContent).not.toMatch(/\d+%|until this chat/);
  await userEvent.keyboard("{Escape}");
  const trigger = screen.getByRole("button", { name: /^Chat options/ });
  expect(trigger.element().textContent).not.toMatch(/full|compacted/);
});
