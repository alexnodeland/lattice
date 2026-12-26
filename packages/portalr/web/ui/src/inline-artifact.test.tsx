import { type ComponentProps, useRef, useState } from "react";
import { expect, onTestFinished, test } from "vitest";
import { page, userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { json, markdown } from "./artifacts";
import { Messages } from "./chat";
import { IconButton } from "./icon-button";
import { glyphs } from "./icons";
import { InlineArtifact } from "./inline-artifact";
import { nativeFile } from "./native-file";
import { axeViolations } from "./test/axe";
import { UI_RENDERERS } from "./ui-renderers";

/** A field whose value is the state a full view must keep. */
function Draft() {
  const [text, setText] = useState("");
  return (
    <label>
      Draft
      <input value={text} onChange={(event) => setText(event.target.value)} />
    </label>
  );
}

function InThread({ kind }: { kind?: string }) {
  return (
    <div>
      <button type="button">Before</button>
      <Messages>
        <InlineArtifact
          name="Plan"
          {...(kind !== undefined && { kind })}
          open={<a href="#plan" aria-label="the router's link" />}
        >
          <Draft />
        </InlineArtifact>
      </Messages>
    </div>
  );
}

test("an artifact of a kind is named above what it draws, with its page in reach", async () => {
  const screen = await render(<InThread kind="Note" />);
  const entry = screen.getByRole("listitem", { name: "Plan" });
  await expect.element(entry.getByText("Note", { exact: true })).toBeVisible();
  await expect.element(entry.getByText("Plan", { exact: true })).toBeVisible();
  await expect.element(entry.getByRole("link", { name: "Open its page" })).toBeVisible();
  expect(await axeViolations(screen.container)).toEqual([]);
});

test("without a kind, as an app's, it has no name above it nor a full view of its own", async () => {
  const screen = await render(<InThread />);
  expect(screen.getByRole("button", { name: "Full view" }).elements()).toHaveLength(0);
  await expect.element(screen.getByRole("textbox", { name: "Draft" })).toBeVisible();
});

test("its full view fills the window as a modal, keeps what was entered, and returns", async () => {
  const screen = await render(<InThread kind="Form" />);
  await screen.getByRole("textbox", { name: "Draft" }).fill("half an answer");
  const open = screen.getByRole("button", { name: "Full view" });
  await open.click();
  const full = screen.getByRole("dialog", { name: "Plan" });
  await expect.element(full).toHaveAttribute("aria-modal", "true");
  const back = full.getByRole("button", { name: "Back to the page" });
  await expect.poll(() => document.activeElement).toBe(back.element());
  await expect.element(full.getByRole("textbox", { name: "Draft" })).toHaveValue("half an answer");
  // The page behind it is inert.
  expect(
    screen.getByRole("button", { name: "Before" }).element().closest("[inert]"),
  ).not.toBeNull();
  await back.click();
  await expect.element(full).not.toBeInTheDocument();
  expect(document.querySelector("[inert]")).toBeNull();
  await expect
    .element(screen.getByRole("textbox", { name: "Draft" }))
    .toHaveValue("half an answer");
  await expect.poll(() => document.activeElement?.getAttribute("aria-label")).toBe("Full view");
});

test("Escape returns a full view, unless something inside took it first", async () => {
  const screen = await render(
    <Messages>
      <InlineArtifact name="Plan" kind="Note" open={null}>
        <input
          aria-label="Keeps Escape"
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
            }
          }}
        />
      </InlineArtifact>
    </Messages>,
  );
  await screen.getByRole("button", { name: "Full view" }).click();
  await screen.getByRole("textbox", { name: "Keeps Escape" }).click();
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("dialog", { name: "Plan" })).toBeVisible();
  await screen.getByRole("button", { name: "Back to the page" }).click();
  await screen.getByRole("button", { name: "Full view" }).click();
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("dialog")).not.toBeInTheDocument();
});

test("the header's actions: Open its page, then Full view; in the full view, Back to the page alone", async () => {
  const screen = await render(<InThread kind="Note" />);
  const entry = screen.getByRole("listitem", { name: "Plan" });
  const actions = [...entry.element().querySelectorAll("a[aria-label], button[aria-label]")].map(
    (each) => each.getAttribute("aria-label"),
  );
  expect(actions).toEqual(["Open its page", "Full view"]);
  expect(entry.getByRole("link", { name: "Open its page" }).element().getAttribute("href")).toBe(
    "#plan",
  );
  await entry.getByRole("button", { name: "Full view" }).click();
  const full = screen.getByRole("dialog", { name: "Plan" });
  await expect.element(full.getByRole("button", { name: "Back to the page" })).toBeVisible();
  expect(full.getByRole("link", { name: "Open its page" }).elements()).toHaveLength(0);
});

