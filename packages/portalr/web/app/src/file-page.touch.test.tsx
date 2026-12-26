/**
 * A file's own page on a phone (portalr ADR-0111): its row is the way back to the files, its title
 * and, for a native file, its download; the places stay along the foot, and nothing empty is drawn.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { open } from "./test/app";
import { AT, FILE, FLAGS, PNG, REVISIONS, status } from "./test/files";
import { wider } from "./test/overflow";

const HOME = "/t/acme/w/notes";

const serve = async (_request: Request, path: string) => {
  switch (path) {
    case `${AT}/artifacts/doc_1/revisions`:
      return Response.json(REVISIONS);
    case FILE:
      return Response.json(status(null));
    case FLAGS:
      return Response.json({});
    case "/grantr/v1/checks":
      return Response.json([false]);
    case `${FILE}/versions/2/pages/1`:
      return new Response(PNG);
    case `${AT}/artifacts/note_1/revisions`:
      return Response.json([
        {
          artifact_id: "note_1",
          version: 1,
          kind: "note",
          data: { text: "# Moving day\n\nPack the books first." },
          archived: false,
          actor: { kind: "user", id: "alice" },
        },
      ]);
    default:
      return undefined;
  }
};

afterEach(() => vi.unstubAllGlobals());

test("a native file's row is the way back, its title and its download, over its first page", async () => {
  await page.viewport(390, 844);
  const { screen, router } = await open(`${HOME}/artifacts/doc_1`, serve);
  await expect.element(screen.getByRole("img", { name: "Page 1 of 2" })).toBeVisible();
  const back = screen.getByRole("link", { name: "All files" });
  const title = screen.getByRole("heading", { level: 1, name: "brief.docx" });
  const download = screen.getByRole("button", { name: "Download" });
  await expect.element(download).toBeVisible();
  const middle = (at: Element) => {
    const box = at.getBoundingClientRect();
    return box.top + box.height / 2;
  };
  for (const each of [title, download]) {
    expect(Math.abs(middle(each.element()) - middle(back.element()))).toBeLessThanOrEqual(1);
  }
  // Its versions are under the file, so the row's room is the title's.
  expect(screen.getByRole("link", { name: "Version 2" }).elements()).toHaveLength(0);
  await expect.element(screen.getByRole("list", { name: "Versions" })).toBeInTheDocument();
  await expect
    .element(screen.getByRole("link", { name: "Files", exact: true }))
    .toHaveAttribute("aria-current");
  expect(wider(), wider().join("\n")).toEqual([]);
  await back.click();
  await expect.poll(() => router.state.location.pathname).toBe(`${HOME}/artifacts`);
});

test("with nothing for the row's end, nothing is drawn there", async () => {
  await page.viewport(390, 844);
  const { screen } = await open(`${HOME}/artifacts/note_1`, serve);
  await expect.element(screen.getByText("Pack the books first.")).toBeVisible();
  // Its first heading is the page's title, so it isn't said again.
  expect(screen.getByRole("heading", { name: "Moving day" }).elements()).toHaveLength(1);
  const row = screen.getByRole("link", { name: "All files" }).element()
    .parentElement?.parentElement;
  const end = row?.lastElementChild as HTMLElement;
  expect(end.textContent).toBe("");
  expect(getComputedStyle(end).visibility).toBe("hidden");
});
