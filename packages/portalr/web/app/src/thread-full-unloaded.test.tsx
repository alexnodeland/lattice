/** The card of a full chat can't be loaded, as offline: the composer still says why, in a sentence. */

import { afterEach, expect, test, vi } from "vitest";
import { open } from "./test/app";
import { serve, WORLD } from "./test/notes";

vi.mock(import("./posting"), async (original) => ({
  ...(await original()),
  loadFull: () => Promise.reject(new TypeError("Failed to fetch dynamically imported module")),
}));

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

test("a full chat whose card doesn't load is said by the composer, which keeps the words", async () => {
  const { screen } = await open(
    "/t/acme/w/notes/threads/thr_1",
    serve,
    (command) =>
      command.type === "post_message"
        ? { type: "invalid_state", message: "thread thr_1 is full", reason: "thread_full" }
        : null,
    WORLD,
  );
  const box = screen.getByRole("textbox", { name: "Message" });
  await box.fill("What is left?");
  await screen.getByRole("button", { name: "Send", exact: true }).click();
  await expect
    .element(screen.getByText("That wasn't sent: this chat doesn't have room for it."))
    .toBeVisible();
  await expect.element(box).toHaveValue("What is left?");
});