test("in the full view, the back button's tooltip shows above it, and one Escape leaves", async () => {
  const screen = await render(<InThread kind="Note" />);
  screen.getByRole("button", { name: "Full view" }).element().focus();
  await userEvent.keyboard("{Enter}");
  const full = screen.getByRole("dialog", { name: "Plan" });
  await expect.element(full).toBeVisible();
  // The back button's tooltip shows above the full view, not under it.
  await userEvent.hover(full.getByRole("button", { name: "Back to the page" }));
  const tip = page.getByText("Back to the page", { exact: true });
  await expect.element(tip).toBeVisible();
  const box = tip.element().getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  expect(tip.element().contains(hit)).toBe(true);
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("dialog")).not.toBeInTheDocument();
});

test("in the full view, Escape on another icon button's tooltip closes the tooltip alone", async () => {
  const screen = await render(
    <Messages>
      <InlineArtifact name="Plan" kind="Note" open={null}>
        <Draft />
        <IconButton label="Zoom in" icon={glyphs.maximize2} />
      </InlineArtifact>
    </Messages>,
  );
  await screen.getByRole("button", { name: "Full view" }).click();
  const full = screen.getByRole("dialog", { name: "Plan" });
  await full.getByRole("textbox", { name: "Draft" }).click();
  await userEvent.hover(full.getByRole("button", { name: "Zoom in" }));
  const tip = page.getByText("Zoom in", { exact: true });
  await expect.element(tip).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(tip).not.toBeInTheDocument();
  await expect.element(full).toBeVisible();
});

test("in the full view, Escape with a field focused and the back button hovered keeps the full view", async () => {
  // The back button passes Escape on, but the Escape is the field's, not the back button's:
  // the full view leaves only on an Escape at its back button, or one nothing inside took.
  const screen = await render(<InThread kind="Form" />);
  await screen.getByRole("button", { name: "Full view" }).click();
  const full = screen.getByRole("dialog", { name: "Plan" });
  await full.getByRole("textbox", { name: "Draft" }).click();
  await userEvent.hover(full.getByRole("button", { name: "Back to the page" }));
  await expect.element(page.getByText("Back to the page", { exact: true })).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(full).toBeVisible();
});

test("every kind the kit draws is shown in its thread; one shown as JSON isn't", () => {
  expect(markdown().inline).toBe(true);
  expect(nativeFile().inline).toBe(true);
  expect(UI_RENDERERS.map(([kind, renderer]) => [kind, renderer.inline])).toEqual([
    ["form", true],
    ["submission", true],
    ["dashboard", true],
    ["app", true],
  ]);
  expect(json.inline).toBeUndefined();
});

/** The router's link to a file's versions, which takes its words from where it is put. */
function All({ children, ...props }: ComponentProps<"a">) {
  return (
    <a href="#plan-versions" {...props}>
      {children}
    </a>
  );
}

/** A chat with a pane beside it, two files in the chat, and a button of the page's own. */
/** With no kind, as an app has none, the first is drawn as an app is. */
function WithPane({ kind }: { kind: string | null }) {
  const [there, setThere] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const beside = (name: string) => ({
    shown: there === name,
    onShow: () => setThere(name),
    onWrite: () => {},
    onClose: () => {
      setThere(null);
      button.current?.focus();
    },
  });
  return (
    <main className={there === null ? "" : "as-beside-pane"}>
      <button ref={button} type="button">
        File beside the chat
      </button>
      <Messages>
        <InlineArtifact
          name="Plan"
          {...(kind !== null && { kind })}
          open={<a href="#plan" aria-label="the router's link" />}
          version={{ shown: 3, all: <All /> }}
          beside={beside("Plan")}
        >
          <Draft />
          <iframe title="An app" srcDoc="<p>Running</p>" data-testid="frame" />
        </InlineArtifact>
        <InlineArtifact name="Budget" kind="Note" open={null} beside={beside("Budget")}>
          <p>Forty pounds</p>
        </InlineArtifact>
      </Messages>
    </main>
  );
}

