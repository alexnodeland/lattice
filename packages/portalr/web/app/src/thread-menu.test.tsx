import type { Api, ThreadContext } from "@portalr/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import axe from "axe-core";
import { useState } from "react";
import { expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { type Fill, ThreadMenu } from "./thread-menu";

const done = { outcome: "done", result: { seq: 1 } } as never;

const FORTY: ThreadContext = {
  fill: {
    basis: "measured",
    estimated_tokens: 0,
    fraction: 0.4,
    used_tokens: 4000,
    window: { tokens: 10_000, source: "operator" },
  },
};

/** An api whose context read answers `read`, and counts the asking; `null` refuses it. */
function api(read: ThreadContext | null = FORTY) {
  const GET = vi.fn(async (..._: unknown[]) => (read ? { data: read } : { data: undefined }));
  return { api: { artifactr: { GET } } as unknown as Api, GET };
}

const fillOf = (read: Api, rest: Partial<Fill> = {}): Fill => ({
  api: read,
  tenant: "acme",
  workspace: "main",
  thread: "thr_1",
  model: null,
  running: false,
  ...rest,
});

/** The menu, over a query client the test keeps, and a way to change what it measures. */
function Menu({
  fill,
  share = vi.fn(),
  restrict = vi.fn(),
}: {
  fill: Fill;
  share?: () => void;
  restrict?: () => Promise<never>;
}) {
  const [client] = useState(() => new QueryClient());
  return (
    <QueryClientProvider client={client}>
      <ThreadMenu restricted={false} onRestrict={restrict} onShare={share} fill={fill} />
    </QueryClientProvider>
  );
}

test("the menu offers what may be done: sharing, and restricting by whether it is", async () => {
  const share = vi.fn();
  const restrict = vi.fn(async () => done);
  const screen = await render(<Menu fill={fillOf(api().api)} share={share} restrict={restrict} />);
  await screen.getByRole("button", { name: "Thread actions" }).click();
  await screen.getByRole("menuitem", { name: "Restrict" }).click();
  expect(restrict).toHaveBeenCalledOnce();
  await screen.getByRole("button", { name: "Thread actions" }).click();
  await screen.getByRole("menuitem", { name: "Share…" }).click();
  expect(share).toHaveBeenCalledOnce();
});

test("a restricted thread's item lifts it, and a refusal is said", async () => {
  const screen = await render(
    <QueryClientProvider client={new QueryClient()}>
      <ThreadMenu
        restricted
        onRestrict={async () => ({ outcome: "refused", status: 403, reasons: ["not yours"] })}
        onShare={null}
        fill={fillOf(api().api)}
      />
    </QueryClientProvider>,
  );
  await screen.getByRole("button", { name: "Thread actions" }).click();
  await expect.element(screen.getByRole("menuitem", { name: "Share…" })).not.toBeInTheDocument();
  await screen.getByRole("menuitem", { name: "Lift restriction" }).click();
  await expect.element(screen.getByRole("alert")).toHaveTextContent("That wasn't done: not yours");
});

test("someone who may do nothing sees no menu", async () => {
  const screen = await render(
    <ThreadMenu restricted={null} onRestrict={vi.fn()} onShare={null} fill={fillOf(api().api)} />,
  );
  await expect.element(screen.getByRole("button")).not.toBeInTheDocument();
});

test("a viewer who may do nothing has no menu to open, so no read of how full the chat is", async () => {
  const { api: read, GET } = api();
  await render(
    <ThreadMenu restricted={null} onRestrict={vi.fn()} onShare={null} fill={fillOf(read)} />,
  );
  expect(GET).not.toHaveBeenCalled();
});

test("how full the chat is is read as the menu opens, for the model the next message asks for, and not before", async () => {
  const { api: read, GET } = api();
  const screen = await render(<Menu fill={fillOf(read, { model: "deep" })} />);
  await expect.element(screen.getByRole("button", { name: "Thread actions" })).toBeVisible();
  expect(GET).not.toHaveBeenCalled();
  await screen.getByRole("button", { name: "Thread actions" }).click();
  await expect
    .element(screen.getByText("About 40% of what this model can read at once."))
    .toBeVisible();
  expect(GET).toHaveBeenCalledOnce();
  expect(GET.mock.calls[0]).toEqual([
    null,
    "/workspaces/{workspace_id}/threads/{thread_id}/context",
    {
      headers: { "X-Tenant": "acme" },
      params: { path: { workspace_id: "main", thread_id: "thr_1" }, query: { model: "deep" } },
    },
  ]);
  // The menu stays what it was: its items, and the figure above them.
  const menu = screen.getByRole("menu");
  await expect.element(menu.getByRole("menuitem")).toHaveLength(2);
  expect(menu.element().querySelector("[aria-hidden] > [style]")).not.toBeNull();
  // Announced as the menu opens: the menu is described by the sentence.
  const said = menu.element().getAttribute("aria-describedby") ?? "";
  expect(document.getElementById(said)?.textContent).toBe(
    "About 40% of what this model can read at once.",
  );
  const { violations } = await axe.run(menu.element(), { resultTypes: ["violations"] });
  expect(violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.failureSummary}`))).toEqual([]);
  // Nothing in it takes the arrow keys: the first arrow goes to an item.
  await userEvent.keyboard("{ArrowDown}");
  await expect.element(menu.getByRole("menuitem", { name: "Share…" })).toHaveFocus();
});

test("each time the menu opens it asks again, and a run that ends while it is open asks once more", async () => {
  const { api: read, GET } = api();
  const screen = await render(<Menu fill={fillOf(read)} />);
  await screen.getByRole("button", { name: "Thread actions" }).click();
  await expect.element(screen.getByText(/^About 40%/)).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("menu")).not.toBeInTheDocument();
  await screen.getByRole("button", { name: "Thread actions" }).click();
  await expect.element(screen.getByText(/^About 40%/)).toBeVisible();
  expect(GET).toHaveBeenCalledTimes(2);
  await screen.rerender(<Menu fill={fillOf(read, { running: true })} />);
  expect(GET).toHaveBeenCalledTimes(2);
  await screen.rerender(<Menu fill={fillOf(read, { running: false })} />);
  await expect.poll(() => GET.mock.calls.length).toBe(3);
  // Closed, a run's end asks nothing.
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("menu")).not.toBeInTheDocument();
  await screen.rerender(<Menu fill={fillOf(read, { running: true })} />);
  await screen.rerender(<Menu fill={fillOf(read, { running: false })} />);
  expect(GET).toHaveBeenCalledTimes(3);
});

test("a read that is refused says so in the menu, and the menu still works", async () => {
  const share = vi.fn();
  const screen = await render(<Menu fill={fillOf(api(null).api)} share={share} />);
  await screen.getByRole("button", { name: "Thread actions" }).click();
  await expect.element(screen.getByText("How full this chat is couldn't be read.")).toBeVisible();
  await screen.getByRole("menuitem", { name: "Share…" }).click();
  expect(share).toHaveBeenCalledOnce();
});
