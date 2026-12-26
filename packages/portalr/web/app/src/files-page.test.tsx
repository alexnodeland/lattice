/**
 * The Files page (portalr ADR-0110): each file a card with a picture of what it holds, a filter by
 * the kinds there are, kept in the address, and native files' first pages, read only as they are
 * seen, two at a time, and no more once the server says to wait.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { open } from "./test/app";
import { AT, manifest, PNG } from "./test/files";
import { ALICE, at, serve } from "./test/log";

afterEach(() => {
  vi.unstubAllGlobals();
});

const PAGE = "/t/acme/w/notes/artifacts";

type File = readonly [id: string, kind: string, data: Readonly<Record<string, unknown>>];

const note: File = ["plan", "note", { text: "# Moving day\n\nStart at **nine**." }];
const poll: File = [
  "poll",
  "form",
  {
    title: "Which weekend?",
    schema: { type: "object", properties: { day: { type: "string", title: "Weekend" } } },
  },
];
const sheet: File = [
  "budget",
  "workbook",
  { ...manifest("a", "October\nNovember", 0), name: "Budget.xlsx", pages: null },
];
const document_ = (id: string): File => [
  id,
  "word_document",
  { ...manifest("a", `Outline of ${id}`, 3), name: `${id}.docx` },
];

/** The page over these files, the first the newest; `paged` answers for a first page. */
async function files(
  held: readonly File[],
  { address = PAGE, paged }: { address?: string; paged?: (path: string) => Promise<Response> } = {},
) {
  const log = [...held]
    .reverse()
    .map(([id, kind], index) =>
      at(
        index + 1,
        { type: "artifact_created", artifact_id: id, kind, version: 2, data: {} },
        ALICE,
        new Date(Date.UTC(2026, 9, 1, 0, index)).toISOString(),
      ),
    );
  return open(
    address,
    async (request, path) => {
      if (path === `${AT}/artifacts`) {
        return Response.json(held.map(([id, kind, data]) => ({ id, kind, version: 2, data })));
      }
      return path.includes("/pages/") && paged ? paged(path) : serve(request, path);
    },
    () => null,
    { artifactrLog: log },
  );
}

/** First pages a test answers: which were asked for, and each one's answer. */
function pages() {
  const asked: string[] = [];
  const waiting: ((response: Response) => void)[] = [];
  return {
    asked,
    paged: (path: string) => {
      asked.push(path.replace(`${AT}/files/`, ""));
      return new Promise<Response>((answer) => waiting.push(answer));
    },
    answer: (response: Response) => waiting.shift()?.(response),
  };
}

/** A moment, for what should not happen to have had its chance. */
const aMoment = () => new Promise((done) => setTimeout(done, 200));

test("each file's card shows what is in it, by its kind", async () => {
  const { screen } = await files([note, poll, sheet, ["odd", "ticket", { title: "Printer" }]]);
  const cards = screen.getByRole("list", { name: "Files" });
  await expect.element(cards.getByText("Start at nine.")).toBeVisible();
  await expect.element(cards.getByText("Weekend")).toBeVisible();
  await expect.element(cards.getByText(/^October/)).toBeVisible();
  // One link a card, named by its title alone, and nothing in a picture to reach.
  const links = cards.getByRole("link").elements();
  expect(links.map((link) => link.textContent)).toEqual([
    "Moving day",
    "Which weekend?",
    "Budget.xlsx",
    "Printer",
  ]);
  expect(cards.element().querySelectorAll("[inert] :is(a, button, input)")).toHaveLength(0);
});

test("the filter has the kinds there are, and is kept in the address", async () => {
  const { screen, router } = await files([note, document_("quote"), sheet]);
  const filter = screen.getByRole("radiogroup", { name: "Show" });
  await expect.element(filter.getByRole("radio", { name: "All, 3" })).toBeChecked();
  const said = filter
    .getByRole("radio")
    .elements()
    .map((radio) => radio.getAttribute("aria-label"));
  expect(said).toEqual(["All, 3", "Notes, 1", "Documents, 2"]);
  await filter.getByRole("radio", { name: "Documents, 2" }).click();
  await expect.poll(() => router.state.location.search).toEqual({ kind: "documents" });
  const links = screen.getByRole("list", { name: "Files" }).getByRole("link");
  await expect
    .poll(() => links.elements().map((link) => link.textContent))
    .toEqual(["quote.docx", "Budget.xlsx"]);
  await filter.getByRole("radio", { name: "All, 3" }).click();
  await expect.poll(() => router.state.location.search).toEqual({});
  await expect.poll(() => links.elements()).toHaveLength(3);
});

