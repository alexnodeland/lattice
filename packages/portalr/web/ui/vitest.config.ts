import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { playwright } from "@vitest/browser-playwright";
import type { CDPSession, Page } from "playwright";
import { configDefaults, defineConfig } from "vitest/config";
import type { BrowserCommand, BrowserCommandContext } from "vitest/node";
import { PHONE_WINDOW } from "./src/test/window";
import { playwrightWindow } from "./src/test/window-provider";

// Every component is tested in Chromium twice: with the system's scheme light, and dark. Motion is
// reduced, so a colour is read where it settles rather than mid-transition.
const scheme = (colorScheme: "light" | "dark") => ({
  browser: "chromium" as const,
  name: colorScheme,
  provider: playwrightWindow({ contextOptions: { colorScheme, reducedMotion: "reduce" } }),
});

/** Stop asking the browser for reduced motion, or ask again, so a test can see what it stops. */
const reduceMotion: BrowserCommand<[reduce: boolean]> = async ({ page }, reduce) => {
  await page.emulateMedia({ reducedMotion: reduce ? "reduce" : "no-preference" });
};

/**
 * The frame's far corner, in the page's own coordinates: the window is larger than the frame a
 * test is drawn in (src/test/window.ts), so the window's size is not where the frame ends.
 */
const farCorner = async ({ frame }: Pick<BrowserCommandContext, "frame">) => {
  const box = await (await (await frame()).frameElement()).boundingBox();
  if (box === null) throw new Error("the test's frame has no box");
  return { x: box.x + box.width - 1, y: box.y + box.height - 1 };
};

/**
 * Move the pointer to the frame's far corner, off whatever a test renders at the top left, so the
 * last test's click doesn't leave the next one's first control hovered.
 */
const pointerAway: BrowserCommand<[]> = async (context) => {
  const corner = await farCorner(context);
  await context.page.mouse.move(corner.x, corner.y);
};

/**
 * Put the pointer on what a test marked, holding the main button down if asked, so its `:hover` or
 * `:active` look can be read; or, given "", let go away from there, so letting go clicks nothing.
 */
const pointAt: BrowserCommand<[selector: string, hold?: boolean]> = async (
  context,
  selector,
  hold = false,
) => {
  const { page, frame } = context;
  if (selector === "") {
    const corner = await farCorner(context);
    await page.mouse.move(corner.x, corner.y);
    await page.mouse.up();
    return;
  }
  const box = await (await frame()).locator(selector).boundingBox();
  if (box === null) throw new Error(`nothing to point at at ${selector}`);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  if (hold) await page.mouse.down();
};

// The screenshots' baselines are Linux's, made in CI (portalr ADR-0019): they run where CI is.
const screenshots = "src/**/*.screenshot.test.tsx";

/**
 * How many of a screenshot's pixels may differ from its baseline's. Two runs of one commit once
 * differed by three faint, bluish pixels in one column of `chat-wide-dark`; what draws them isn't
 * known. If they come again, or more of them do, look for that rather than raise this.
 */
const STRAY_PIXELS = 4;

// A phone: a finger as the pointer, a narrow window, and the device's scale (portalr ADR-0082).
// Its tests are `*.touch.test.tsx`, run in this instance alone; the rest see a mouse.
const touch = {
  browser: "chromium" as const,
  name: "touch",
  provider: playwrightWindow(
    {
      contextOptions: {
        hasTouch: true,
        isMobile: true,
        deviceScaleFactor: 2,
        colorScheme: "light",
        reducedMotion: "reduce",
      },
    },
    PHONE_WINDOW,
  ),
};

/** Ask for forced colours, as a high-contrast mode does, or stop asking. */
const forcedColors: BrowserCommand<[active: boolean]> = async ({ page }, active) => {
  await page.emulateMedia({ forcedColors: active ? "active" : "none" });
};

/** Who asks for less transparency, by page: Chromium forgets what a session asked once it is gone. */
const asking = new WeakMap<Page, CDPSession>();

