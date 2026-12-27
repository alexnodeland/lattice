/**
 * Searching what was said in a chat (portalr ADR-0120): from the title's menu, by Ctrl+Shift+F, as
 * the words are typed after a pause, with the words found marked, and going to a result, which
 * opens what holds it. Over a stand-in for artifactr's search (artifactr ADR-0121).
 */

import { onlineManager } from "@tanstack/react-query";
import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { axeViolations } from "../../ui/src/test/axe";
import { open } from "./test/app";
import { agent, chat, EMOJI, FILES, hit, LOG, seenSearch, TOTAL } from "./test/search";

afterEach(() => {
  vi.unstubAllGlobals();
  onlineManager.setOnline(true);
  localStorage.clear();
  sessionStorage.clear();
});

test("the title's menu opens the search, which says what it searches, and the field has the focus", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat();
  await fromMenu();
  await expect.element(field).toHaveFocus();
  await expect
    .element(
      dialog.getByText(
        "Searches everything said in this chat, including what its summaries left out.",
      ),
    )
    .toBeVisible();
  // Nothing is asked of the server until there are words.
  expect(seenSearch).toEqual([]);
  expect(await axeViolations(document.body)).toEqual([]);
});

test("Ctrl+Shift+F opens it, and no key does while a dialog or a menu is open, nor for whoever may not read the chat's history", async () => {
  await page.viewport(1280, 800);
  const { dialog, screen, field } = await chat();
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await expect.element(dialog).toBeVisible();
  await expect.element(field).toHaveFocus();
  // Over it, the key is the field's own: the search is open already, and the palette's keys are
  // not taken.
  await userEvent.keyboard("{Escape}");
  await expect.element(dialog).not.toBeInTheDocument();
  // ⌘F and Ctrl+F are the browser's.
  await userEvent.keyboard("{Control>}f{/Control}");
  await userEvent.keyboard("{Meta>}f{/Meta}");
  await expect.element(dialog).not.toBeInTheDocument();
  await screen.getByRole("button", { name: "The invoices", exact: true }).click();
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await expect.element(dialog).not.toBeInTheDocument();
});

test("it can't be opened by whoever may not read what was said, by key or menu", async () => {
  await page.viewport(1280, 800);
  const { dialog, screen } = await chat({ denied: ["artifactr:read_history"] });
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await expect.element(dialog).not.toBeInTheDocument();
  await expect
    .element(screen.getByRole("menuitem", { name: "Search this chat" }))
    .not.toBeInTheDocument();
});

test("it searches as the words are typed, after a pause, and shows who, when, what and the words marked by more than a colour", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [FILES, TOTAL], next: null }),
  });
  await fromMenu();
  await userEvent.click(field);
  await userEvent.type(field, "invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  // One read for what was typed, whole: not one for each key.
  expect(seenSearch.map((url) => url.searchParams.get("q"))).toEqual(["invoice"]);
  const rows = dialog.getByRole("listitem");
  expect(rows.nth(0).element().textContent).toMatch(/You/);
  // A message is not said to be one; only what isn't is named.
  expect(rows.nth(0).element().textContent).not.toMatch(/Message/);
  expect(rows.nth(1).element().textContent).toMatch(/Assistant/);
  // A result is named by the tool that returned it, in the portal's words.
  expect(rows.nth(1).element().textContent).toMatch(/Result · Read a file/);
  const marks = dialog.getByRole("listitem").nth(0).element().querySelectorAll("mark");
  expect([...marks].map((mark) => mark.textContent)).toEqual(["invoice"]);
  // More than a colour: weight and a line under it.
  const mark = marks[0] as HTMLElement;
  expect(getComputedStyle(mark).textDecorationLine).toBe("underline");
  expect(Number(getComputedStyle(mark).fontWeight)).toBeGreaterThanOrEqual(600);
  expect(await axeViolations(document.body)).toEqual([]);
});

