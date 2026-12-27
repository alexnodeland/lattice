// The browser's window for the component tests of ui, app and admin, which their Vitest configs
// share: the window is made once, large, and a test's `page.viewport` sizes the frame in it.
//
// Vitest's orchestrator sizes each test's iframe by CSS, then also calls its built-in command
// `__vitest_viewport`, which is `page.setViewportSize`: the window itself is resized, twice in
// every test that sets a viewport, since each puts the default back. Chromium has stopped for good
// in the middle of such a resize in CI (vitest-dev/vitest#11243, microsoft/playwright#44939: its
// main thread and its compositor wait for each other, about one run in fifteen, none in 123 once
// the tests stopped resizing). So `__vitest_viewport` is replaced here by a command that never
// resizes the window, and fails a test whose frame it can't hold.
//
// This relies on a private name of Vitest's. The provider registers the built-in command when
// Vitest creates it, in a table that is looked in before a config's `browser.commands`, so a
// command of that name in a config is never called. `playwrightWindow` (window-provider.ts, which
// runs in Node, while this file runs in the browser too) wraps the provider's factory and
// registers `keepWindow` once the provider has registered its own. `src/test/window.test.ts` fails
// if Vitest stops calling the command by that name.
import type { BrowserCommand } from "vitest/node";

/**
 * The window every test has, the largest any asks for: 1440 wide (an approval's reach, on a large
 * screen), and as tall as the tallest, which draws a long page whole (3600). A frame is sized by
 * CSS inside it, so a test's `innerWidth`, media queries and layout follow the frame.
 */
export const WINDOW = { width: 1440, height: 3600 } as const;

/** The phone projects' window: the widest a phone test asks for (1024), and as tall as any (900). */
export const PHONE_WINDOW = { width: 1024, height: 900 } as const;

/** What a test asks of the window: the size of its frame. */
export interface Size {
  width: number;
  height: number;
}

/** Vitest's `__vitest_viewport`, made to leave the window alone: every frame fits in it. */
export const keepWindow: BrowserCommand<[size: Size]> = async ({ page }, want) => {
  const now = page.viewportSize();
  if (now !== null && want.width <= now.width && want.height <= now.height) return;
  const window = now === null ? "unknown" : `${now.width}×${now.height}`;
  throw new Error(
    `a frame of ${want.width}×${want.height} is larger than the window (${window}): make WINDOW or PHONE_WINDOW in ui/src/test/window.ts that large`,
  );
};
