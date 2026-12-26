/**
 * The Files page (portalr ADR-0110): each file a card with a picture of what it holds, a filter by
 * the kinds there are, kept in the address, and native files' first pages, read only while they are
 * in sight, two at a time, so many a minute, and no more once the server says to wait.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { open } from "./test/app";
import { AT, manifest, PNG } from "./test/files";
import { ALICE, at, serve } from "./test/log";

afterEach(() => {
  vi.useRealTimers();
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
  // One already on its way may still come; the others show what is known of their files.
  answer(new Response(PNG));
  for (const id of ["b", "d"]) {
    await expect.element(screen.getByText(`Outline of ${id}`)).toBeVisible();
  }
  await expect.poll(() => document.querySelectorAll("li img")).toHaveLength(2);
  await new Promise((done) => setTimeout(done, 1_300));
  expect(asked).toHaveLength(3);
});

/** A page of many documents, whose first pages come at once; `asked` has each one's file. */
async function many(count: number) {
  // A few cards at a time.
  await page.viewport(700, 400);
  const asked: string[] = [];
  const opened = await files(
    Array.from({ length: count }, (_, index) => document_(`doc${index}`)),
    {
      paged: async (path) => {
        asked.push(/files\/(\w+)/.exec(path)?.[1] ?? "");
        return new Response(PNG);
      },
    },
  );
  const to = (id: string) =>
    opened.screen
      .getByRole("link", { name: `${id}.docx` })
      .element()
      .scrollIntoView();
  await expect.element(opened.screen.getByRole("link", { name: "doc0.docx" })).toBeVisible();
  return { ...opened, asked, to };
}

test("a file out of sight isn't read until it is scrolled to, nor one that was scrolled past", async () => {
  const { asked, to } = await many(60);
  await expect.poll(() => asked).toContain("doc1");
  to("doc59");
  await expect.poll(() => asked).toContain("doc59");
  expect(asked).not.toContain("doc30");
});

test("a page scrolled from end to end asks for fifteen in a minute, and shows the rest's outlines", async () => {
  const { screen, router, asked, to } = await many(60);
  for (let at = 0; at < 60; at += 1) {
    to(`doc${at}`);
    // Each in its turn, until there is no more room in the minute.
    await expect.poll(() => asked.length >= 15 || asked.includes(`doc${at}`)).toBe(true);
  }
  await expect.element(screen.getByText("Outline of doc59")).toBeVisible();
  await aMoment();
  expect(asked).toHaveLength(15);
  expect(new Set(asked).size).toBe(15);
  // Coming back within the minute doesn't start another fifteen.
  await router.navigate({ to: "/t/acme/w/notes/chats" } as never);
  await expect.element(screen.getByRole("heading", { level: 1, name: "Chats" })).toBeVisible();
  await router.navigate({ to: PAGE } as never);
  await expect.element(screen.getByRole("link", { name: "doc0.docx" })).toBeVisible();
  await aMoment();
  expect(asked).toHaveLength(15);
});

test("the pages there was no room for are asked for once the minute is over", async () => {
  const { screen, asked, to } = await many(60);
  vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"], shouldAdvanceTime: true });
  for (let at = 0; asked.length < 15; at += 1) {
    to(`doc${at}`);
    await expect.poll(() => asked.length >= 15 || asked.includes(`doc${at}`)).toBe(true);
  }
  to("doc59");
  await expect.element(screen.getByText("Outline of doc59")).toBeVisible();
  vi.advanceTimersByTime(60_000);
  await expect.poll(() => asked).toContain("doc59");
});

test("a page that failed is asked for again on the next visit", async () => {
  await page.viewport(1280, 900);
  let fails = true;
  const { screen, router } = await files([document_("quote"), note], {
    paged: async () => (fails ? new Response("{}", { status: 500 }) : new Response(PNG)),
  });
  await expect.element(screen.getByText("Outline of quote")).toBeVisible();
  fails = false;
  await router.navigate({ to: "/t/acme/w/notes/chats" } as never);
  await expect.element(screen.getByRole("heading", { level: 1, name: "Chats" })).toBeVisible();
  await router.navigate({ to: PAGE } as never);
  await expect.poll(() => document.querySelectorAll("li img")).toHaveLength(1);
});
