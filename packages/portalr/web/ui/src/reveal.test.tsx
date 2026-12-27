import type { Artifactr } from "@portalr/client";
import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import { Message, Messages } from "./chat";
import { Revealing, saidAt } from "./reveal";
import { axeViolations } from "./test/axe";
import { RunSteps } from "./tool-call";

const post = (content: string, seq: number): Artifactr.Message => ({
  id: `msg_${seq}`,
  seq,
  actor: { kind: "agent", name: "Assistant", thread_id: "thr_1" },
  content,
  kind: "message",
  runId: null,
  feedback: [],
});

const call = (returnedAt: number | undefined, result = "Done."): Artifactr.Tool => ({
  name: "read_artifact",
  status: "ok",
  args: "{}",
  result,
  argsCut: false,
  resultCut: false,
  seq: 1,
  ...(returnedAt !== undefined && { returnedAt }),
});

const LONG = Array.from({ length: 60 }, (_, at) => `line ${at + 1}`).join("\n\n");

test("a message is where a search names it by its place in the log, and the page may focus it", async () => {
  const screen = await render(
    <Messages>
      <Message message={post("Hello", 7)} author="Assistant" />
    </Messages>,
  );
  const item = screen.container.querySelector(`#${saidAt(7)}`) as HTMLElement;
  expect(item.tagName).toBe("LI");
  item.focus();
  expect(document.activeElement).toBe(item);
  // Marked, it wears the focus ring's line and the wash, which are more than a colour.
  item.dataset.found = "";
  expect(getComputedStyle(item).outlineStyle).toBe("solid");
  expect(getComputedStyle(item).outlineWidth).toBe("2px");
  delete item.dataset.found;
  expect(getComputedStyle(item).outlineStyle).not.toBe("solid");
  // A message being sent has no place yet, and is no one else's.
  await screen.rerender(
    <Messages>
      <Message message={post("Hello", 7)} author="You" sending />
    </Messages>,
  );
  expect(screen.container.querySelector(`#${saidAt(7)}`)).toBeNull();
  expect(await axeViolations(screen.container)).toEqual([]);
});

test("a long message that holds what was found opens whole, and one that doesn't stays folded", async () => {
  const screen = await render(
    <Revealing value={{ seq: 3, nonce: 1 }}>
      <Messages>
        <Message message={post(LONG, 3)} author="Assistant" />
        <Message message={post(LONG, 4)} author="Other" />
      </Messages>
    </Revealing>,
  );
  // Only the other is still folded.
  await expect
    .poll(() => screen.getByRole("button", { name: "Show the whole message" }).elements().length)
    .toBe(1);
});

test("a group of calls unfurls to the call that has the result, and that call opens to it", async () => {
  const screen = await render(
    <Revealing value={{ seq: 12, nonce: 1 }}>
      <ul>
        <RunSteps
          tools={[
            ["reveal_a", call(11, "The rate was 3%.")],
            ["reveal_b", call(12, "The rate is 4.5%.")],
          ]}
        />
      </ul>
    </Revealing>,
  );
  await expect.element(screen.getByRole("list", { name: "Tool calls" })).toBeVisible();
  const found = screen.container.querySelector(`#${saidAt(12)}`) as HTMLElement;
  expect(found.tagName).toBe("LI");
  expect(screen.container.querySelector(`#${saidAt(11)}`)).not.toBeNull();
  // Its result is there to read; the call before it is shut.
  await expect.element(screen.getByText("The rate is 4.5%.").first()).toBeVisible();
  await expect.element(screen.getByText("The rate was 3%.")).not.toBeVisible();
  expect(await axeViolations(screen.container)).toEqual([]);
});

test("a group nothing was found in stays shut, and a call that never returned has no place", async () => {
  const screen = await render(
    <Revealing value={{ seq: 99, nonce: 1 }}>
      <ul>
        <RunSteps tools={[["reveal_c", call(undefined)]]} />
      </ul>
    </Revealing>,
  );
  expect(screen.getByRole("list", { name: "Tool calls" }).elements()).toHaveLength(0);
  expect(screen.container.querySelector("[id^='said-']")).toBeNull();
});

test("being sent to the same place again opens it again", async () => {
  const group = [["reveal_d", call(21)]] as const;
  const screen = await render(
    <Revealing value={null}>
      <ul>
        <RunSteps tools={group} />
      </ul>
    </Revealing>,
  );
  expect(screen.getByRole("list", { name: "Tool calls" }).elements()).toHaveLength(0);
  await screen.rerender(
    <Revealing value={{ seq: 21, nonce: 1 }}>
      <ul>
        <RunSteps tools={group} />
      </ul>
    </Revealing>,
  );
  await expect.element(screen.getByRole("list", { name: "Tool calls" })).toBeVisible();
  await screen.getByRole("button", { name: /tool call/ }).click();
  expect(screen.getByRole("list", { name: "Tool calls" }).elements()).toHaveLength(0);
  await screen.rerender(
    <Revealing value={{ seq: 21, nonce: 2 }}>
      <ul>
        <RunSteps tools={group} />
      </ul>
    </Revealing>,
  );
  await expect.element(screen.getByRole("list", { name: "Tool calls" })).toBeVisible();
});
