import { expect, type Page } from "@playwright/test";
import { test } from "playwright-bdd";
import { Then, When } from "./fixtures";

type Manifest = {
  display?: string;
  scope?: string;
  start_url?: string;
  icons?: { src: string; sizes: string; purpose: string }[];
};

/** What Chromium made of a page's manifest, and what it says stops the page being installed. */
async function read(page: Page, settle = 1500) {
  const session = await page.context().newCDPSession(page);
  const { url, errors, data } = await session.send("Page.getAppManifest");
  // Installability is worked out after the page settles.
  await page.waitForTimeout(settle);
  const { installabilityErrors } = await session.send("Page.getInstallabilityErrors");
  await session.detach();
  return {
    url,
    errors: errors.map((each) => each.message),
    manifest: (data ? JSON.parse(data) : null) as Manifest | null,
    stoppers: installabilityErrors.map((each) => each.errorId),
  };
}

const opened = new WeakMap<Page, Awaited<ReturnType<typeof read>>>();

When("someone opens the portal's sign-in page", async ({ page }) => {
  await page.goto("sign-in");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  opened.set(page, await read(page));
});

const seen = (page: Page) => {
  const facts = opened.get(page);
  if (facts === undefined) {
    throw new Error("nothing was opened: open the portal's sign-in page first");
  }
  return facts;
};

Then("the browser reads the portal's manifest without a complaint", async ({ page }) => {
  const { url, errors, manifest } = seen(page);
  expect(url).toMatch(/\/portalr\/app\.webmanifest$/);
  expect(errors).toEqual([]);
  expect(manifest).not.toBeNull();
});

Then(
  "the manifest opens the portal in a window of its own, with icons of 192 and 512 pixels",
  async ({ page }) => {
    const { manifest } = seen(page);
    expect(manifest).toMatchObject({
      display: "standalone",
      scope: "/portalr/app/",
      start_url: "/portalr/app/",
    });
    const icons = (manifest?.icons ?? []).map((icon) => `${icon.sizes} ${icon.purpose}`);
    expect(icons).toEqual(
      expect.arrayContaining(["192x192 any", "512x512 any", "512x512 maskable"]),
    );
  },
);

Then("every icon the manifest names loads at the size it says", async ({ page }) => {
  const icons = seen(page).manifest?.icons ?? [];
  expect(icons.length).toBeGreaterThan(0);
  for (const icon of icons) {
    // From the page, under its own policy: a browser fetches an icon as an image.
    const side = await page.evaluate(
      (src) =>
        new Promise<string>((done) => {
          const image = new Image();
          image.onload = () => done(`${image.naturalWidth}x${image.naturalHeight}`);
          image.onerror = () => done("failed to load");
          image.src = src;
        }),
      icon.src,
    );
    expect(side, icon.src).toBe(icon.sizes);
  }
});

/**
 * Chromium's own verdict. Its headless shell, which CI installs, never works installability out,
 * and says "nothing is wrong" of any page, so an empty answer proves nothing there. A control
 * tells which it is: the same page with the icons taken out of its manifest on the way must be
 * refused. Only where it is does the page's own answer count, and where it isn't, the step says so
 * in the report and leaves the verdict to the manifest and icon steps above.
 */
Then("the browser finds nothing that stops it installing the portal", async ({ page }) => {
  const control = await page.context().newPage();
  await control.route(/\.webmanifest$/, async (route) => {
    const response = await route.fetch();
    const manifest = (await response.json()) as Record<string, unknown>;
    await route.fulfill({ response, json: { ...manifest, icons: [] } });
  });
  await control.goto(page.url());
  const { stoppers: refused } = await read(control);
  await control.close();
  if (refused.length === 0) {
    test.info().annotations.push({
      type: "installability",
      description: "this Chromium doesn't work installability out: only the manifest was checked",
    });
    return;
  }
  expect(refused.join(" ")).toMatch(/icon/);
  expect(seen(page).stoppers).toEqual([]);
});
