import type { Api, ThreadContext } from "@portalr/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { expect, onTestFinished, test, vi } from "vitest";
import { commands } from "vitest/browser";
import { render } from "vitest-browser-react";
import { ChatMeter, FAILED, LOADING, NEARLY, say } from "./chat-meter";

type Fill = ThreadContext["fill"];

/** What the server says of a chat, with a window of 10,000 tokens unless told. */
const context = (
  fill: Partial<Fill>,
  rest: Partial<ThreadContext> = {},
  window: Fill["window"] = { tokens: 10_000, source: "operator" },
): ThreadContext => ({
  fill: {
    basis: "measured",
    estimated_tokens: 0,
    fraction: null,
    used_tokens: null,
    window,
    ...fill,
  },
  ...rest,
});

const measured = (fraction: number, rest: Partial<ThreadContext> = {}) =>
  context({ fraction, used_tokens: Math.round(fraction * 10_000) }, rest);

const OF = "of what this model can read at once";

test.each([
  // measured, a known window: rounded so that 0% and 100% are only said of empty and full
  [measured(0.4), `About 40% ${OF}.`, 0.4],
  [measured(0.001), `Less than 1% ${OF}.`, 0.001],
  [measured(0.004), `Less than 1% ${OF}.`, 0.004],
  [measured(0.005), `About 1% ${OF}.`, 0.005],
  [measured(0.794), `About 79% ${OF}.`, 0.794],
  [measured(NEARLY), `Nearly full: about 80% ${OF}.`, NEARLY],
  [measured(0.92), `Nearly full: about 92% ${OF}.`, 0.92],
  [measured(0.994), `Nearly full: about 99% ${OF}.`, 0.994],
  [measured(0.995), `Nearly full: more than 99% ${OF}.`, 0.995],
  [measured(0.9999), `Nearly full: more than 99% ${OF}.`, 0.9999],
  [measured(1), `Full: all ${OF}.`, 1],
  [
    measured(1.003),
    "Over what this model can read at once, at just over 100% of it. The next message may fail.",
    1.003,
  ],
  [
    measured(1.2),
    "Over what this model can read at once, at about 120% of it. The next message may fail.",
    1.2,
  ],
  [measured(0), `None ${OF} is used.`, 0],
  // measured by another model
  [
    context({ basis: "other_model", fraction: 0.4, used_tokens: 4000 }, { measured_model: "deep" }),
    `About 40% ${OF}. Counted by deep, which counts differently.`,
    0.4,
  ],
  [
    context({ basis: "other_model", fraction: 0.9, used_tokens: 9000 }),
    `Nearly full: about 90% ${OF}. Counted by another model, which counts differently.`,
    0.9,
  ],
  // nothing sent yet: no figure, however much room there is
  [
    context({ basis: "not_measured", estimated_tokens: 30 }),
    "Nothing has been sent to this model yet, so there is nothing to measure. It can read about 10,000 tokens at once.",
    null,
  ],
  [
    context({ basis: "not_measured", estimated_tokens: 30 }, {}, { tokens: null, source: null }),
    "Nothing has been sent to this model yet, so there is nothing to measure. Its size isn't known.",
    null,
  ],
  // a model whose size isn't known: what the chat used, if it is known
  [
    context({ used_tokens: 3214 }, {}, { tokens: null, source: null }),
    "This model's size isn't known. The chat used about 3,214 tokens.",
    null,
  ],
  [
    context({ basis: "other_model", used_tokens: 3214 }, { measured_model: "fast" }, {}),
    "This model's size isn't known. The chat used about 3,214 tokens. Counted by fast, which counts differently.",
    null,
  ],
  [context({}, {}, {}), "This model's size isn't known. The chat used about 0 tokens.", null],
])("%#: a read says its own sentence", (read, sentence, fraction) => {
  expect(say(read)).toEqual({ sentence, fraction });
});

/** An API whose context read answers each of `answers` in turn, the last again, or refuses. */
function api(...answers: (ThreadContext | null)[]) {
  const GET = vi.fn(async (..._: unknown[]) => {
    const next = answers.length > 1 ? answers.shift() : answers[0];
    return next ? { data: next } : { data: undefined };
  });
  return { api: { artifactr: { GET } } as unknown as Api, GET };
}

function Meter({ read, running = false }: { read: Api; running?: boolean }) {
  const [client] = useState(() => new QueryClient());
  return (
    <QueryClientProvider client={client}>
      <ChatMeter
        place={{ api: read, tenant: "acme", workspace: "main" }}
        thread="thr_1"
        model={null}
        running={running}
        id="said"
      />
    </QueryClientProvider>
  );
}

