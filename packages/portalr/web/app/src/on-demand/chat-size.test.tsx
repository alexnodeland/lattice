import type { ThreadContext } from "@portalr/client";
import { Button, ChoiceList, Disclosure, glyphs, IconButton, Switch, TextField } from "@portalr/ui";
import { expect, onTestFinished, test, vi } from "vitest";
import { commands, page, userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { standing } from "../chat-standing";
import { limitsOf, sized } from "../test/size";
import {
  ChatLimits,
  ChatSize,
  FAILED,
  figure,
  LOADING,
  Nearing,
  notes,
  UNCOUNTED,
  unset,
  warning,
  whole,
} from "./chat-size";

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
  changed_tokens: 0,
  ...rest,
});

const measured = (fraction: number, rest: Partial<ThreadContext> = {}) =>
  context({ fraction, used_tokens: Math.round(fraction * 10_000) }, rest);

const OFFERED = [
  { id: "default", label: "Default" },
  { id: "deep", label: "Deep" },
];

const UNSENT: Partial<ThreadContext["fill"]> = { basis: "not_measured", used_tokens: null };
const filled = (read: ThreadContext, fill: Partial<ThreadContext["fill"]>): ThreadContext => ({
  ...read,
  fill: { ...read.fill, ...fill },
});
const UNCOUNTED_FILL: Partial<ThreadContext["fill"]> = {
  basis: "uncounted",
  used_tokens: null,
  estimated_tokens: 900,
};
const uncounted = (rest: Partial<ThreadContext> = {}): ThreadContext => ({
  ...filled(sized(0), UNCOUNTED_FILL),
  fraction_of_maximum: null,
  ...rest,
});
const off = (workspace = true) =>
  limitsOf({ auto: { value: false, source: workspace ? "chat" : "workspace", workspace } });
const endless = limitsOf({
  most: { value: null, source: null, ceiling: null },
  at: { tokens: null },
});

test.each([
  [sized(14_200), "14,200 of 32,000 tokens", "Compacts by itself at 25,600, the mark."],
  [
    filled(sized(14_200), { estimated_tokens: 30 }),
    "About 14,200 of 32,000 tokens",
    "Compacts by itself at 25,600, the mark.",
  ],
  [sized(26_000), "26,000 of 32,000 tokens", "It is compacted before its next answer."],
  [sized(32_000), "32,000 of 32,000 tokens", "It is full. It is compacted before its next answer."],
  [
    sized(33_000),
    "33,000 of 32,000 tokens",
    "Over the maximum: the next message may fail. It is compacted before its next answer.",
  ],
  [sized(14_200, off()), "14,200 of 32,000 tokens", "It isn't compacted by itself."],
  [sized(27_000, off()), "27,000 of 32,000 tokens", "Nearly full. It isn't compacted by itself."],
  [
    sized(14_200, off(false)),
    "14,200 of 32,000 tokens",
    "It isn't compacted by itself: that is off for this workspace.",
  ],
  [
    { ...filled(sized(14_200), { basis: "other_model" }), measured_model: "deep" },
    "14,200 of 32,000 tokens",
    "Counted by Deep, which counts differently. Compacts by itself at 25,600, the mark.",
  ],
  [
    { ...filled(sized(0), UNSENT), fraction_of_maximum: null },
    "Up to 32,000 tokens",
    "Nothing has been sent to a model yet. Compacts by itself at 25,600, the mark.",
  ],
  [
    { ...filled(sized(0, endless), UNSENT), fraction_of_maximum: null },
    "",
    "Nothing has been sent to a model yet. Compacts by itself at 80% of its maximum.",
  ],
  [
    sized(14_200, endless),
    "14,200 tokens",
    "The most this model can read isn't known. Compacts by itself at 80% of its maximum.",
  ],
  [
    sized(14_200, limitsOf({ unread: true })),
    "14,200 of 32,000 tokens",
    "Its limits couldn't be read, so it isn't compacted by itself just now.",
  ],
  // Counted by a model no longer offered, and by one the server doesn't name.
  [
    context({ basis: "other_model", fraction: 0.4, used_tokens: 4000 }, { measured_model: "gone" }),
    "4,000 of 10,000 tokens",
    "Counted by gone, which counts differently.",
  ],
  [
    context({ basis: "other_model", fraction: 0.9, used_tokens: 9000 }),
    "9,000 of 10,000 tokens",
    "Nearly full. Counted by another model, which counts differently.",
  ],
  // Just compacted: the last count, less an estimate of what was left out.
  [
    context({ fraction: 0.2, used_tokens: 2000, estimated_tokens: -5300 }),
    "About 2,000 of 10,000 tokens",
    "",
  ],
  // A server that tells no limits, of a chat at 40% and at 92%.
  [measured(0.4), "4,000 of 10,000 tokens", ""],
  [measured(0.92), "9,200 of 10,000 tokens", "Nearly full."],
  // Sent, and never counted: no size, and no word of when it is compacted, which it isn't.
  [uncounted(), "Up to 32,000 tokens", UNCOUNTED],
  [uncounted({ limits: limitsOf({ unread: true }) }), "Up to 32,000 tokens", UNCOUNTED],
  [uncounted({ limits: null }), "Up to 32,000 tokens", UNCOUNTED],
])("%#: the panel's figure, and what it says under the bar", (read, size, said) => {
  expect(figure(read)).toBe(size);
  expect(notes(read, OFFERED)).toBe(said);
});

