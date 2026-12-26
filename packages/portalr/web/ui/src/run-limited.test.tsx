import { expect, test, vi } from "vitest";
import { render } from "vitest-browser-react";
import { Messages } from "./chat";
import { RunLimited } from "./run-limited";

test("a turn that reached its limit says so, with the number, and that its work is kept", async () => {
  const screen = await render(
    <Messages>
      <RunLimited limit={50} />
    </Messages>,
  );
  await expect
    .element(
      screen.getByText(
        "This turn reached its limit of 50 requests to the model. What it did is kept.",
      ),
    )
    .toBeVisible();
  expect(screen.getByRole("button", { name: "Go on" }).elements()).toHaveLength(0);
  expect(screen.getByRole("note").elements()).toHaveLength(1);
});

test("a limit the log doesn't give is said without a number", async () => {
  const screen = await render(
    <Messages>
      <RunLimited limit={null} />
    </Messages>,
  );
  await expect
    .element(
      screen.getByText(
        "This turn reached its limit of requests to the model. What it did is kept.",
      ),
    )
    .toBeVisible();
});

test("the chat's latest turn can be gone on with", async () => {
  const onGoOn = vi.fn(async () => ({ outcome: "done" }) as const);
  const screen = await render(
    <Messages>
      <RunLimited limit={50} onGoOn={onGoOn} />
    </Messages>,
  );
  await screen.getByRole("button", { name: "Go on" }).click();
  expect(onGoOn).toHaveBeenCalledOnce();
});
