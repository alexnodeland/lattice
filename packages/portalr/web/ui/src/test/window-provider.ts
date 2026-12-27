// The Playwright provider of the component tests' configs, in the window of window.ts. This file
// runs in Node, in the configs; window.ts runs in the browser too, in its own test.
import { type PlaywrightProviderOptions, playwright } from "@vitest/browser-playwright";
import { keepWindow, type Size, WINDOW } from "./window";

declare module "vitest/browser" {
  interface BrowserCommands {
    /** Vitest's own, which the orchestrator calls with each frame's size. */
    __vitest_viewport: (size: Size) => Promise<void>;
  }
}

/**
 * `playwright(options)`, in a window of `size` (the largest a test asks for) that `keepWindow`
 * only grows. A project that sets its own `contextOptions.viewport` still has it replaced: `size`.
 */
export function playwrightWindow(options: PlaywrightProviderOptions = {}, size: Size = WINDOW) {
  const provider = playwright({
    ...options,
    contextOptions: { ...options.contextOptions, viewport: size },
  });
  return {
    ...provider,
    providerFactory: (...args: Parameters<typeof provider.providerFactory>) => {
      const made = provider.providerFactory(...args);
      args[0].browser?.registerCommand("__vitest_viewport", keepWindow);
      return made;
    },
  };
}
