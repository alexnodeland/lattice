/** The chat's commands on its page (portalr ADR-0116): each does what its control does. */

import { afterEach, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { type Answer, open, type Serve } from "./test/app";
import { type Limits, limitsOf, sized } from "./test/size";

const at = (seq: number, event: unknown) => ({
  ...{ type: "event", seq, id: `evt_${seq}`, ts: "2026-10-20T00:00:00Z", workspace_id: "notes" },
  ...{ actor: { kind: "user", id: "alice" }, event },
});
const LOG = [
  at(1, { type: "thread_created", thread_id: "thr_1", title: "Launch" }),
  at(2, { type: "message_posted", thread_id: "thr_1", message_id: "m1", content: "Plan it" }),
  at(3, { type: "thread_created", thread_id: "thr_2", title: "Another" }),
];
type Command = Parameters<Answer>[0] & Readonly<Record<string, unknown>>;

/** The chat's page, its words focused, over a server that answers a limit's change with `answer`. */
async function chat({
  limits = limitsOf(),
  answer = () => null,
  may = () => true,
}: {
  limits?: Limits | null;
  answer?: (command: Command) => ReturnType<Answer>;
  may?: (action: string) => boolean;
} = {}) {
  const sent: Command[] = [];
  const serve: Serve = async (request, path) => {
    if (path === "/grantr/v1/checks") {
      const asked: { action: string }[] = await request.json();
      return Response.json(asked.map(({ action }) => may(action)));
    }
    if (
      path === "/artifactr/v1/workspaces/notes/threads/thr_1/context" ||
      path.endsWith("/thr_2/context")
    ) {
      return Response.json({ ...sized(14_200, limits ?? undefined), ...(!limits && { limits }) });
    }
    return path === "/portalr/v1/models"
      ? Response.json({ models: [] })
      : path.startsWith("/grantr/v1/tenants/acme/")
        ? Response.json([])
        : undefined;
  };
  const { screen, router } = await open(
    "/t/acme/w/notes/threads/thr_1",
    serve,
    (command) => {
      sent.push(command);
      return answer(command);
    },
    { artifactrLog: LOG },
  );
  const words = screen.getByRole("textbox", { name: "Message" });
  const run = async (line: string) => {
    await words.fill(line);
    await userEvent.keyboard("{Enter}");
  };
  return { screen, router, sent, words, run };
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

test("/compact compacts the chat with what to keep in mind, and the line over the box says how it went", async () => {
  const { screen, sent, run } = await chat();
  await run("/compact keep every date");
  await expect.element(screen.getByText("The chat was compacted.")).toBeVisible();
  await run("/compact");
  await expect.poll(() => sent.length).toBe(2);
  expect(sent).toEqual([
    { type: "compact_thread", thread_id: "thr_1", note: "keep every date" },
    { type: "compact_thread", thread_id: "thr_1" },
  ]);
});

test.for([
  ["invalid_state", "This chat can't be made any shorter just now."],
  ["forbidden", "The chat wasn't compacted: the server refused it."],
] as const)(
  "/compact that comes to nothing keeps its note, to try again: %s",
  async ([answer, why]) => {
    const { screen, words, run } = await chat({ answer: () => answer });
    await run("/compact keep every date");
    await expect.element(screen.getByText(why)).toBeVisible();
    await expect.element(words).toHaveValue("/compact keep every date");
  },
);

test("/compact on a connection that closes is a draft, there once it is connected again", async () => {
  const { screen, run } = await chat({ answer: () => "close" });
  await run("/compact keep every date");
  await expect.element(screen.getByRole("button", { name: "Connect now" })).toBeVisible();
  expect(Object.values({ ...sessionStorage })).toContain("/compact keep every date");
});

test("/context shows the chat's size alone, and closed, the words have the focus again", async () => {
  const { screen, words, run } = await chat();
  await run("/context");
  const panel = screen.getByRole("dialog", { name: "Chat options" });
  await expect.element(panel.getByText("14,200 of 32,000 tokens")).toBeVisible();
  expect(panel.getByRole("radio").elements()).toHaveLength(0);
  await userEvent.keyboard("{Escape}");
  await expect.element(panel).not.toBeInTheDocument();
  await expect.element(words).toHaveFocus();
  // From its own button it has every choice, as ever.
  await screen.getByRole("button", { name: /^Chat options/ }).click();
  await expect.element(panel.getByRole("radio").first()).toBeVisible();
});

test("what a command opened is closed in another chat", async () => {
  const { screen, router, run } = await chat();
  await run("/context");
  const panel = screen.getByRole("dialog", { name: "Chat options" });
  await expect.element(panel).toBeVisible();
  await router.navigate({
    to: "/t/$tenant/w/$workspace/threads/$thread",
    params: { tenant: "acme", workspace: "notes", thread: "thr_2" },
  });
  await expect.element(screen.getByRole("heading", { name: "Another" })).toBeInTheDocument();
  await expect.element(panel).not.toBeInTheDocument();
});

test("/autocompact alone opens the limits", async () => {
  const { screen, run } = await chat();
  await run("/autocompact");
  await expect.element(screen.getByRole("textbox", { name: /^Most tokens/ })).toBeVisible();
});

test.for([
  ["200k", 200_000, "200,000"],
  ["1M", 1_000_000, "1,000,000"],
  ["16,000", 16_000, "16,000"],
] as const)(
  "/autocompact %s is the most this chat may use with the model in use",
  async ([given, value, written]) => {
    const { screen, sent, words, run } = await chat();
    await run(`/autocompact ${given}`);
    await expect
      .element(screen.getByText(`This chat may now use up to ${written} tokens with this model.`))
      .toBeVisible();
    await expect.element(words).toHaveValue("");
    const { model } = limitsOf();
    expect(sent).toEqual([
      { type: "set_thread_setting", thread_id: "thr_1", key: "context-max", model, value },
    ]);
  },
);

test("/autocompact auto follows the settings again, where the chat had a maximum of its own", async () => {
  const own = await chat({
    limits: limitsOf({ most: { source: "chat" }, auto: { value: false, source: "chat" } }),
  });
  await own.run("/autocompact auto");
  await expect
    .element(
      own.screen.getByText(
        "This chat's maximum follows the settings again. It isn't compacted by itself.",
      ),
    )
    .toBeVisible();
  expect(own.sent).toMatchObject([{ key: "context-max", value: null }]);
});

test("/autocompact auto in a chat that already follows them changes nothing", async () => {
  const { screen, sent, run } = await chat();
  await run("/autocompact Auto");
  await expect
    .element(screen.getByText("This chat's maximum already follows the settings."))
    .toBeVisible();
  expect(sent).toEqual([]);
});

test.for([
  ["what isn't a number", "plenty", {}, "Write a number of tokens, such as 200k, or auto."],
  ["none", "0k", {}, "Write a number of tokens, such as 200k, or auto."],
  [
    "limits nobody knows",
    "200k",
    { limits: null },
    "That wasn't saved: this chat's limits aren't known.",
  ],
  [
    "a model the server has no name for",
    "200k",
    { limits: limitsOf({ model: null }) },
    "That wasn't saved: this model can't have a maximum.",
  ],
  [
    "more than it may be",
    "200k",
    {
      answer: () => ({
        type: "invalid_state",
        message: "no",
        reason: "above_ceiling",
        ceiling: 32_000,
      }),
    },
    "The most it can be is 32,000 now.",
  ],
] as const)("/autocompact keeps its words and says why: %s", async ([, given, server, why]) => {
  const { screen, words, run } = await chat(server as Parameters<typeof chat>[0]);
  await run(`/autocompact ${given}`);
  await expect.element(screen.getByText(why)).toBeVisible();
  await expect.element(words).toHaveValue(`/autocompact ${given}`);
});

test("who may neither compact nor set a limit is offered the size and the search alone", async () => {
  const { screen, sent, words, run } = await chat({
    may: (action) => !/compact_thread|set_thread_setting/.test(action),
  });
  await words.fill("/");
  await expect.element(screen.getByRole("option")).toHaveLength(2);
  expect(
    screen
      .getByRole("option")
      .elements()
      .map((option) => option.textContent),
  ).toEqual([expect.stringContaining("/search"), expect.stringContaining("/context")]);
  await run("/compact");
  await expect.element(screen.getByText("You can't use /compact in this chat.")).toBeVisible();
  expect(sent).toEqual([]);
});

test("/search opens the search of what was said in the chat, with the words after it", async () => {
  const { screen, sent, run } = await chat();
  await run("/search invoice rates");
  const dialog = screen.getByRole("dialog", { name: "Search this chat" });
  await expect.element(dialog).toBeVisible();
  await expect.element(dialog.getByRole("searchbox")).toHaveValue("invoice rates");
  expect(sent).toEqual([]);
  // The message box is left empty, as the command is no message.
  await userEvent.keyboard("{Escape}");
  await run("/search");
  await expect.element(dialog.getByRole("searchbox")).toHaveValue("invoice rates");
});

test("who may not read what was said in the chat can't use /search", async () => {
  const { screen, run } = await chat({ may: (action) => action !== "artifactr:read_history" });
  await run("/search invoice");
  await expect.element(screen.getByText("You can't use /search in this chat.")).toBeVisible();
  await expect
    .element(screen.getByRole("dialog", { name: "Search this chat" }))
    .not.toBeInTheDocument();
});