test("while it is read the meter says so, and has no bar", async () => {
  const read = { artifactr: { GET: () => new Promise(() => undefined) } } as unknown as Api;
  const screen = await render(<Meter read={read} />);
  await expect.element(screen.getByText(LOADING)).toBeVisible();
  expect(screen.container.querySelector("[aria-hidden]")).toBeNull();
});

test("a read that fails says so, and has no bar", async () => {
  const screen = await render(<Meter read={api(null).api} />);
  await expect.element(screen.getByText(FAILED)).toBeVisible();
  expect(screen.container.querySelector("[aria-hidden]")).toBeNull();
});

test("a state with no figure has words only: nothing sent, an unknown size, an empty chat", async () => {
  for (const [read, sentence] of [
    [context({ basis: "not_measured" }), /^Nothing has been sent/],
    [context({ used_tokens: 10 }, {}, {}), /^This model's size isn't known/],
    [measured(0), /^None of what/],
  ] as const) {
    const screen = await render(<Meter read={api(read).api} />);
    await expect.element(screen.getByText(sentence)).toBeVisible();
    expect(screen.container.querySelector("[aria-hidden]")).toBeNull();
    await screen.unmount();
  }
});

test("a figure is its sentence, and a bar that is only its picture, which assistive technology skips", async () => {
  const screen = await render(<Meter read={api(measured(0.4)).api} />);
  await expect.element(screen.getByText(`About 40% ${OF}.`)).toBeVisible();
  const bar = screen.container.querySelector<HTMLElement>("[aria-hidden] > [style]");
  expect(bar?.style.transform).toBe("scaleX(0.4)");
  expect(screen.container.querySelector("[role], meter, [aria-live]")).toBeNull();
});

test("room is the kit's good and nearly full its bad, and a chat over fills the bar", async () => {
  const fills: string[] = [];
  for (const fraction of [0.4, 0.92, 1.4]) {
    const screen = await render(<Meter read={api(measured(fraction)).api} />);
    await expect.element(screen.getByText(/of what this model|Over what/)).toBeVisible();
    const bar = screen.container.querySelector<HTMLElement>("[aria-hidden] > [style]");
    fills.push(getComputedStyle(bar as HTMLElement).backgroundColor);
    expect(bar?.style.transform).toBe(`scaleX(${Math.min(1, fraction)})`);
    await screen.unmount();
  }
  const drawn = (name: string) => {
    const probe = document.createElement("span");
    probe.style.backgroundColor = `var(--${name})`;
    document.body.append(probe);
    onTestFinished(() => probe.remove());
    return getComputedStyle(probe).backgroundColor;
  };
  expect(fills).toEqual([drawn("good"), drawn("bad"), drawn("bad")]);
  expect(drawn("good")).not.toBe(drawn("bad"));
});

test("a run that ends while it is shown reads it again, and one still going doesn't", async () => {
  const { api: read, GET } = api(measured(0.4), measured(0.9));
  const screen = await render(<Meter read={read} running />);
  await expect.element(screen.getByText(/^About 40%/)).toBeVisible();
  await screen.rerender(<Meter read={read} running />);
  expect(GET).toHaveBeenCalledOnce();
  await screen.rerender(<Meter read={read} running={false} />);
  await expect.element(screen.getByText(/^Nearly full: about 90%/)).toBeVisible();
  expect(GET).toHaveBeenCalledTimes(2);
  await screen.rerender(<Meter read={read} running={false} />);
  expect(GET).toHaveBeenCalledTimes(2);
});

test("under forced colours the two fills are still two, the system's highlight and its text, with the bar's edge drawn", async () => {
  onTestFinished(() => commands.forcedColors(false));
  await commands.forcedColors(true);
  await expect.poll(() => matchMedia("(forced-colors: active)").matches).toBe(true);
  const fills: string[] = [];
  for (const fraction of [0.4, 0.92]) {
    const screen = await render(<Meter read={api(measured(fraction)).api} />);
    await expect.element(screen.getByText(/of what this model/)).toBeVisible();
    const bar = screen.container.querySelector<HTMLElement>(
      "[aria-hidden] > [style]",
    ) as HTMLElement;
    fills.push(getComputedStyle(bar).backgroundColor);
    expect(getComputedStyle(bar.parentElement as HTMLElement).borderTopColor).not.toBe(
      "rgba(0, 0, 0, 0)",
    );
    await screen.unmount();
  }
  expect(fills[0]).not.toBe(fills[1]);
});