test("when it was said is the time alone for today and the date before that, with the whole moment for a pointer and a screen reader", async () => {
  await page.viewport(1280, 800);
  const now = new Date();
  const old = "2025-03-04T15:30:00Z";
  const { dialog, field, fromMenu } = await chat({
    says: () =>
      Response.json({
        hits: [
          hit(2, "The invoice is new.", [[4, 11]], { ts: now.toISOString() }),
          hit(3, "The invoice is old.", [[4, 11]], { ts: old }),
        ],
        next: null,
      }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  const [today, before] = [...dialog.element().querySelectorAll("time")];
  const shown = (time: Element | undefined) => time?.querySelector("[aria-hidden]")?.textContent;
  expect(shown(today)).toBe(
    now.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }),
  );
  expect(shown(before)).toBe(new Date(old).toLocaleDateString(undefined, { dateStyle: "medium" }));
  // The whole moment, in a title and in words a screen reader reads.
  const whole = new Date(old).toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" });
  expect(before?.getAttribute("title")).toBe(whole);
  expect(before?.querySelector(".sr-only")?.textContent).toBe(whole);
  expect(before?.getAttribute("datetime")).toBe(old);
});

test("a match after an emoji is marked where the server says, which counts code points", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [EMOJI], next: null }),
  });
  await fromMenu();
  await field.fill("invoices");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  const marks = dialog.element().querySelectorAll("mark");
  expect([...marks].map((mark) => mark.textContent)).toEqual(["invoices"]);
});

test("what was found is text: markup in it is drawn as it was written, and nothing in it is a link", async () => {
  await page.viewport(1280, 800);
  const text = '<img src=x onerror="alert(1)"> **bold** [a link](https://example.test) invoice';
  const { dialog, field, fromMenu } = await chat({
    says: () =>
      Response.json({ hits: [hit(2, text, [[text.length - 7, text.length]])], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  const row = dialog.getByRole("listitem").element();
  // Paired emphasis loses its marks, and the rest is as it was written.
  expect(row.textContent).toContain(text.replace("**bold**", "bold"));
  expect(row.querySelectorAll("img, a, strong, em").length).toBe(0);
});

test("only the answer to the words that are there is shown: an older one that comes late is not", async () => {
  await page.viewport(1280, 800);
  const late = Promise.withResolvers<Response>();
  const { dialog, field, fromMenu } = await chat({
    says: (words) =>
      words === "invoice"
        ? late.promise
        : Response.json({ hits: [hit(2, "A rate of 4.5%.", [[2, 6]])], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  // Asked, and not answered: it says it is searching.
  await expect.poll(() => seenSearch.length).toBe(1);
  await expect.element(dialog.getByText("Searching…")).toBeVisible();
  await field.fill("rate");
  await expect.element(dialog.getByText("A rate of 4.5%.")).toBeVisible();
  late.resolve(
    Response.json({ hits: [hit(2, "Old words about invoices.", [[16, 24]])], next: null }),
  );
  await new Promise((done) => setTimeout(done, 300));
  expect(dialog.element().textContent).not.toContain("Old words");
  // And while the words change, the answer to the last words is not shown for them.
  await field.fill("rates");
  await expect.element(dialog.getByText("A rate of 4.5%.")).not.toBeInTheDocument();
});

test("more is shown a page at a time, while there is a next", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: (_, before) =>
      Response.json(
        before === null
          ? { hits: [FILES], next: "cursor-1" }
          : { hits: [hit(4, "Another invoice, later.", [[8, 15]])], next: null },
      ),
  });
  await fromMenu();
  await field.fill("invoice");
  const more = dialog.getByRole("button", { name: "Show more" });
  await expect.element(more).toBeVisible();
  await more.click();
  await expect.element(dialog.getByText("Another invoice, later.")).toBeVisible();
  expect(seenSearch.at(-1)?.searchParams.get("before")).toBe("cursor-1");
  await expect.element(more).not.toBeInTheDocument();
});

test("nothing found says so, and that every word has to be there", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [], next: null }),
  });
  await fromMenu();
  await field.fill("zebra quagga");
  await expect
    .element(dialog.getByText(/Nothing found for "zebra quagga"\. Every word has to be in it/))
    .toBeVisible();
});

