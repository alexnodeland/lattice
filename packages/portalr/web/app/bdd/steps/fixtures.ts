/**
 * What a scenario's steps share: the note the agent proposed an edit to, the document it drafted,
 * the name a download of it was saved under and the editor a check-out opened, the thread it
 * started, the rule run it set off, once it has, the stored rule it installed, and the tracker
 * item a run filed.
 */

import type { Page } from "@playwright/test";
import { test as base, createBdd } from "playwright-bdd";

/** Whether a scenario is tagged as a phone's: a narrow window, and a finger for a pointer. */
const phone = (tags: string[]) => tags.includes("@phone");

export const test = base.extend<{
  scenario: {
    note: string | null;
    document: string | null;
    /** The name the browser was told to save a download under. */
    downloaded: string | null;
    /** The hosted editor's tab, once a check-out opened it, with what it asked for and refused. */
    editor: { page: Page; requests: string[]; violations: string[] } | null;
    thread: string | null;
    run: string | null;
    rule: string | null;
    /** Where the thread a scenario started is, to open it by its address. */
    threadUrl: string | null;
    /** What people call the tracker item a run filed, such as `OPS-3`. */
    item: string | null;
  };
}>({
  viewport: async ({ $tags, viewport }, use) =>
    use(phone($tags) ? { width: 390, height: 844 } : viewport),
  hasTouch: async ({ $tags, hasTouch }, use) => use(phone($tags) || hasTouch),
  isMobile: async ({ $tags, isMobile }, use) => use(phone($tags) || isMobile),
  // Playwright reads a fixture's dependencies from its first parameter, and Biome refuses an
  // empty pattern there: `page`, which every scenario has, stands in.
  scenario: async ({ page: _page }, use) => {
    await use({
      note: null,
      document: null,
      downloaded: null,
      editor: null,
      thread: null,
      run: null,
      rule: null,
      threadUrl: null,
      item: null,
    });
  },
});

export const { Given, When, Then } = createBdd(test);

/** What a scenario started, or why a step that needs it can't run. */
export function started<T>(what: T | null, step = "start a chat of their own"): T {
  if (what === null) {
    throw new Error(`nothing was started: ${step} first`);
  }
  return what;
}
