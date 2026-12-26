import type { Api, Artifactr, OfferedModel } from "@portalr/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";
import { DEFAULT, remembered, useChatModel } from "./chat-model";
import { AnsweredBy, about, ChatOptions } from "./chat-options";

const MODELS: readonly OfferedModel[] = [
  { id: "default", label: "Default", family: "", local: false, reasoning: false },
  { id: "fast", label: "Fast", family: "", local: false, reasoning: false },
  { id: "deep", label: "Deep", family: "anthropic", local: false, reasoning: true },
];

/** An API whose models' read answers `listed`, or refuses; what it was asked; and no chat's size. */
function api(listed: readonly OfferedModel[] | null) {
  const asked: unknown[] = [];
  const GET = vi.fn(async (_command: null, _path: string, init: unknown) => {
    asked.push(init);
    return listed === null ? { data: undefined } : { data: { models: listed } };
  });
  const nothing = { GET: async () => ({ data: undefined }) };
  return { api: { portalr: { GET }, artifactr: nothing } as unknown as Api, asked };
}

const withQueries = (children: ReactNode) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    {children}
  </QueryClientProvider>
);

/** The options as a chat's page holds them, in the box's form, and the model a message would name. */
function Chat({
  read,
  thread = "thr_1",
  running = false,
  mode = "edit",
  onMode,
}: {
  read: Api;
  thread?: string;
  running?: boolean;
  mode?: Artifactr.Thread["mode"];
  onMode?: () => Promise<{ outcome: "done" }>;
}) {
  const [asked, setAsked] = useState(false);
  const place = { api: read, tenant: "acme", workspace: "main" };
  const models = useChatModel(place, thread, asked);
  return (
    <form>
      <output>{models.model ?? "none named"}</output>
      <ChatOptions
        place={place}
        thread={thread}
        models={models}
        running={running}
        mode={mode}
        live
        onMode={onMode}
        onOpen={() => setAsked(true)}
      />
    </form>
  );
}

type Screen = Awaited<ReturnType<typeof render>>;

/** The choices, opened. */
async function choices(screen: Screen) {
  await screen.getByRole("button", { name: /^Chat options/ }).click();
  const panel = screen.getByRole("dialog", { name: "Chat options" });
  await expect.element(panel).toBeVisible();
  return panel;
}

const named = (screen: Screen) => screen.container.querySelector("output")?.textContent;

afterEach(() => localStorage.clear());

test("the models are read as the choices open, start on the default, and the control says the one chosen", async () => {
  const { api: read, asked } = api(MODELS);
  const screen = await render(withQueries(<Chat read={read} />));
  await expect.element(screen.getByRole("button", { name: "Chat options" })).toBeVisible();
  expect(asked).toEqual([]);
  const panel = await choices(screen);
  const group = panel.getByRole("radiogroup", { name: "Model" });
  await expect.element(group.getByRole("radio", { name: "Default" })).toBeChecked();
  expect(asked).toEqual([
    { headers: { "X-Tenant": "acme" }, params: { query: { workspace: "main" } } },
  ]);
  expect(named(screen)).toBe("none named");
  await group.getByRole("radio", { name: "Deep" }).click();
  await expect.poll(() => named(screen)).toBe("deep");
  await expect
    .element(screen.getByRole("button", { name: "Chat options: Deep" }))
    .toBeInTheDocument();
  await group.getByRole("radio", { name: "Default" }).click();
  await expect.poll(() => named(screen)).toBe("none named");
});

test("the panel is over the whole box, at its end, so that what is written stays in view", async () => {
  await page.viewport(1280, 900);
  const screen = await render(
    withQueries(
      <div className="px-8 pt-150">
        <Chat read={api(MODELS).api} />
      </div>,
    ),
  );
  const panel = await choices(screen);
  const box = (screen.container.querySelector("form") as HTMLFormElement).getBoundingClientRect();
  await expect
    .poll(() => panel.element().getBoundingClientRect().bottom)
    .toBeLessThanOrEqual(box.top);
  expect(Math.round(panel.element().getBoundingClientRect().right)).toBe(Math.round(box.right));
});

test("each chat remembers its own model here, and names it before the models are read", async () => {
  const first = await render(withQueries(<Chat read={api(MODELS).api} />));
  await (await choices(first)).getByRole("radio", { name: "Fast" }).click();
  expect(remembered("thr_1")).toBe("fast");
  expect(remembered("thr_2")).toBeNull();
  await first.unmount();
  const again = await render(withQueries(<Chat read={api(MODELS).api} />));
  expect(named(again)).toBe("fast");
  await expect.element((await choices(again)).getByRole("radio", { name: "Fast" })).toBeChecked();
  await again.unmount();
  const other = await render(withQueries(<Chat read={api(MODELS).api} thread="thr_2" />));
  await expect
    .element((await choices(other)).getByRole("radio", { name: "Default" }))
    .toBeChecked();
});

