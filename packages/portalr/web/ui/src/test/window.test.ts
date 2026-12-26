import { expect, test, vi } from "vitest";
import { grown, keepWindow, WINDOW } from "./window";
import { windowIsKept } from "./window-kept";

/** What `keepWindow` is given by Vitest, as far as it uses it. */
function context(now: { width: number; height: number } | null) {
  const setViewportSize = vi.fn(async () => undefined);
  return { setViewportSize, page: { viewportSize: () => now, setViewportSize } };
}

test("the window only grows: to what is asked, or what it is", () => {
  expect(grown(null, { width: 300, height: 200 })).toEqual({ width: 300, height: 200 });
  expect(grown({ width: 400, height: 100 }, { width: 300, height: 200 })).toEqual({
    width: 400,
    height: 200,
  });
});

test("a frame that fits the window leaves it alone, and one that doesn't grows it", async () => {
  const fits = context({ width: 1280, height: 3600 });
  // Vitest's context has more in it than the command reads of it.
  await keepWindow(fits as never, { width: 414, height: 896 });
  expect(fits.setViewportSize).not.toHaveBeenCalled();

  const taller = context({ width: 1280, height: 3600 });
  await keepWindow(taller as never, { width: 1000, height: 4000 });
  expect(taller.setViewportSize).toHaveBeenCalledExactlyOnceWith({ width: 1280, height: 4000 });

  const unknown = context(null);
  await keepWindow(unknown as never, { width: 414, height: 896 });
  expect(unknown.setViewportSize).toHaveBeenCalledExactlyOnceWith({ width: 414, height: 896 });
});

test("the window keeps its size across two page.viewport calls, while the frame's follows them", () =>
  windowIsKept(WINDOW));