test("what the colour says of little room, words say too", () => {
  for (const limits of [limitsOf(), off(), limitsOf({ unread: true })]) {
    for (let used = 0; used <= 40_000; used += 800) {
      const read = sized(used, limits);
      const words = /full|over the maximum/i;
      const { tight } = standing(read);
      expect([used, words.test(notes(read))]).toEqual([used, tight]);
    }
  }
});

test.each([
  [sized(14_200), null],
  [sized(23_300), "About 2,300 tokens until this chat is compacted."],
  [sized(25_600), "This chat is compacted before its next answer."],
  [sized(27_400, off()), "This chat is 86% full."],
  [sized(31_900, off()), "This chat is more than 99% full."],
  [sized(32_000, off()), "This chat is 100% full."],
  [sized(32_100, off()), "This chat is just over 100% full."],
])("%#: the line over the box, from ten points before the start", (read, line) => {
  expect(warning(standing(read))).toBe(line);
});

const meter = (read: ThreadContext) => (
  <ChatSize
    size={{ read, failed: false }}
    offered={[]}
    compacting={null}
    onCompact={undefined}
    onLimits={undefined}
    parts={{ Button }}
  />
);

test("a state with no figure has words only: nothing sent, an unknown size, an empty chat", async () => {
  for (const [read, words] of [
    [context({ basis: "not_measured" }), /^Nothing has been sent/],
    [context({ used_tokens: 10 }, {}, {}), /^10 tokens/],
    [measured(0), /^0 of 10,000/],
  ] as const) {
    const screen = await render(meter(read));
    await expect.element(screen.getByText(words)).toBeVisible();
    expect(screen.container.querySelector("[aria-hidden]")).toBeNull();
    await screen.unmount();
  }
});

test("a chat whose model doesn't count says so in words, with no figure, bar or mark", async () => {
  const screen = await render(meter(uncounted()));
  const words =
    "The model that answered last didn't say how many tokens it used, so how full this chat is isn't known, and it isn't compacted by itself.";
  await expect.element(screen.getByText(words)).toBeVisible();
  expect(UNCOUNTED).toBe(words);
  expect(screen.container.textContent).not.toMatch(/\d+%|About \d|of 32,000/);
  expect(screen.container.querySelector("[aria-hidden], [data-mark]")).toBeNull();
});

test("the bar is only the figure's picture, which assistive technology skips", async () => {
  const screen = await render(meter(measured(0.4)));
  await expect.element(screen.getByText("4,000 of 10,000 tokens")).toBeVisible();
  const bar = screen.container.querySelector<HTMLElement>("[aria-hidden] > div > [style]");
  expect(bar?.style.transform).toBe("scaleX(0.4)");
  expect(screen.container.querySelector("[role], meter, [aria-live]")).toBeNull();
});

