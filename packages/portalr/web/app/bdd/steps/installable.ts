import { expect, type Page } from "@playwright/test";
import { Then, When } from "./fixtures";

type Manifest = {
  display?: string;
  scope?: string;
  start_url?: string;
  icons?: { src: string; sizes: string; purpose: string }[];
};

/**
 * What Chromium made of a page's manifest. Whether it would offer to install the page isn't asked:
 * its headless shell, which CI installs, answers "nothing stops it" for any page, so that answer
 * would prove nothing here.
 */
async function read(page: Page) {
  const session = await page.context().newCDPSession(page);
  const { url, errors, data } = await session.send("Page.getAppManifest");
  await session.detach();
  return {
    url,
    errors: errors.map((each) => each.message),
    manifest: (data ? JSON.parse(data) : null) as Manifest | null,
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