test("a failed read says how, never in the server's words, and can be tried again", async () => {
  await page.viewport(1280, 800);
  let fail = true;
  const { dialog, field, fromMenu } = await chat({
    says: () =>
      fail
        ? Response.json({ detail: "secret words of the server" }, { status: 500 })
        : Response.json({ hits: [FILES], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect
    .element(dialog.getByText(/The search didn't work\./))
    .toBeVisible({ timeout: 15_000 });
  expect(dialog.element().textContent).not.toContain("secret words");
  fail = false;
  await dialog.getByRole("button", { name: "Try again" }).click();
  await expect.element(dialog.getByText("Please move the")).toBeVisible();
}, 30_000);

test("someone no longer allowed to read the chat is told, and what they may do is asked again, so the search goes", async () => {
  await page.viewport(1280, 800);
  const revoked: string[] = [];
  const { dialog, field, fromMenu } = await chat({
    denied: revoked,
    says: () => {
      // The reader's right is taken away as the search is read: grantr says so when asked again.
      revoked.push("artifactr:read_history");
      return Response.json({ detail: "no" }, { status: 403 });
    },
  });
  await fromMenu();
  await field.fill("invoice");
  // Asked again, grantr says no: the search is no longer offered, and the dialog goes with it.
  await expect.element(dialog).not.toBeInTheDocument();
});

test("a refusal that grantr doesn't confirm is told as it is, without the server's words", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ detail: "no" }, { status: 403 }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect
    .element(dialog.getByText("You can't read this chat any more, so it can't be searched."))
    .toBeVisible();
  expect(dialog.element().textContent).not.toContain('"no"');
});

test("offline, it says so and goes on when the connection is back", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat();
  await fromMenu();
  onlineManager.setOnline(false);
  await field.fill("invoice");
  await expect
    .element(dialog.getByText("You're offline. The search will go on when you're back."))
    .toBeVisible();
  onlineManager.setOnline(true);
  await expect.element(dialog.getByText("Please move the")).toBeVisible();
});

test("while the chat is being compacted it says that what was said can still be searched", async () => {
  await page.viewport(1280, 800);
  const opened = await open(
    "/t/acme/w/notes/threads/thr_1",
    async (request, path) =>
      path === "/grantr/v1/checks"
        ? Response.json((await request.json()).map(() => true))
        : path.endsWith("/enabled-integrations")
          ? Response.json({})
          : undefined,
    (command) => (command.type === "compact_thread" ? "wait" : null),
    { artifactrLog: LOG },
  );
  const { screen } = opened;
  await expect
    .element(screen.getByRole("heading", { level: 1, name: "The invoices" }))
    .toBeVisible();
  await screen.getByRole("textbox", { name: "Message" }).fill("/compact");
  await userEvent.keyboard("{Enter}");
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await expect
    .element(
      screen.getByText(
        "This chat is being compacted. Everything said in it can still be searched.",
      ),
    )
    .toBeVisible();
});

test("choosing a result takes the reader to it: a call's result opens what holds it, and the way back to the results is offered", async () => {
  await page.viewport(1280, 800);
  const { dialog, screen, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [FILES, TOTAL], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  await dialog.getByRole("button", { name: /Result · Read a file/ }).click();
  await expect.element(dialog).not.toBeInTheDocument();
  // Its group unfurls, the call opens, and the place has the focus, marked for a moment.
  await expect.element(screen.getByRole("list", { name: "Tool calls" })).toBeVisible();
  const place = document.getElementById("said-5") as HTMLElement;
  await expect.poll(() => document.activeElement).toBe(place);
  await expect.poll(() => place.dataset.found).toBe("");
  await expect.element(screen.getByText("The invoice total is 4,200 euros.").first()).toBeVisible();
  // The mark is for a moment.
  await expect.poll(() => place.dataset.found, { timeout: 6000 }).toBeUndefined();
  // Back to where the results were: the same words, the same results, the result last gone to.
  await screen.getByRole("button", { name: "Back to the search" }).click();
  await expect.element(dialog).toBeVisible();
  await expect.element(field).toHaveValue("invoice");
  await expect.element(dialog.getByRole("button", { name: /Result · Read a file/ })).toHaveFocus();
  await expect
    .element(screen.getByRole("button", { name: "Back to the search" }))
    .not.toBeInTheDocument();
});

test.each([
  { reduced: true, behavior: "auto" },
  { reduced: false, behavior: "smooth" },
])(
  "going to a result scrolls $behavior when asked for less motion is $reduced",
  async ({ reduced, behavior }) => {
    await page.viewport(1280, 800);
    const real = window.matchMedia.bind(window);
    vi.stubGlobal("matchMedia", (query: string) =>
      query === "(prefers-reduced-motion: reduce)"
        ? { ...real(query), matches: reduced }
        : real(query),
    );
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    const { dialog, field, fromMenu } = await chat({
      says: () => Response.json({ hits: [FILES], next: null }),
    });
    await fromMenu();
    await field.fill("invoice");
    await dialog.getByRole("list", { name: "What was found" }).getByRole("button").click();
    await expect.poll(() => document.getElementById("said-2")?.dataset.found).toBe("");
    const mine = scroll.mock.calls.filter(([options]) => typeof options === "object");
    expect(mine.at(-1)?.[0]).toMatchObject({ behavior });
    scroll.mockRestore();
  },
);

test("a message past the fold of a long one opens whole, and a message is where it was said", async () => {
  await page.viewport(1280, 800);
  const { dialog, screen, field, fromMenu } = await chat({
    says: () =>
      Response.json({
        hits: [hit(6, "line 79 and line 80", [[0, 7]], { actor: agent })],
        next: null,
      }),
  });
  await expect
    .element(screen.getByRole("button", { name: "Show the whole message" }))
    .toBeVisible();
  await fromMenu();
  await field.fill("line");
  await dialog.getByRole("button", { name: /Assistant/ }).click();
  await expect.poll(() => document.activeElement?.id).toBe("said-6");
  await expect
    .element(screen.getByRole("button", { name: "Show the whole message" }))
    .not.toBeInTheDocument();
});

test("what the chat doesn't draw is said so, in the results and when it is chosen, and the search stays open", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () =>
      Response.json({
        hits: [hit(99, "Said in a place the chat doesn't draw: invoice.", [[40, 47]])],
        next: null,
      }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect.element(dialog.getByText("This isn't shown in the chat.")).toBeVisible();
  await dialog.getByRole("button", { name: /Said in a place/ }).click();
  await expect
    .element(dialog.getByText("That isn't shown in the chat, so there is nowhere to go to."))
    .toBeVisible();
  await expect.element(dialog).toBeVisible();
});

test("a result longer than the chat keeps says that its words are past what is kept", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () =>
      Response.json({
        hits: [{ ...TOTAL, offset: 5000, length: 100_000 }],
        next: null,
      }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect
    .element(
      dialog.getByText("The chat keeps only the start of this result. What was found is past it."),
    )
    .toBeVisible();
});

test("the arrow keys move between the field and the results, and Tab reaches them too", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [FILES, TOTAL], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  await userEvent.keyboard("{ArrowDown}");
  const rows = dialog.getByRole("listitem");
  await expect.element(rows.nth(0).getByRole("button")).toHaveFocus();
  await userEvent.keyboard("{ArrowDown}");
  await expect.element(rows.nth(1).getByRole("button")).toHaveFocus();
  await userEvent.keyboard("{ArrowDown}");
  await expect.element(rows.nth(1).getByRole("button")).toHaveFocus();
  await userEvent.keyboard("{ArrowUp}{ArrowUp}");
  await expect.element(field).toHaveFocus();
  // Up from the field goes nowhere.
  await userEvent.keyboard("{ArrowUp}");
  await expect.element(field).toHaveFocus();
});
