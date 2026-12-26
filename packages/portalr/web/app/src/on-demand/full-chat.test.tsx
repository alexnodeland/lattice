import type { Api } from "@portalr/client";
import { Alert, Button } from "@portalr/ui";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, test, vi } from "vitest";
import { render } from "vitest-browser-react";
import { advice, FullChat, type Refusal, why } from "./full-chat";

const refusal = (change: Partial<Refusal> = {}): Refusal => ({
  model: null,
  used_tokens: 122_000,
  message_tokens: 1500,
  reply_tokens: 8000,
  maximum_tokens: 128_000,
  needed_tokens: 131_500,
  ceiling_tokens: 200_000,
  compacting: true,
  ways: ["compact", "raise_maximum", "turn_on_automatic"],
  ...change,
});

test.each<[string, Partial<Refusal>, string | undefined, string]>([
  [
    "a full chat",
    {},
    "Fast",
    "This chat is full: 122,000 of 128,000 tokens used with Fast, and your message and a reply take about 9,500 more. It wasn't sent.",
  ],
  [
    "a message too long for what is left, where a shorter one would fit",
    { used_tokens: 20_000, message_tokens: 112_000 },
    undefined,
    "This chat doesn't have room for your message: 20,000 of 128,000 tokens used, and it and a reply take about 120,000 more. It wasn't sent.",
  ],
])("%s says why the message wasn't sent", (_case, change, name, said) => {
  expect(why(refusal(change), name)).toBe(said);
});

const ASK = "Someone who may change this chat can make room in it.";
test.each<[string, Partial<Refusal>, boolean, string]>([
  ["the buttons say it all", {}, false, ""],
  ["there is a choice of models", {}, true, "Another model may read more."],
  [
    "a shorter message would fit",
    { used_tokens: 20_000, message_tokens: 112_000 },
    true,
    "A shorter message would fit. Another model may read more.",
  ],
  ["compacting would do, and isn't this person's to ask", { ways: [] }, false, ASK],
  ["raising it would do", { ways: [], compacting: false }, false, ASK],
  ["the most isn't known", { ways: [], compacting: false, ceiling_tokens: null }, false, ASK],
  [
    "nothing in this chat would do",
    { ways: [], compacting: false, ceiling_tokens: 128_000 },
    false,
    "",
  ],
])("where %s, the advice is what no button does", (_case, change, choice, said) => {
  expect(advice(refusal(change), choice)).toBe(said);
});

/** An API that offers these models. */
const api = (...labels: string[]) =>
  ({
    portalr: {
      GET: async () => ({
        data: {
          models: labels.map((label) => ({
            ...{ id: label.toLowerCase(), label, family: "" },
            ...{ local: false, reasoning: false, window: null },
          })),
        },
      }),
    },
  }) as unknown as Api;

type Ended = Awaited<ReturnType<Parameters<typeof FullChat>[0]["onRoom"]>>;

/** The card, with what its commands were and what it told the page. */
async function card(
  change: Partial<Refusal> = {},
  { ends = { outcome: "done" }, models = ["Default"] }: { ends?: Ended; models?: string[] } = {},
) {
  let end: () => void = () => undefined;
  const onRoom = vi.fn(() => new Promise<Ended>((resolve) => (end = () => resolve(ends))));
  const onDone = vi.fn();
  const queries = new QueryClient();
  const drawn = (changed = false) => (
    <QueryClientProvider client={queries}>
      <FullChat
        refusal={refusal(change)}
        changed={changed}
        place={{ api: api(...models), tenant: "acme", workspace: "notes" }}
        onRoom={onRoom}
        onDone={onDone}
        newChat={<a href="#new">New chat</a>}
        parts={{ Alert, Button }}
      />
    </QueryClientProvider>
  );
  const screen = await render(drawn());
  return { screen, onRoom, onDone, end: () => end(), change: () => screen.rerender(drawn(true)) };
}

test("each way the server names is a button, in its order, and a new chat is always one", async () => {
  const { screen } = await card({ ways: ["raise_maximum"] }, { models: ["Default", "Fast"] });
  const alert = screen.getByRole("alert");
  await expect
    .element(alert.getByText(/tokens used with Default, .* Another model may read more\.$/))
    .toBeVisible();
  await expect.element(screen.getByRole("link", { name: "New chat" })).toBeVisible();
  expect(
    screen
      .getByRole("button")
      .elements()
      .map((button) => button.textContent),
  ).toEqual(["Raise the maximum to 200,000"]);
});

test.each([
  ["Compact", { type: "compact_thread" }, "The chat was compacted. Send your message again."],
  [
    "Raise the maximum to 200,000",
    { type: "set_thread_setting", key: "context-max", model: "fast", value: 200_000 },
    "The maximum was raised. Send your message again.",
  ],
  [
    "Turn on automatic compaction",
    { type: "set_thread_setting", key: "compact:auto", value: true },
    "Automatic compaction is on for this chat. Send your message again: room is made before it is answered.",
  ],
])(
  "%s sends its command, and says once it is done that the message can go",
  async (name, command, said) => {
    const { screen, onRoom, onDone, end, change } = await card({ model: "fast" });
    await screen.getByRole("button", { name }).click();
    expect(onRoom).toHaveBeenCalledExactlyOnceWith(command);
    // One at a time.
    for (const button of screen.getByRole("button").elements()) {
      await expect.element(button).toBeDisabled();
    }
    // Its own event, ahead of its answer, isn't someone else's change.
    await change();
    await expect.element(screen.getByRole("alert")).toBeVisible();
    end();
    await expect.element(screen.getByRole("status")).toHaveTextContent(said);
    expect(onDone).toHaveBeenCalledOnce();
    expect(screen.getByRole("button").elements()).toHaveLength(0);
  },
);

test("compacting says that it may take a while", async () => {
  const { screen, end } = await card();
  const wait = screen.getByText("Compacting the chat. It may take a minute.");
  expect(wait.elements()).toHaveLength(0);
  await screen.getByRole("button", { name: "Compact" }).click();
  await expect.element(wait).toBeVisible();
  end();
});

test("where the most isn't known, the maximum is raised as far as the message needs", async () => {
  const { screen, onRoom } = await card({ ceiling_tokens: null, model: "fast" });
  await screen.getByRole("button", { name: "Raise the maximum to 131,500" }).click();
  expect(onRoom).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ value: 131_500 }));
});

const refused = (type?: string): Ended => ({
  outcome: "refused",
  ...(type && { result: { rejection: { type } } }),
});
test.each<[string, string, Ended, string]>([
  [
    "nothing more to leave out",
    "Compact",
    refused("invalid_state"),
    "This chat couldn't be compacted any further just now.",
  ],
  [
    "a refusal of another kind",
    "Compact",
    refused("forbidden"),
    "That wasn't done: the server refused it.",
  ],
  [
    "a refusal without a reason",
    "Turn on automatic compaction",
    refused(),
    "That wasn't done: the server refused it.",
  ],
  [
    "a connection closed",
    "Compact",
    { outcome: "closed" },
    "That wasn't done: the connection closed.",
  ],
])("%s is said, and the other ways stay", async (_case, name, ends, said) => {
  const { screen, onDone, end, change } = await card({}, { ends });
  await screen.getByRole("button", { name }).click();
  end();
  await expect.element(screen.getByText(said)).toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Compact" })).toBeEnabled();
  expect(onDone).not.toHaveBeenCalled();
  // Someone else makes room after all.
  await change();
  await expect
    .element(screen.getByRole("status"))
    .toHaveTextContent(
      "This chat has changed since, and may have room now. Send your message again.",
    );
});