test("room is the kit's good and nearly full its bad, and a chat over fills the bar", async () => {
  const fills: string[] = [];
  for (const fraction of [0.4, 0.92, 1.4]) {
    const screen = await render(meter(measured(fraction)));
    await expect.element(screen.getByText(/of 10,000 tokens/)).toBeVisible();
    const bar = screen.container.querySelector<HTMLElement>("[aria-hidden] > div > [style]");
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

test("under forced colours the two fills are still two, the system's highlight and its text, with the bar's edge drawn", async () => {
  onTestFinished(() => commands.forcedColors(false));
  await commands.forcedColors(true);
  await expect.poll(() => matchMedia("(forced-colors: active)").matches).toBe(true);
  const fills: string[] = [];
  for (const fraction of [0.4, 0.92]) {
    const screen = await render(meter(measured(fraction)));
    await expect.element(screen.getByText(/of 10,000 tokens/)).toBeVisible();
    const bar = screen.container.querySelector<HTMLElement>(
      "[aria-hidden] > div > [style]",
    ) as HTMLElement;
    fills.push(getComputedStyle(bar).backgroundColor);
    expect(getComputedStyle(bar.parentElement as HTMLElement).borderTopColor).not.toBe(
      "rgba(0, 0, 0, 0)",
    );
    await screen.unmount();
  }
  expect(fills[0]).not.toBe(fills[1]);
});

test("the bar's mark is where the chat is compacted by itself, and there is none where it isn't", async () => {
  const marked = async (read: ThreadContext) => {
    const screen = await render(meter(read));
    const mark = screen.container.querySelector<HTMLElement>("[data-mark]")?.style.left;
    await screen.unmount();
    return mark;
  };
  expect(await marked(sized(9000, limitsOf({ at: { value: 60, tokens: 19_200 } })))).toBe("60%");
  expect(await marked(sized(9000, off()))).toBeUndefined();
  expect(await marked(measured(0.4))).toBe("80%");
});

const PARTS = {
  Button,
  ChoiceList,
  Disclosure,
  IconButton,
  Switch,
  TextField,
  back: glyphs.chevronLeft,
};

test("the panel says the size, and offers what the reader may do, where there is anything to do it to", async () => {
  const onCompact = vi.fn();
  const onLimits = vi.fn();
  const size = (read: ThreadContext | undefined, may = true, failed = false) => (
    <ChatSize
      size={{ read, failed }}
      offered={OFFERED}
      compacting={null}
      onCompact={may ? onCompact : undefined}
      onLimits={may ? onLimits : undefined}
      parts={PARTS}
    />
  );
  const screen = await render(size(sized(14_200)));
  const region = screen.getByRole("region", { name: "Chat size" });
  await expect.element(region.getByText("14,200 of 32,000 tokens")).toBeVisible();
  await region.getByRole("button", { name: "Compact now" }).click();
  await region.getByRole("button", { name: "Change limits" }).click();
  expect([onCompact.mock.calls.length, onLimits.mock.calls.length]).toEqual([1, 1]);
  const buttons = () => region.getByRole("button").elements().length;
  // Nothing was sent, so there is nothing to compact; and a server that tells no limits sets none.
  await screen.rerender(size(filled(sized(0), UNSENT)));
  expect(buttons()).toBe(1);
  await screen.rerender(size(measured(0.4)));
  expect(buttons()).toBe(1);
  // Sent and never counted: compacting when asked still works, and its size is no reason not to.
  await screen.rerender(size(uncounted()));
  expect(region.getByRole("button", { name: "Compact now" }).elements()).toHaveLength(1);
  expect(buttons()).toBe(2);
  await screen.rerender(size(sized(14_200), false));
  expect(buttons()).toBe(0);
  await screen.rerender(size(undefined));
  await expect.element(region.getByText(LOADING)).toBeVisible();
  expect(buttons()).toBe(0);
  await screen.rerender(size(undefined, true, true));
  await expect.element(region.getByText(FAILED)).toBeVisible();
});

test("the line has Compact only where nothing else makes room, and how it went in its place", async () => {
  const onCompact = vi.fn();
  const onRest = vi.fn();
  const line = (
    read: ThreadContext | undefined,
    compacting: Parameters<typeof Nearing>[0]["compacting"] = null,
    may = true,
  ) => (
    <Nearing
      stands={read && standing(read)}
      compacting={compacting}
      onCompact={may ? onCompact : undefined}
      onRest={onRest}
      parts={PARTS}
    />
  );
  const screen = await render(line(sized(23_300)));
  const said = screen.getByRole("status");
  await expect.element(said).toHaveTextContent("About 2,300 tokens until this chat is compacted.");
  expect(screen.getByRole("button").elements()).toHaveLength(0);
  await screen.rerender(line(sized(27_400, off()), null, false));
  await expect.element(said).toHaveTextContent("This chat is 86% full.");
  expect(screen.getByRole("button").elements()).toHaveLength(0);

  await screen.rerender(line(sized(27_400, off())));
  await screen.getByRole("button", { name: "Compact now" }).click();
  expect(onCompact).toHaveBeenCalledOnce();
  await screen.rerender(line(sized(27_400, off()), "doing"));
  await expect.element(said).toHaveTextContent("Compacting the chat. It may take a minute.");
  await expect.element(screen.getByRole("button", { name: "Compact now" })).toHaveFocus();
  // Refused, it can be asked for again; the button keeps the focus all the while.
  await screen.rerender(line(sized(27_400, off()), "refused"));
  await expect.element(said).toHaveTextContent("The chat wasn't compacted: the server refused it.");
  await expect.element(screen.getByRole("button", { name: "Compact now" })).toHaveFocus();
  expect(onRest).not.toHaveBeenCalled();
  // Done, the button goes, and the focus it had goes to the words; what was said stays said.
  await screen.rerender(line(undefined, "done"));
  await expect.element(said).toHaveTextContent("The chat was compacted.");
  expect(screen.getByRole("button").elements()).toHaveLength(0);
  expect(onRest).toHaveBeenCalledOnce();
});

test("a focus that is elsewhere by the time a compaction is done stays there", async () => {
  const onRest = vi.fn();
  const line = (compacting: "doing" | "done" | null) => (
    <>
      <Nearing
        stands={standing(sized(27_400, off()))}
        compacting={compacting}
        onCompact={() => undefined}
        onRest={onRest}
        parts={PARTS}
      />
      <input aria-label="Elsewhere" />
    </>
  );
  const screen = await render(line(null));
  await screen.getByRole("button", { name: "Compact now" }).click();
  await screen.rerender(line("doing"));
  await screen.getByRole("textbox").click();
  await screen.rerender(line("done"));
  await expect.element(screen.getByText("The chat was compacted.")).toBeVisible();
  expect(onRest).not.toHaveBeenCalled();
});

test.each([
  ["32000", 32_000],
  [" 32,000 ", 32_000],
  ["32.000", 32_000],
  ["32 000", 32_000],
  ["1,048,576", 1_048_576],
  ["80", 80],
  // A decimal isn't a thousand, and nothing is guessed.
  ["32.5", null],
  ["3,2000", null],
  ["32k", null],
  ["-5", null],
  ["", null],
])("%j is read as %j", (written, number) => {
  expect(whole(written)).toBe(number);
});

test("why a limit wasn't saved names the most it may be, where that is why", () => {
  const refused = (rejection: object) => ({ outcome: "refused", result: { rejection } }) as never;
  expect(unset({ outcome: "closed" } as never)).toMatch(/the connection closed/);
  expect(unset(refused({ type: "forbidden" }))).toMatch(/the server refused it/);
  expect(unset({ outcome: "refused" } as never)).toMatch(/the server refused it/);
  expect(unset(refused({ reason: "above_ceiling", ceiling: 16_000 }))).toBe(
    "The most it can be is 16,000 now.",
  );
  expect(unset(refused({ reason: "above_ceiling", ceiling: false }))).toBe(
    "It is off for this workspace now.",
  );
});

type Limits = Parameters<typeof ChatLimits>[0]["limits"];

/** The limits' form, what it sent, and what the server says of each. */
async function form(limits: Limits, answer: (key: string) => object = () => ({ outcome: "done" })) {
  await page.viewport(420, 800);
  const sent: Record<string, unknown>[] = [];
  const onBack = vi.fn();
  const screen = await render(
    <ChatLimits
      limits={limits}
      name="Deep"
      onSet={async (command) => {
        const { type, ...rest } = command;
        expect(type).toBe("set_thread_setting");
        sent.push(rest);
        return answer(command.key) as never;
      }}
      onBack={onBack}
      parts={PARTS}
    />,
  );
  const save = screen.getByRole("button", { name: "Save" });
  return {
    ...{ screen, sent, onBack, save },
    most: screen.getByRole("textbox", { name: "Most tokens with Deep" }),
    at: screen.getByRole("textbox", { name: "Compact at, in percent" }),
    itself: screen.getByRole("switch", { name: "Compact by itself" }),
  };
}

test("the form starts on what holds, says whose each is, and sends only what was changed", async () => {
  const { screen, sent, onBack, save, most, at, itself } = await form(
    limitsOf({ at: { value: 70, source: "starter", tokens: 22_400 } }),
  );
  await expect.element(screen.getByRole("button", { name: "Back to the options" })).toHaveFocus();
  await expect.element(most).toHaveValue("32,000");
  await expect
    .element(most)
    .toHaveAccessibleDescription("Up to 32,000. The most this model can read.");
  await expect.element(itself).toBeChecked();
  await expect.element(itself).toHaveAccessibleDescription("From this workspace's settings.");
  await expect.element(at).toHaveValue("70");
  await expect
    .element(at)
    .toHaveAccessibleDescription(
      "That is 22,400 tokens. From the settings of whoever started this chat.",
    );
  // Nothing of its own, so nothing to follow the settings again for.
  expect(screen.getByRole("button", { name: /^Follow/ }).elements()).toHaveLength(0);
  await most.fill("16 000");
  await expect.element(at).toHaveAccessibleDescription(/^That is 11,200 tokens\./);
  await save.click();
  await expect.poll(() => onBack.mock.calls.length).toBe(1);
  expect(sent).toEqual([{ key: "context-max", model: "default", value: 16_000 }]);
});

test("Enter saves, and nothing changed sends nothing", async () => {
  const { sent, onBack, most } = await form(limitsOf());
  await most.click();
  await userEvent.keyboard("{Enter}");
  await expect.poll(() => onBack.mock.calls.length).toBe(1);
  expect(sent).toEqual([]);
});

test("turned off, the start goes and isn't sent; turned on with an earlier start, both are", async () => {
  const first = await form(limitsOf());
  await first.at.fill("nonsense");
  await first.itself.click();
  await expect.element(first.at).not.toBeInTheDocument();
  await first.save.click();
  await expect.poll(() => first.sent).toEqual([{ key: "compact:auto", value: false }]);
  await first.screen.unmount();
  const again = await form(off());
  await expect.element(again.at).not.toBeInTheDocument();
  await again.itself.click();
  await again.at.fill("60");
  await again.save.click();
  await expect
    .poll(() => again.sent)
    .toEqual([
      { key: "compact:auto", value: true },
      { key: "compact:at", value: 60 },
    ]);
});

test("what can't be is said under its field, and nothing is sent", async () => {
  const { screen, sent, onBack, save, most, at } = await form(limitsOf());
  await most.fill("64,000");
  await at.fill("90");
  await save.click();
  await expect.element(screen.getByText("The most it can be is 32,000.")).toBeVisible();
  await expect.element(most).toBeInvalid();
  await expect.element(screen.getByText("Write a whole number from 20 to 80.")).toBeVisible();
  await most.fill("lots");
  await at.fill("19");
  await save.click();
  await expect.element(screen.getByText("Write a whole number of tokens.")).toBeVisible();
  await expect.element(at).toBeInvalid();
  await most.fill("0");
  await save.click();
  await expect.element(most).toBeInvalid();
  expect([sent, onBack.mock.calls]).toEqual([[], []]);
});

test("one the server doesn't take says why under its own field, and the others are saved", async () => {
  const { screen, sent, onBack, save, most, at, itself } = await form(
    limitsOf({ at: { value: 60, tokens: 19_200 } }),
    (key) =>
      key === "compact:at"
        ? { outcome: "done" }
        : {
            outcome: "refused",
            result: {
              rejection: {
                reason: "above_ceiling",
                ceiling: key === "context-max" ? 8000 : false,
              },
            },
          },
  );
  await most.fill("16,000");
  await at.fill("50");
  await save.click();
  await expect.element(screen.getByText("The most it can be is 8,000 now.")).toBeVisible();
  await expect.element(at).toBeValid();
  expect(sent.map(({ key }) => key)).toEqual(["context-max", "compact:at"]);
  await itself.click();
  await save.click();
  await expect
    .element(screen.getByRole("alert").getByText("It is off for this workspace now."))
    .toBeVisible();
  expect(onBack).not.toHaveBeenCalled();
});

test("each of this chat's own can follow the settings again, one at a time", async () => {
  const own = { source: "chat" } as const;
  const limits = limitsOf({
    most: { value: 16_000, ...own },
    auto: own,
    at: { value: 60, ...own },
  });
  const { screen, sent, onBack } = await form(limits);
  for (const what of ["the most tokens", "compacting by itself", "where it starts"]) {
    await screen.getByRole("button", { name: `Follow the settings for ${what}` }).click();
  }
  await expect.poll(() => onBack.mock.calls.length).toBe(3);
  expect(sent).toEqual([
    { key: "context-max", model: "default", value: null },
    { key: "compact:auto", value: null },
    { key: "compact:at", value: null },
  ]);
});

test("how it is compacted is chosen by what each way does, and is the chat's own until it follows the settings", async () => {
  const { screen, sent, onBack, save } = await form(limitsOf());
  const line = screen.getByRole("button", { name: /^How it is compacted/ });
  await expect.element(line).toHaveTextContent("How it is compactedNewest part whole");
  const means = screen.getByText("What is older is summarized. From this workspace's settings.");
  await expect.element(means).toBeVisible();
  const ways = screen.getByRole("radiogroup", { name: "How it is compacted" });
  expect(ways.elements()).toHaveLength(0);
  await line.click();
  // The choices say it now, so it isn't said twice.
  await expect.element(means).not.toBeInTheDocument();
  await expect.element(ways.getByRole("radio", { name: "Newest part whole" })).toBeChecked();
  const words = ways.getByRole("radio", { name: "Nothing summarized" });
  await expect
    .element(words)
    .toHaveAccessibleDescription(
      "Only old tool results are left out, so the chat can still fill up.",
    );
  await words.click();
  await expect.element(line).toHaveTextContent("How it is compactedNothing summarized");
  expect(sent).toEqual([]);
  await save.click();
  await expect.poll(() => onBack.mock.calls.length).toBe(1);
  expect(sent).toEqual([{ key: "compact:how", value: "words" }]);
  await screen.unmount();
  const own = await form({
    ...limitsOf(),
    compact_how: { value: "fade", source: "chat", workspace: "newest" },
  });
  await expect
    .element(own.screen.getByRole("button", { name: /^How it is compacted/ }))
    .toHaveTextContent("How it is compactedFading with age");
  await own.screen
    .getByRole("button", { name: "Follow the settings for how it is compacted" })
    .click();
  await expect.poll(() => own.sent).toEqual([{ key: "compact:how", value: null }]);
});

test("how much stays as it is is with the ways, within its limits, and is the chat's own until it follows the settings", async () => {
  const { screen, sent, onBack, save } = await form(limitsOf());
  const line = screen.getByRole("button", { name: /^How it is compacted/ });
  const newest = screen.getByRole("textbox", { name: "Newest part, in percent" });
  expect(newest.elements()).toHaveLength(0);
  await line.click();
  await expect.element(newest).toHaveValue("40");
  await expect
    .element(newest)
    .toHaveAccessibleDescription(
      "How much of the chat stays as it is. From this workspace's settings.",
    );
  for (const wrong of ["9", "61", "half", ""]) {
    await newest.fill(wrong);
    await save.click();
    await expect
      .element(newest)
      .toHaveAccessibleDescription(/Write a whole number from 10 to 60\./);
  }
  expect(sent).toEqual([]);
  // Folded again, it is opened by what is wrong in it.
  await line.click();
  await expect.poll(() => newest.elements()).toEqual([]);
  await save.click();
  await expect.element(newest).toBeVisible();
  await newest.fill("25");
  await save.click();
  await expect.poll(() => onBack.mock.calls.length).toBe(1);
  expect(sent).toEqual([{ key: "compact:keep", value: 25 }]);
  await screen.unmount();

  const own = await form({
    ...limitsOf(),
    compact_keep: { value: 25, source: "chat", workspace: 40 },
  });
  // Folded, it is said where it is the chat's own, and whose the way is stays the way's.
  await expect
    .element(
      own.screen.getByText(
        "What is older is summarized. From this workspace's settings. The newest 25% stays as it is, as set for this chat.",
      ),
    )
    .toBeVisible();
  await own.screen.getByRole("button", { name: /^How it is compacted/ }).click();
  await own.screen.getByRole("button", { name: "Follow the settings for the newest part" }).click();
  await expect.poll(() => own.sent).toEqual([{ key: "compact:keep", value: null }]);
});

test("a share the server doesn't take opens the part it is in, and says why", async () => {
  const { screen, onBack, save } = await form(limitsOf(), () => ({ outcome: "closed" }));
  const line = screen.getByRole("button", { name: /^How it is compacted/ });
  const newest = screen.getByRole("textbox", { name: "Newest part, in percent" });
  await line.click();
  await newest.fill("30");
  await line.click();
  await save.click();
  await expect
    .element(newest)
    .toHaveAccessibleDescription(/That wasn't saved: the connection closed\./);
  await expect.element(newest).toHaveValue("30");
  expect(onBack).not.toHaveBeenCalled();
});

test("a way the server doesn't take says why under the choice", async () => {
  const { screen, onBack, save } = await form(limitsOf(), () => ({ outcome: "closed" }));
  await screen.getByRole("button", { name: /^How it is compacted/ }).click();
  await screen.getByRole("radio", { name: "Fading with age" }).click();
  await save.click();
  await expect
    .element(screen.getByRole("alert"))
    .toHaveTextContent("That wasn't saved: the connection closed.");
  await expect.element(screen.getByRole("radio", { name: "Fading with age" })).toBeChecked();
  expect(onBack).not.toHaveBeenCalled();
});

test("a workspace that has it off can't be gone past, and a model with no name has no maximum to set", async () => {
  const { screen, itself, most } = await form({ ...off(false), model: null });
  await expect.element(itself).toBeDisabled();
  await expect.element(itself).toHaveAccessibleDescription("It is off for this workspace.");
  await expect.element(most).not.toBeInTheDocument();
  await screen.unmount();
  // No maximum anyone knows of: none need be written, and any may be.
  const open = await form(endless);
  await expect.element(open.most).toHaveValue("");
  await expect.element(open.most).not.toHaveAccessibleDescription(/Up to/);
  await open.save.click();
  await expect.poll(() => open.onBack.mock.calls.length).toBe(1);
  await open.most.fill("200,000");
  await open.save.click();
  await expect
    .poll(() => open.sent)
    .toEqual([{ key: "context-max", model: "default", value: 200_000 }]);
});