for (const kind of ["Form", null]) {
  test(`what is in a file goes on as it moves beside the chat, fills the window and comes back${kind ? "" : ", an app's too"}`, async () => {
    await page.viewport(1280, 800);
    onTestFinished(() => page.viewport(414, 896));
    const screen = await render(<WithPane kind={kind} />);
    const draft = screen.getByRole("textbox", { name: "Draft" });
    const frame = screen.getByTestId("frame").element() as HTMLIFrameElement;
    await expect.poll(() => frame.contentDocument?.body.textContent).toBe("Running");
    let loads = 0;
    frame.addEventListener("load", () => {
      loads += 1;
    });
    // What the app holds in its own page, which a load would take with it.
    (frame.contentDocument as Document).body.dataset.count = "7";
    await draft.fill("half an answer");
    const field = draft.element();
    const entry = screen.getByRole("listitem", { name: "Plan" });
    await entry.getByRole("button", { name: "Show beside the chat" }).click();
    const pane = screen.getByRole("region", { name: "Plan, beside the chat" });
    await expect.element(pane).toBeVisible();
    // The focus went with it, and its place in the chat is a card that says where it is.
    await expect.element(pane.getByRole("button", { name: "Close" })).toHaveFocus();
    await expect.element(entry.getByText(/beside the chat$/i)).toBeVisible();
    const card = entry.getByRole("button", { name: /^Plan .*Full view$/ });
    if (kind) {
      await card.click();
      const full = screen.getByRole("dialog", { name: "Plan" });
      await expect.element(full.getByRole("button", { name: "Back to the page" })).toHaveFocus();
      await userEvent.keyboard("{Escape}");
    } else {
      // An app's full view is its own, with its own way back: its card opens no other.
      expect(card.elements()).toHaveLength(0);
    }
    await expect.element(pane).toBeVisible();
    await pane.getByRole("button", { name: "Close" }).click();
    await expect.element(pane).not.toBeInTheDocument();
    await expect
      .element(screen.getByRole("button", { name: "File beside the chat" }))
      .toHaveFocus();
    // The same field, with its words, and the same page in the frame.
    expect(draft.element()).toBe(field);
    await expect.element(draft).toHaveValue("half an answer");
    expect([loads, frame.contentDocument?.body.dataset.count]).toEqual([0, "7"]);
  });
}

test("the pane is at the window's end, as tall as the window less its gutters, with its row in reach as it scrolls", async () => {
  await page.viewport(1280, 800);
  onTestFinished(() => page.viewport(414, 896));
  const screen = await render(<WithPane kind="Form" />);
  await screen
    .getByRole("listitem", { name: "Plan" })
    .getByRole("button", { name: "Show beside the chat" })
    .click();
  const pane = screen.getByRole("region", { name: "Plan, beside the chat" });
  const box = pane.element().getBoundingClientRect();
  expect([box.top, innerHeight - box.bottom, innerWidth - box.right]).toEqual([12, 12, 12]);
  expect(
    [...pane.element().querySelectorAll("a, button")].map(
      (each) => each.getAttribute("aria-label") ?? each.textContent,
    ),
  ).toEqual(["Close", "Full view", "Version 3", "Open its page"]);
  expect(pane.getByRole("link", { name: "Version 3" }).element().getAttribute("href")).toBe(
    "#plan-versions",
  );
  expect(await axeViolations(screen.container)).toEqual([]);
  const tall = document.createElement("div");
  tall.style.height = "3000px";
  pane.element().append(tall);
  onTestFinished(() => tall.remove());
  pane.element().scrollTo(0, 1500);
  await expect.element(pane.getByRole("button", { name: "Close" })).toBeInViewport();
});

test("one file is in the pane: another put there sends the first back to its card", async () => {
  await page.viewport(1280, 800);
  onTestFinished(() => page.viewport(414, 896));
  const screen = await render(<WithPane kind="Form" />);
  const entry = (name: string) => screen.getByRole("listitem", { name });
  await entry("Plan").getByRole("button", { name: "Show beside the chat" }).click();
  await entry("Budget").getByRole("button", { name: "Show beside the chat" }).click();
  await expect
    .element(screen.getByRole("region", { name: "Budget, beside the chat" }))
    .toBeVisible();
  expect(screen.getByRole("region", { name: /beside the chat/ }).elements()).toHaveLength(1);
  await expect.element(entry("Plan").getByRole("textbox", { name: "Draft" })).toBeVisible();
});
