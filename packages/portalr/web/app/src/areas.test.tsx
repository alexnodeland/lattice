/** What a session replay sees of a file's page: nothing (portalr ADR-0077). */

import { afterEach, expect, test, vi } from "vitest";
import { open } from "./test/app";
import { AT } from "./test/files";

afterEach(() => {
  vi.unstubAllGlobals();
});

/** grantr allowing everything, and the reads each page needs. */
const serve = async (request: Request, path: string) => {
  if (path === "/grantr/v1/checks") {
    const asked: unknown[] = await request.json();
    return Response.json(asked.map(() => true));
  }
  if (path === `${AT}/artifacts/note_1/revisions`) {
    return Response.json([
      {
        artifact_id: "note_1",
        version: 1,
        kind: "dashboard",
        data: { title: "Spend", as_of: "2026-10-22T00:00:00Z", panels: [] },
        archived: false,
        actor: { kind: "user", id: "alice" },
      },
    ]);
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};

test("an artifact marks itself, with its files and mini apps, to be blocked whole from a session replay", async () => {
  const { screen } = await open("/t/acme/w/notes/artifacts/note_1", serve);
  const heading = screen.getByRole("heading", { level: 1 });
  await expect.element(heading).toBeVisible();
  expect(heading.element().closest('[data-portalr-replay="block"]')).not.toBeNull();
});
