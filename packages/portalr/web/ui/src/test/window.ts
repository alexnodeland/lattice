// The browser's window for the component tests of ui, app and admin, which their Vitest configs
// share: the window is made once, large, and a test's `page.viewport` sizes the frame in it.
//
// Vitest's orchestrator sizes each test's iframe by CSS, then also calls its built-in command
// `__vitest_viewport`, which is `page.setViewportSize`: the window itself is resized, twice in
// every test that sets a viewport, since each puts the default back. Chromium has stopped for good
// in the middle of such a resize in CI (vitest-dev/vitest#11243, microsoft/playwright#44939: its
// main thread and its compositor wait for each other, about one run in fifteen, none in 123 once
// the tests stopped resizing). So `__vitest_viewport` is replaced here by a command that only ever
// grows the window.
//
// This relies on a private name of Vitest's. The provider registers the built-in command when
// Vitest creates it, in a table that is looked in before a config's `browser.commands`, so a
// command of that name in a config is never called. `playwrightWindow` (window-provider.ts, which
// runs in Node, while this file runs in the browser too) wraps the provider's factory and
// registers `keepWindow` once the provider has registered its own. `src/test/window.test.ts` fails
// if Vitest stops calling the command by that name.
import type { BrowserCommand } from "vitest/node";

/**
 * The window every test starts in, the largest any asks for: 1280 wide (the app's frame is open
 * from 1024), and as tall as the tallest, which draws a long page whole (3600). A frame is sized
 * by CSS inside it, so a test's `innerWidth`, media queries and layout follow the frame.
 */
export const WINDOW = { width: 1280, height: 3600 } as const;

/** The phone projects' window: the widest a phone test asks for (1024), and as tall as any (900). */
export const PHONE_WINDOW = { width: 1024, height: 900 } as const;

/** What a test asks of the window: the size of its frame. */
export interface Size {
  width: number;
  height: number;
}

/** The size the window needs to hold a frame of `want`, given its `now`: never smaller. */
export function grown(now: Size | null, want: Size): Size {
  return {
    width: Math.max(now?.width ?? 0, want.width),
    height: Math.max(now?.height ?? 0, want.height),
  };
}

/** Vitest's `__vitest_viewport`, made to grow the window and never to shrink or resize it twice. */
export const keepWindow: BrowserCommand<[size: Size]> = async ({ page }, want) => {
  const now = page.viewportSize();
  const next = grown(now, want);
  if (now?.width === next.width && now.height === next.height) return;
  await page.setViewportSize(next);
};