/**
 * Ask for less transparency, as a system's setting does, or stop asking. Playwright has no option
 * for it, so Chromium is told by a session of its own, with the scheme the page is in and the
 * reduced motion every test has, which what it asks for would otherwise replace.
 */
const reduceTransparency: BrowserCommand<[reduce: boolean]> = async ({ page, context }, reduce) => {
  const last = asking.get(page);
  if (last) {
    // What it asked replaced what the project asks of every test, so that is asked for again.
    asking.delete(page);
    await last.detach();
    await page.emulateMedia({ reducedMotion: "reduce" });
  }
  if (!reduce) return;
  const dark = await page.evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches);
  const session = await context.newCDPSession(page);
  asking.set(page, session);
  await session.send("Emulation.setEmulatedMedia", {
    features: [
      { name: "prefers-color-scheme", value: dark ? "dark" : "light" },
      { name: "prefers-reduced-motion", value: "reduce" },
      { name: "prefers-reduced-transparency", value: "reduce" },
    ],
  });
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Streamdown's `rehype-raw`, which portalr never passes it, is built as nothing (portalr ADR-0040),
  // here as in app's and admin's builds, so the tests render what ships; `src/rehype-raw.test.ts`
  // fails if it is dropped. app's and admin's own vitest configs don't alias it: a real raw-HTML
  // feature must remove the alias everywhere, and the stub with it.
  resolve: {
    alias: { "rehype-raw": fileURLToPath(new URL("./src/rehype-raw.ts", import.meta.url)) },
  },
  // Every test's imports are found before the first runs, so a dependency met mid-run doesn't
  // reload the page under the tests.
  optimizeDeps: { entries: ["src/**/*.test.{ts,tsx}"] },
  test: {
    // On 127.0.0.1, not localhost: ui's, app's and admin's servers, started at once, took one
    // port, on ::1 and on 127.0.0.1, and a Chromium reached the other's (portalr ADR-0009).
    api: { host: "127.0.0.1" },
    projects: [
      {
        extends: true,
        test: {
          name: "components",
          include: ["src/**/*.test.{ts,tsx}"],
          setupFiles: ["./src/test/setup.ts"],
          exclude: [
            ...configDefaults.exclude,
            "src/**/*.touch.test.tsx",
            ...(process.env.CI ? [] : [screenshots]),
          ],
          browser: {
            enabled: true,
            headless: true,
            provider: playwright(),
            instances: [scheme("light"), scheme("dark")],
            commands: {
              forcedColors,
              pointAt,
              pointerAway,
              reduceMotion,
              reduceTransparency,
            },
            expect: {
              toMatchScreenshot: {
                comparatorName: "pixelmatch",
                comparatorOptions: { allowedMismatchedPixels: STRAY_PIXELS },
              },
            },
          },
        },
      },
      {
        extends: true,
        test: {
          name: "touch",
          include: ["src/**/*.touch.test.tsx"],
          setupFiles: ["./src/test/setup.ts", "./src/test/phone.ts"],
          browser: {
            enabled: true,
            headless: true,
            provider: playwright(),
            instances: [touch],
            commands: { forcedColors, pointAt, pointerAway, reduceMotion },
          },
        },
      },
      // The icons written from Phosphor's package, held to it from Node (`scripts/icons.ts`).
      {
        extends: true,
        test: { name: "icons", include: ["scripts/**/*.test.ts"], environment: "node" },
      },
      // The Markdown under portalr's Content-Security-Policy: a page built as the UIs are, served
      // with the policy, which Playwright drives from Node (portalr ADR-0043).
      {
        extends: true,
        test: {
          name: "csp",
          include: ["csp/**/*.test.ts"],
          environment: "node",
          globalSetup: ["./csp/serve.ts"],
          // A test renders a page, and some stream a message into it a character at a time, which
          // takes a loaded runner a minute and more: a stream fails sooner if it stops making
          // progress (`csp/markdown.test.ts`'s `STALLED`), and this is the backstop.
          testTimeout: 300_000,
        },
      },
    ],
  },
});