test("files all of one kind have no filter, and a kind with no file says so", async () => {
  const { screen } = await files([note]);
  await expect.element(screen.getByRole("link", { name: "Moving day" })).toBeVisible();
  expect(screen.getByRole("radiogroup").elements()).toHaveLength(0);
});

test("an address whose kind has no file says so, and one with no such kind shows them all", async () => {
  const { screen, router } = await files([note], { address: `${PAGE}?kind=documents` });
  await expect.element(screen.getByRole("heading", { name: "No file here" })).toBeVisible();
  await expect.element(screen.getByRole("radio", { name: "Documents, 0" })).toBeChecked();
  await router.navigate({ to: PAGE, search: { kind: "toString" } } as never);
  await expect.element(screen.getByRole("link", { name: "Moving day" })).toBeVisible();
  expect(screen.getByRole("radiogroup").elements()).toHaveLength(0);
});

test("first pages are read two at a time, each once, and one that fails leaves the outline", async () => {
  await page.viewport(1280, 900);
  const { asked, paged, answer } = pages();
  const { screen } = await files(["a", "b", "c", "d"].map(document_), { paged });
  // The version the list has, which its outline is of.
  await expect.poll(() => asked).toEqual(["a/versions/2/pages/1", "b/versions/2/pages/1"]);
  await aMoment();
  expect(asked).toHaveLength(2);
  answer(new Response(PNG));
  const cards = screen.getByRole("list", { name: "Files" }).getByRole("listitem");
  await expect.poll(() => cards.nth(0).element().querySelector("img")?.src).toMatch(/^data:image/);
  await expect.poll(() => asked).toHaveLength(3);
  answer(new Response("{}", { status: 500 }));
  await expect.element(cards.nth(1).getByText("Outline of b")).toBeVisible();
  // One still waited for is an empty sheet: its outline isn't shown and then taken away.
  expect(cards.nth(2).element().textContent).not.toContain("Outline of c");
  await expect.poll(() => asked).toHaveLength(4);
  answer(new Response(PNG));
  answer(new Response(PNG));
  await expect.poll(() => document.querySelectorAll("li img")).toHaveLength(3);
  await aMoment();
  expect(asked).toHaveLength(4);
});

test("once the server says to wait, no more first pages are asked for", async () => {
  await page.viewport(1280, 900);
  const { asked, paged, answer } = pages();
  const { screen } = await files(["a", "b", "c", "d"].map(document_), { paged });
  await expect.poll(() => asked).toHaveLength(2);
  answer(new Response(PNG));
  await expect.poll(() => asked).toHaveLength(3);
  answer(new Response("{}", { status: 429, headers: { "Retry-After": "1" } }));
  // Every card not answered shows what is known of its file.
  for (const id of ["b", "c", "d"]) {
    await expect.element(screen.getByText(`Outline of ${id}`)).toBeVisible();
  }
  await new Promise((done) => setTimeout(done, 1_300));
  expect(asked).toHaveLength(3);
});

test("a file out of sight isn't read until it is scrolled to", async () => {
  await page.viewport(1280, 900);
  const asked: string[] = [];
  const held = Array.from({ length: 40 }, (_, index) => document_(`doc${index}`));
  const { screen } = await files(held, {
    paged: async (path) => {
      asked.push(/files\/(\w+)/.exec(path)?.[1] ?? "");
      return new Response(PNG);
    },
  });
  await expect.poll(() => asked).toContain("doc7");
  await aMoment();
  expect(asked).not.toContain("doc39");
  screen.getByRole("link", { name: "doc39.docx" }).element().scrollIntoView();
  await expect.poll(() => asked).toContain("doc39");
});
