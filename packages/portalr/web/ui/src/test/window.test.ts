import { expect, onTestFinished, test, vi } from "vitest";
import { commands, page } from "vitest/browser";
import { keepWindow, WINDOW } from "./window";
import { windowIsKept } from "./window-kept";

/** What `keepWindow` is given by Vitest, as far as it uses it. */
function context(now: { width: number; height: number } | null) {
  const setViewportSize = vi.fn(async () => undefined);
  return { setViewportSize, page: { viewportSize: () => now, setViewportSize } };
}

test("a frame that fits the window leaves it alone, one as large as it too", async () => {
  const fits = context({ width: 1280, height: 3600 });
  // Vitest's context has more in it than the command reads of it.
  await keepWindow(fits as never, { width: 414, height: 896 });
  await keepWindow(fits as never, { width: 1280, height: 3600 });
  expect(fits.setViewportSize).not.toHaveBeenCalled();
});

test("a frame the window can't hold fails, saying what to change, and resizes nothing", async () => {
  const small = context({ width: 1280, height: 3600 });
  await expect(keepWindow(small as never, { width: 1440, height: 900 })).rejects.toThrow(
    "a frame of 1440×900 is larger than the window (1280×3600): make WINDOW or PHONE_WINDOW",
  );
  await expect(keepWindow(small as never, { width: 900, height: 4000 })).rejects.toThrow(
    "900×4000",
  );
  const unknown = context(null);
  await expect(keepWindow(unknown as never, { width: 414, height: 896 })).rejects.toThrow(
    "unknown",
  );
  expect(small.setViewportSize).not.toHaveBeenCalled();
  expect(unknown.setViewportSize).not.toHaveBeenCalled();
});

test("the window keeps its size across two page.viewport calls, while the frame's follows them", () =>
  windowIsKept(WINDOW));

/** Where the pointer last moved to in the frame, in the frame's own coordinates. */
function lastPointer() {
  const seen = { x: -1, y: -1 };
  const note = (event: MouseEvent) => {
    seen.x = event.clientX;
    seen.y = event.clientY;
  };
  document.addEventListener("mousemove", note);
  onTestFinished(() => document.removeEventListener("mousemove", note));
  return seen;
}

test("pointerAway goes to the frame's far corner, not the window's", async () => {
  onTestFinished(() => page.viewport(414, 896));
  await page.viewport(500, 400);
  const seen = lastPointer();
  await commands.pointerAway();
  await expect.poll(() => [seen.x, seen.y]).toEqual([499, 399]);
});

test("pointAt with nothing to point at lets go at the frame's far corner", async () => {
  onTestFinished(() => page.viewport(414, 896));
  await page.viewport(500, 400);
  const seen = lastPointer();
  await commands.pointAt("");
  await expect.poll(() => [seen.x, seen.y]).toEqual([499, 399]);
});
