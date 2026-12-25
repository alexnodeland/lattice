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

const OFFERED = [
  { id: "default", label: "Default" },
  { id: "deep", label: "Deep" },
];

test.each([
  // measured, a known window: the exact figures, and a share that says 0% and 100% only of empty and full
  [measured(0.4), "4,000 of 10,000 tokens used (40%).", 0.4],
  [measured(0.001), "10 of 10,000 tokens used (less than 1%).", 0.001],
  [measured(0.005), "50 of 10,000 tokens used (1%).", 0.005],
  [measured(0.794), "7,940 of 10,000 tokens used (79%).", 0.794],
  [measured(NEARLY), "Nearly full: 8,000 of 10,000 tokens used (80%).", NEARLY],
  [measured(0.994), "Nearly full: 9,940 of 10,000 tokens used (99%).", 0.994],
  [measured(0.995), "Nearly full: 9,950 of 10,000 tokens used (more than 99%).", 0.995],
  [measured(1), "Full: 10,000 of 10,000 tokens used (100%).", 1],
  [
    measured(1.003),
    "Over the maximum: 10,030 of 10,000 tokens (just over 100%). The next message may fail.",
    1.003,
  ],
  [
    measured(1.2),
    "Over the maximum: 12,000 of 10,000 tokens (120%). The next message may fail.",
    1.2,
  ],
  [measured(0), "0 of 10,000 tokens used (0%).", 0],
  // some of it said since the last request: an estimate, and said to be one
  [
    context({ fraction: 0.4, used_tokens: 4000, estimated_tokens: 12 }),
    "About 4,000 of 10,000 tokens used (40%).",
    0.4,
  ],
  // just compacted: the last count, less an estimate of what was left out
  [
    context({ fraction: 0.2, used_tokens: 2000, estimated_tokens: -5300 }),
    "About 2,000 of 10,000 tokens used (20%).",
    0.2,
  ],
  [
    context({ fraction: 0.9, used_tokens: 9000, estimated_tokens: 12 }),
    "Nearly full: about 9,000 of 10,000 tokens used (90%).",
    0.9,
  ],
  // measured by another model
  [
    context({ basis: "other_model", fraction: 0.4, used_tokens: 4000 }, { measured_model: "gone" }),
    "4,000 of 10,000 tokens used (40%). Counted by gone, which counts differently.",
    0.4,
  ],
  [
    context({ basis: "other_model", fraction: 0.9, used_tokens: 9000 }),
    "Nearly full: 9,000 of 10,000 tokens used (90%). Counted by another model, which counts differently.",
    0.9,
  ],
  // nothing sent yet: no figure, but the maximum
  [
    context({ basis: "not_measured", estimated_tokens: 30 }),
    "Nothing has been sent to a model yet. This one can read up to 10,000 tokens.",
    null,
  ],
  [
    context({ basis: "not_measured", estimated_tokens: 30 }, {}, { tokens: null, source: null }),
    "Nothing has been sent to a model yet. The most this one can read isn't known.",
    null,
  ],
  // a model whose size isn't known: what the chat used, if it is known
  [
    context({ used_tokens: 3214 }, {}, { tokens: null, source: null }),
    "3,214 tokens used. The most this model can read isn't known.",
    null,
  ],
  [
    context({ used_tokens: 3214, estimated_tokens: 9 }, {}, {}),
    "About 3,214 tokens used. The most this model can read isn't known.",
    null,
  ],
  [context({}, {}, {}), "0 tokens used. The most this model can read isn't known.", null],
])("%#: a read says its own sentence", (read, sentence, fraction) => {
  expect(say(read)).toEqual({ sentence, fraction });
});

test.each([
  [measured(0.4), "4,000 of 10,000 tokens used (40%) with Default."],
  [measured(0.4, { model: "deep" }), "4,000 of 10,000 tokens used (40%) with Deep."],
  [measured(0.4, { model: "gone" }), "4,000 of 10,000 tokens used (40%)."],
  [
    measured(1.2, { model: "deep" }),
    "Over the maximum: 12,000 of 10,000 tokens (120%) with Deep. The next message may fail.",
  ],
  [
    context({ basis: "other_model", fraction: 0.4, used_tokens: 4000 }, { measured_model: "deep" }),
    "4,000 of 10,000 tokens used (40%) with Default. Counted by Deep, which counts differently.",
  ],
  [
    context({ basis: "not_measured" }, { model: "deep" }),
    "Nothing has been sent to a model yet. Deep can read up to 10,000 tokens.",
  ],
  [
    context({ used_tokens: 3214 }, { model: "deep" }, {}),
    "3,214 tokens used. The most Deep can read isn't known.",
  ],
])(
  "%#: where there is a choice of models, the sentence names the one it is for",
  (read, sentence) => {
    expect(say(read, OFFERED).sentence).toBe(sentence);
  },
);

test("one model is no choice, and isn't named", () => {
  expect(say(measured(0.4), OFFERED.slice(0, 1)).sentence).toBe(
    "4,000 of 10,000 tokens used (40%).",
  );
});

test("the model is named by the label its picker shows, once the models are read", async () => {
  const { api: read } = api(measured(0.4, { model: "deep" }));
  const GET = vi.fn(async () => ({ data: { models: OFFERED } }));
  const screen = await render(<Meter read={{ ...read, portalr: { GET } } as unknown as Api} />);
  await expect
    .element(screen.getByText("4,000 of 10,000 tokens used (40%) with Deep."))
    .toBeVisible();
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
    [context({ used_tokens: 10 }, {}, {}), /^10 tokens used/],
    [measured(0), /^0 of 10,000/],
  ] as const) {
    const screen = await render(<Meter read={api(read).api} />);
    await expect.element(screen.getByText(sentence)).toBeVisible();
    expect(screen.container.querySelector("[aria-hidden]")).toBeNull();
    await screen.unmount();
  }
});

test("a figure is its sentence, and a bar that is only its picture, which assistive technology skips", async () => {
  const screen = await render(<Meter read={api(measured(0.4)).api} />);
  await expect.element(screen.getByText("4,000 of 10,000 tokens used (40%).")).toBeVisible();
  const bar = screen.container.querySelector<HTMLElement>("[aria-hidden] > [style]");
  expect(bar?.style.transform).toBe("scaleX(0.4)");
  expect(screen.container.querySelector("[role], meter, [aria-live]")).toBeNull();
});

test("room is the kit's good and nearly full its bad, and a chat over fills the bar", async () => {
  const fills: string[] = [];
  for (const fraction of [0.4, 0.92, 1.4]) {
    const screen = await render(<Meter read={api(measured(fraction)).api} />);
    await expect.element(screen.getByText(/of 10,000 tokens/)).toBeVisible();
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
  await expect.element(screen.getByText(/^4,000 of 10,000/)).toBeVisible();
  await screen.rerender(<Meter read={read} running />);
  expect(GET).toHaveBeenCalledOnce();
  await screen.rerender(<Meter read={read} running={false} />);
  await expect.element(screen.getByText(/^Nearly full: 9,000 of 10,000/)).toBeVisible();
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
    await expect.element(screen.getByText(/of 10,000 tokens/)).toBeVisible();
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
