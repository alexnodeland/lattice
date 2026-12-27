/**
 * Searching what was said in a chat (portalr ADR-0120): from the title's menu, by Ctrl+Shift+F, as
 * the words are typed after a pause, with the words found marked, and going to a result, which
 * opens what holds it. Over a stand-in for artifactr's search (artifactr ADR-0121).
 */

import { onlineManager } from "@tanstack/react-query";
import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { axeViolations } from "../../ui/src/test/axe";
import { deliver, open } from "./test/app";
import { agent, alice, at, chat, EMOJI, FILES, hit, LOG, seenSearch, TOTAL } from "./test/search";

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

test("someone no longer allowed to read the chat is told, grantr is asked again, and the focus is on what was said", async () => {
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
  // The dialog stays, says so, and the field that can't be used is gone.
  const said = dialog.getByText("You can't read this chat any more, so it can't be searched.");
  await expect.element(said).toBeVisible();
  await expect.element(said).toHaveFocus();
  await expect.element(field).not.toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  await expect.element(dialog).not.toBeInTheDocument();
  // And the page offers no search any more.
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await expect.element(dialog).not.toBeInTheDocument();
});

test("an answer of nothing for a chat restricted meanwhile is not 'nothing found', but that it can't be read", async () => {
  await page.viewport(1280, 800);
  const revoked: string[] = [];
  const { dialog, field, fromMenu } = await chat({
    denied: revoked,
    says: () => {
      revoked.push("artifactr:read_history");
      return Response.json({ hits: [], next: null });
    },
  });
  await fromMenu();
  await field.fill("invoice");
  await expect
    .element(dialog.getByText("You can't read this chat any more, so it can't be searched."))
    .toBeVisible();
  expect(dialog.element().textContent).not.toContain("Nothing found");
});

test("a 401 is a refusal as a 403 is: the reader can't read the chat", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ detail: "no" }, { status: 401 }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect
    .element(dialog.getByText("You can't read this chat any more, so it can't be searched."))
    .toBeVisible();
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

test("a failed 'Show more' keeps what was shown, says so, and tries again", async () => {
  await page.viewport(1280, 800);
  let broken = true;
  const { dialog, field, fromMenu } = await chat({
    says: (_words, before) =>
      before === null
        ? Response.json({ hits: [FILES, TOTAL], next: "c1" })
        : broken
          ? Response.json({ detail: "boom" }, { status: 500 })
          : Response.json({ hits: [hit(9, "The invoice again.", [[4, 11]])], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  await dialog.getByRole("button", { name: "Show more" }).click();
  await expect.element(dialog.getByText(/More couldn't be read\./)).toBeVisible({ timeout: 8000 });
  // What was shown is still shown, and the server's words are not.
  expect(dialog.getByRole("listitem").elements().length).toBe(2);
  expect(dialog.element().textContent).not.toContain("boom");
  broken = false;
  await dialog.getByRole("button", { name: "Try again" }).click();
  await expect.element(dialog.getByText("The invoice again.")).toBeVisible();
  expect(dialog.getByRole("listitem").elements().length).toBe(3);
  await expect.element(dialog.getByText(/More couldn't be read\./)).not.toBeInTheDocument();
}, 30_000);

test("what was said since is found: an open 'nothing found' looks again when the chat grows, and a search is read again when it is opened", async () => {
  await page.viewport(1280, 800);
  let said = false;
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ hits: said ? [FILES] : [], next: null }),
  });
  await fromMenu();
  await field.fill("quokka");
  await expect.element(dialog.getByText(/Nothing found for "quokka"/)).toBeVisible();
  // Said while it is open: found without a keystroke.
  said = true;
  deliver(
    at(8, alice, {
      type: "message_posted",
      thread_id: "thr_1",
      message_id: "m9",
      content: "A quokka.",
    }),
  );
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  // Closed, and said again: opening it reads it again, and is not served from before.
  await userEvent.keyboard("{Escape}");
  const asked = seenSearch.length;
  said = false;
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await expect.poll(() => seenSearch.length).toBeGreaterThan(asked);
  await expect.element(dialog.getByText(/Nothing found for "quokka"/)).toBeVisible();
  expect(field.element()).toBeTruthy();
});

test("what the search shows isn't moved by what is said: a list with results stays as it is", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [FILES, TOTAL], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  const asked = seenSearch.length;
  deliver(
    at(8, alice, {
      type: "message_posted",
      thread_id: "thr_1",
      message_id: "m9",
      content: "More.",
    }),
  );
  await new Promise((done) => setTimeout(done, 600));
  expect(seenSearch.length).toBe(asked);
});

test("going to a result waits for the dialog to be gone: nothing is focused or marked while it is there", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [FILES], next: null }),
  });
  await fromMenu();
  await field.fill("invoice");
  const seen: boolean[] = [];
  const watch = new MutationObserver(() => {
    if (document.getElementById("said-2")?.dataset.found !== undefined) {
      seen.push(document.querySelector('[role="dialog"]') !== null);
    }
  });
  watch.observe(document.body, {
    attributes: true,
    subtree: true,
    attributeFilter: ["data-found"],
  });
  await dialog.getByRole("list", { name: "What was found" }).getByRole("button").click();
  await expect.poll(() => document.getElementById("said-2")?.dataset.found).toBe("");
  watch.disconnect();
  expect(seen).toEqual([false]);
});

