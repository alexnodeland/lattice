/**
 * A file's row says enough on its second line to tell it from another (the polish pass): its kind,
 * its version and when it was made, never its raw id, which its own page holds.
 */

import { afterEach, expect, test, vi } from "vitest";
import { open } from "./test/app";
import { ALICE, agent, at, serve } from "./test/log";

afterEach(() => {
  vi.unstubAllGlobals();
});

const made = (seq: number, id: string, kind: string, version: number, ago: number, by: unknown) =>
  at(
    seq,
    { type: "artifact_created", artifact_id: id, kind, version, data: {} },
    by,
    new Date(Date.now() - ago * 60_000).toISOString(),
  );

test("a file's row says its kind, its version and when, and not its raw id", async () => {
  const { screen } = await open("/t/acme/w/notes/artifacts", serve, () => null, {
    artifactrLog: [
      made(1, "art_0123456789abcdef", "pdf_document", 2, 3, agent("run_1")),
      made(2, "art_note", "note", 1, 30, ALICE),
    ],
  });
  const rows = screen.getByRole("list", { name: "Files" }).getByRole("listitem");
  // The most recently made or changed first: the PDF, made 3 minutes ago, before the note.
  const titled = rows.nth(1);
  await expect.poll(() => titled.element().textContent).toContain("Flights on Monday");
  expect(titled.element().textContent).toContain("Note · version 1 · 30 minutes ago");
  expect(titled.element().textContent).not.toContain("art_note");
  // Its link goes to its page by its id, where the id is shown.
  expect(titled.getByRole("link").element().getAttribute("href")).toMatch(/\/artifacts\/art_note$/);
  const row = rows.first();
  await expect
    .poll(() => row.element().textContent)
    .toContain("PDF document · version 2 · 3 minutes ago");
  // Untitled, it is named by its id; its second line never repeats it.
  const meta = row.element().querySelector("[id$='-meta']");
  expect(meta?.textContent).not.toContain("art_");
});
