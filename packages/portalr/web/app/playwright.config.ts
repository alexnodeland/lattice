import { defineConfig } from "@playwright/test";
import { defineBddConfig } from "playwright-bdd";

// The app's scenarios, one feature per area (lattice RFC-0002), against the test application
// that scripts/bdd starts and names in PORTALR_APP_URL; or, with PORTALR_FEATURES naming
// bdd/generated/*.feature, against a generated application (scripts/generated).
const testDir = defineBddConfig({
  features: process.env.PORTALR_FEATURES ?? "bdd/features/*.feature",
  steps: "bdd/steps/*.ts",
});

export default defineConfig({
  testDir,
  forbidOnly: true,
  // As CI has: they all share one application, so more of them take as long, and on a machine
  // with many cores the first pages wait past their time.
  workers: 2,
  // The longest signs people in and out four times: 24 seconds as a rule on GitHub's machines, and
  // more than Playwright's 30 on a slow one.
  timeout: 60_000,
  // A page is shown once it has read its workspace's whole log, which every scenario adds to: by
  // the last ones, a slow machine takes longer than Playwright's 5 seconds. A pass waits no longer.
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    baseURL: new URL("/portalr/app/", process.env.PORTALR_APP_URL ?? "http://localhost:8000").href,
    browserName: "chromium",
    trace: "retain-on-failure",
  },
});