test("a long unbroken word breaks inside the dialog, at the width of a small phone", async () => {
  await page.viewport(320, 640);
  const word = "x".repeat(300);
  const { dialog, field } = await chat({
    says: () => Response.json({ hits: [hit(2, `${word} invoice`, [[301, 308]])], next: null }),
  });
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await field.fill("invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  const box = dialog.element() as HTMLElement;
  expect(box.scrollWidth).toBeLessThanOrEqual(box.clientWidth);
  const row = dialog.getByRole("listitem").element().getBoundingClientRect();
  expect(row.right).toBeLessThanOrEqual(box.getBoundingClientRect().right);
  expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(
    document.documentElement.clientWidth,
  );
});

test("closing gives the focus back to what had it: the message box, or the menu's button", async () => {
  await page.viewport(1280, 800);
  const { dialog, screen, fromMenu } = await chat();
  const composer = screen.getByRole("textbox", { name: "Message" });
  await composer.click();
  await userEvent.keyboard("{Control>}{Shift>}f{/Shift}{/Control}");
  await expect.element(dialog).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(dialog).not.toBeInTheDocument();
  await expect.element(composer).toHaveFocus();
  await fromMenu();
  await userEvent.keyboard("{Escape}");
  await expect.element(dialog).not.toBeInTheDocument();
  await expect
    .element(screen.getByRole("button", { name: "The invoices", exact: true }))
    .toHaveFocus();
  // By the command: from the message box, and to it.
  await composer.fill("/search quokka");
  await userEvent.keyboard("{Enter}");
  await expect.element(dialog).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(composer).toHaveFocus();
});

test("/search takes at most what a search takes, and so does the field", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, screen } = await chat();
  await screen.getByRole("textbox", { name: "Message" }).fill(`/search ${"a".repeat(600)}`);
  await userEvent.keyboard("{Enter}");
  await expect.element(dialog).toBeVisible();
  expect((field.element() as HTMLInputElement).value.length).toBe(500);
  expect(field.element().getAttribute("maxlength")).toBe("500");
});

test("the way back to the search can be put away, and goes when something is sent", async () => {
  await page.viewport(1280, 800);
  const { dialog, screen, field, fromMenu } = await chat({
    says: () => Response.json({ hits: [FILES], next: null }),
  });
  const back = screen.getByRole("button", { name: "Back to the search" });
  const go = async () => {
    await fromMenu();
    await field.fill("invoice");
    await dialog.getByRole("list", { name: "What was found" }).getByRole("button").click();
    await expect.element(back).toBeVisible();
  };
  await go();
  await screen.getByRole("button", { name: "Stop offering the way back to the search" }).click();
  await expect.element(back).not.toBeInTheDocument();
  await go();
  await screen.getByRole("textbox", { name: "Message" }).fill("Thanks");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(back).not.toBeInTheDocument();
});

test("Ctrl+Shift+F opens it by the place of the F on a layout where the key types another letter", async () => {
  await page.viewport(1280, 800);
  const { dialog } = await chat();
  document.dispatchEvent(
    new KeyboardEvent("keydown", {
      key: "А",
      code: "KeyF",
      ctrlKey: true,
      shiftKey: true,
      bubbles: true,
    }),
  );
  await expect.element(dialog).toBeVisible();
});

test("one status region stays and changes what it says; an extract is an isolate", async () => {
  await page.viewport(1280, 800);
  const { dialog, field, fromMenu } = await chat({
    says: (words) => Response.json({ hits: words === "invoice" ? [FILES] : [], next: null }),
  });
  await fromMenu();
  const region = dialog.element().querySelector('[role="status"]');
  expect(region).not.toBeNull();
  await field.fill("zebra");
  await expect.element(dialog.getByText(/Nothing found/)).toBeVisible();
  expect(region?.textContent).toContain("Nothing found");
  await field.fill("invoice");
  await expect.element(dialog.getByRole("list", { name: "What was found" })).toBeVisible();
  expect(dialog.element().querySelector('[role="status"]')).toBe(region);
  expect(region?.textContent).toContain("1 found");
  const extract = dialog.getByRole("listitem").element().querySelector("span[class*=bidi]");
  expect(getComputedStyle(extract as Element).unicodeBidi).toBe("isolate");
});