test("another chat shown in the same page has its own model, not the last one's", async () => {
  const { api: read } = api(MODELS);
  const client = new QueryClient();
  const at = (thread: string) => (
    <QueryClientProvider client={client}>
      <Chat read={read} thread={thread} />
    </QueryClientProvider>
  );
  const screen = await render(at("thr_1"));
  await (await choices(screen)).getByRole("radio", { name: "Fast" }).click();
  await expect.poll(() => named(screen)).toBe("fast");
  await screen.rerender(at("thr_2"));
  expect(named(screen)).toBe("none named");
});

test("a remembered model the workspace no longer allows is the default's", async () => {
  localStorage.setItem("portalr:model:thr_1", "gone");
  const screen = await render(withQueries(<Chat read={api(MODELS).api} />));
  const panel = await choices(screen);
  await expect.element(panel.getByRole("radio", { name: "Default" })).toBeChecked();
  expect(named(screen)).toBe("none named");
});

test("a workspace that leaves the default out starts on the first model it allows", async () => {
  const screen = await render(withQueries(<Chat read={api(MODELS.slice(1)).api} />));
  const panel = await choices(screen);
  await expect.element(panel.getByRole("radio", { name: "Fast" })).toBeChecked();
  expect(named(screen)).toBe("fast");
});

test("one model, or none that could be read, is no choice, and names none", async () => {
  for (const listed of [MODELS.slice(0, 1), null]) {
    localStorage.setItem("portalr:model:thr_1", "deep");
    const { api: read, asked } = api(listed);
    const screen = await render(withQueries(<Chat read={read} />));
    const panel = await choices(screen);
    await expect.poll(() => asked).toHaveLength(1);
    await expect.poll(() => named(screen)).toBe("none named");
    expect(panel.getByRole("radiogroup", { name: "Model" }).elements()).toHaveLength(0);
    await expect
      .element(screen.getByRole("button", { name: "Chat options" }))
      .toHaveAccessibleName("Chat options");
    await screen.unmount();
  }
});

test("while a turn runs the model is fixed, and the panel says why", async () => {
  const screen = await render(withQueries(<Chat read={api(MODELS).api} running />));
  const group = (await choices(screen)).getByRole("radiogroup", { name: "Model" });
  await expect.element(group.getByRole("radio", { name: "Fast" })).toBeDisabled();
  await expect
    .element(group)
    .toHaveAccessibleDescription("The turn that is running keeps its model.");
});

test("that the agent asks first is said by the control, and changed in the panel where the reader may", async () => {
  const onMode = vi.fn(async () => ({ outcome: "done" as const }));
  const screen = await render(
    withQueries(<Chat read={api(MODELS).api} mode="suggest" onMode={onMode} />),
  );
  await expect
    .element(screen.getByRole("button", { name: "Chat options: Asks first" }))
    .toBeVisible();
  const panel = await choices(screen);
  await expect
    .element(screen.getByRole("button", { name: "Chat options: Default Asks first" }))
    .toBeInTheDocument();
  await panel.getByRole("radio", { name: "Go ahead" }).click();
  expect(onMode).toHaveBeenCalledWith("edit");
  await screen.unmount();
  const reader = await render(withQueries(<Chat read={api(MODELS).api} mode="suggest" />));
  const read = await choices(reader);
  await expect.element(read.getByRole("radio", { name: "Ask me" })).toBeChecked();
  await expect.element(read.getByRole("radio", { name: "Go ahead" })).toBeDisabled();
});

test("a model's line says what is known of it, and nothing where nothing is", () => {
  const model = { id: "other", label: "Other", family: "x", local: false, reasoning: false };
  expect(about(model)).toBeUndefined();
  expect(about({ ...model, id: "fast" })).toBe("Small and quick");
  expect(about({ ...model, id: DEFAULT, local: true })).toBe(
    "The workspace's default, runs locally",
  );
  expect(about({ ...model, reasoning: true })).toBe("Thinks before it answers");
});

const run = (asked?: string, model?: string, usage: object | null = { model: "claude-sonnet" }) =>
  ({ asked, model, live: { usage } }) as unknown as Artifactr.Run;

test("a turn that answered with another model than it asked for says so, quietly", async () => {
  const screen = await render(<AnsweredBy offered={MODELS} run={run("deep")} />);
  await expect
    .element(screen.getByText("Deep wasn't used: answered by claude-sonnet"))
    .toBeVisible();
  await screen.rerender(<AnsweredBy offered={[]} run={run("deep", undefined, null)} />);
  await expect
    .element(screen.getByText("deep wasn't used: answered by the default model"))
    .toBeVisible();
  await screen.rerender(<AnsweredBy offered={MODELS} run={run("deep", "deep")} />);
  expect(screen.container.textContent).toBe("");
});
