/**
 * A file's card says enough under its name to tell it from another: its kind and when it was made
 * or changed, never its version or its raw id, which its own page holds (portalr ADR-0110).
 */

import { afterEach, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { deliver, open } from "./test/app";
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

test("a file's card says its kind and when, and not its version or its raw id", async () => {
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
  expect(titled.element().textContent).toContain("Note, 30 minutes ago");
  expect(titled.element().textContent).not.toContain("art_note");
  // Its link goes to its page by its id, where the id is shown.
  expect(titled.getByRole("link").element().getAttribute("href")).toMatch(/\/artifacts\/art_note$/);
  const row = rows.first();
  await expect.poll(() => row.element().textContent).toContain("PDF document, 3 minutes ago");
  expect(row.element().textContent).not.toContain("version");
  // Untitled, it is named by its id; its second line never repeats it.
  const meta = row.element().querySelector("[id$='-meta']");
  expect(meta?.textContent).not.toContain("art_");
});

test("a file made after its titles were read opens in the list by its title, never by its id first", async () => {
  const titled = {
    id: "art_note",
    kind: "note",
    version: 1,
    data: { text: "# Flights on Monday" },
  };
  const titles: object[] = [];
  let reads = 0;
  const { screen, router } = await open(
    "/t/acme/w/notes",
    async (request, path) => {
      if (!path.endsWith("/workspaces/notes/artifacts")) {
        return serve(request, path);
      }
      reads += 1;
      // As slow as a server is, so a page that didn't wait would show what it has.
      await new Promise((answered) => setTimeout(answered, 200));
      return Response.json([...titles]);
    },
    () => null,
    { artifactrLog: [] },
  );
  // The search reads the titles as it opens, before there is a file.
  await screen.getByRole("button", { name: "Search", exact: true }).click();
  await expect.element(screen.getByRole("combobox")).toHaveFocus();
  await expect.poll(() => reads).toBe(1);
  await new Promise((answered) => setTimeout(answered, 300));
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("combobox")).not.toBeInTheDocument();
  titles.push(titled);
  deliver(made(1, "art_note", "note", 1, 0, ALICE));
  await expect.element(screen.getByRole("link", { name: "Open a file" })).toBeVisible();
  const shown = new Set<string>();
  const watch = new MutationObserver(() => {
    for (const link of document.querySelectorAll('main a[href$="/artifacts/art_note"]')) {
      shown.add(link.textContent ?? "");
    }
  });
  watch.observe(document.body, { childList: true, subtree: true, characterData: true });
  await router.navigate({
    to: "/t/$tenant/w/$workspace/artifacts",
    params: { tenant: "acme", workspace: "notes" },
  });
  await expect.element(screen.getByRole("link", { name: "Flights on Monday" })).toBeVisible();
  watch.disconnect();
  expect([...shown]).toEqual(["Flights on Monday"]);
});
