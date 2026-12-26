import { expect, onTestFinished } from "vitest";
import { page } from "vitest/browser";
import type { Size } from "./window";

/**
 * Asks for two frames of other sizes, and expects the browser's window to stay `size` through
 * both while the frame's own `innerWidth` and `innerHeight` follow. `__vitest_viewport` is Vitest's
 * private name: were it renamed, or a config to stop replacing it, Vitest would resize the window
 * again, and this fails.
 */
export async function windowIsKept(size: Size): Promise<void> {
  onTestFinished(() => page.viewport(414, 896));
  const top = window.parent;
  await page.viewport(500, 400);
  expect([innerWidth, innerHeight]).toEqual([500, 400]);
  expect([top.innerWidth, top.innerHeight]).toEqual([size.width, size.height]);
  await page.viewport(900, 700);
  expect([innerWidth, innerHeight]).toEqual([900, 700]);
  expect([top.innerWidth, top.innerHeight]).toEqual([size.width, size.height]);
}
