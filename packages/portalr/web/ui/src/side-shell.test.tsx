/**
 * The app's frame (portalr ADR-0105): a panel beside the page that folds away and is remembered
 * folded, and over the page, as a dialog, where the window is too narrow for both.
 */

import type { MouseEvent } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { glyphs } from "./icons";
import { NavLink, SideNav } from "./side-nav";
import { SideShell } from "./side-shell";
import { axeViolations } from "./test/axe";
import { token } from "./test/colours";
import { Side } from "./test/side";
import { viewport } from "./test/viewport";

afterEach(() => localStorage.clear());

const button = (name: string) => page.getByRole("button", { name, exact: true });
const panel = () => document.querySelector("[data-side-panel]") as HTMLElement;

test("from 1024 pixels the panel stands beside the page, with the places, the chats and the account", async () => {
  await viewport(1280);
  const screen = await render(<Side />);
  const side = screen.getByRole("banner");
  await expect.element(side.getByRole("button", { name: "Workspace: rowe, maple" })).toBeVisible();
  await expect.element(side.getByRole("button", { name: "Search" })).toBeVisible();
  const places = side.getByRole("navigation", { name: "Places" });
  expect(
    places
      .getByRole("link")
      .elements()
      .map((each) => each.getAttribute("aria-label") ?? each.textContent),
  ).toEqual(["Home", "Inbox 4 waiting for you", "Files", "Automations"]);
  await expect
    .element(side.getByRole("list", { name: "Chats" }).getByRole("listitem").first())
    .toBeVisible();
  await expect.element(side.getByRole("button", { name: "Account: Ada Rowe" })).toBeVisible();
  const { right } = panel().getBoundingClientRect();
  const main = screen.getByRole("main").element();
  expect(main.getBoundingClientRect().left).toBeGreaterThanOrEqual(right);
  // The page is the window's, not a phone's: neither its bar nor its places along the foot.
  expect(document.querySelector("[data-tab-bar]")).toBeNull();
  expect(await axeViolations(document.body)).toEqual([]);
});

test("a chat says in words what its mark and its weight say to the eye", async () => {
  await viewport(1280);
  const screen = await render(<Side />);
  const chats = screen.getByRole("list", { name: "Chats" });
  const link = (name: string) => chats.getByRole("link", { name, exact: true });
  await expect.element(link("Move the photo library, needs you")).toBeVisible();
  await expect
    .element(link("Why the door sensor on the garden side drops out, working"))
    .toBeVisible();
  const moved = link("Kitchen quotes compared, changed since you read it").element();
  const still = link("Four days in Lisbon").element();
  expect(getComputedStyle(moved).fontWeight).toBe("600");
  expect(getComputedStyle(still).fontWeight).toBe("400");
});

test("the way to the rest of the chats is quieter than a chat, until it is the page shown", async () => {
  await viewport(1280);
  const screen = await render(<Side />);
  const colour = (name: string) =>
    getComputedStyle(screen.getByRole("link", { name, exact: true }).element()).color;
  expect(colour("All chats")).toBe(token("muted"));
  expect(colour("Four days in Lisbon")).toBe(token("fg"));
  screen.getByRole("link", { name: "All chats" }).element().setAttribute("aria-current", "page");
  await expect.poll(() => colour("All chats")).toBe(token("fg"));
});

test("the place shown is raised off the glass, and what waits is on the fill", async () => {
  await viewport(1280);
  const screen = await render(<Side />);
  const inbox = screen.getByRole("link", { name: "Inbox 4 waiting for you" }).element();
  expect(getComputedStyle(inbox).backgroundColor).toBe(token("raised"));
  const count = inbox.querySelector("[aria-hidden=true]:last-child") as HTMLElement;
  expect(count.textContent).toBe("4");
  expect(getComputedStyle(count).color).toBe(token("on-accent"));
});

test("folded away, it leaves a pill to bring it back, search and start a chat, and the browser remembers", async () => {
  await viewport(1280);
  const screen = await render(<Side />);
  await button("Hide the panel").click();
  expect(panel()).toBeNull();
  // A mouse's press moves no focus, so no tooltip is shown unasked.
  await expect.element(button("Show the panel")).not.toHaveFocus();
  await expect.element(button("Search")).toBeVisible();
  await expect.element(screen.getByRole("link", { name: "New chat" })).toBeVisible();
  expect(await axeViolations(document.body)).toEqual([]);

  await screen.unmount();
  await render(<Side />);
  expect(panel()).toBeNull();
  // By the keyboard, the focus goes to the button that undoes it, each way.
  (button("Show the panel").element() as HTMLElement).focus();
  await userEvent.keyboard("{Enter}");
  await expect.element(button("Hide the panel")).toHaveFocus();
  expect(localStorage.length).toBe(0);
  await userEvent.keyboard("{Enter}");
  await expect.element(button("Show the panel")).toHaveFocus();
});

test("narrower, it is folded, and opens over the page as a dialog that keeps the keyboard", async () => {
  await viewport(800);
  const screen = await render(<Side />);
  expect(panel()).toBeNull();
  await button("Show the panel").click();
  const dialog = screen.getByRole("dialog", { name: "Navigation" });
  await expect.element(dialog).toBeVisible();
  await expect.element(dialog).toHaveFocus();
  expect(document.querySelector("main")?.closest("[inert]")).not.toBeNull();
  expect(await axeViolations(document.body)).toEqual([]);

  // Tab from its last stop, the account, comes round to its first, the switcher.
  (dialog.getByRole("button", { name: "Account: Ada Rowe" }).element() as HTMLElement).focus();
  await userEvent.tab();
  await expect
    .element(dialog.getByRole("button", { name: "Workspace: rowe, maple" }))
    .toHaveFocus();

  await userEvent.keyboard("{Escape}");
  await expect.poll(() => panel()).toBeNull();
  await expect.element(button("Show the panel")).toHaveFocus();
  // Open over the page is for now alone: nothing is remembered.
  expect(localStorage.length).toBe(0);
});

test("over the page, a menu opened from it keeps its own Escape", async () => {
  await viewport(800);
  const screen = await render(<Side />);
  await button("Show the panel").click();
  await button("Workspace: rowe, maple").click();
  await expect.element(screen.getByRole("menu")).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("menu")).not.toBeInTheDocument();
  expect(panel()).not.toBeNull();
});

test("over the page, a place chosen closes it, and so does a press outside it, but no other press in it", async () => {
  await viewport(800);
  const screen = await render(<Side />);
  await button("Show the panel").click();
  await screen.getByText("Chats", { exact: true }).click();
  expect(panel()).not.toBeNull();
  await screen.getByRole("link", { name: "Files" }).click();
  expect(panel()).toBeNull();

  await button("Show the panel").click();
  (panel().previousElementSibling as HTMLElement).click();
  await expect.poll(() => panel()).toBeNull();
});

test("over the page, a link is heard by the app's router before the panel it is in closes", async () => {
  await viewport(800);
  const followed = vi.fn((event: MouseEvent) => event.preventDefault());
  const files = (
    // As a router's link: it goes there itself, and stops the browser loading the page anew.
    <a href="/files" onClick={followed}>
      Files
    </a>
  );
  await render(
    <SideShell
      switcher={null}
      account={null}
      places={
        <SideNav label="Places">
          <NavLink icon={glyphs.files} render={files}>
            Files
          </NavLink>
        </SideNav>
      }
    >
      The page
    </SideShell>,
  );
  await button("Show the panel").click();
  await page.getByRole("link", { name: "Files" }).click();
  await expect.poll(() => panel()).toBeNull();
  expect(followed).toHaveBeenCalledOnce();
});

test("widened while it is over the page, it stands beside it, and narrowed again it is folded", async () => {
  await viewport(800);
  await render(<Side />);
  await button("Show the panel").click();
  await page.viewport(1280, 800);
  await expect.poll(() => panel()?.getAttribute("role") ?? "beside").toBe("beside");
  await page.viewport(800, 800);
  await expect.poll(() => panel()).toBeNull();
});

test("a long list of chats scrolls inside the panel, and the account stays in reach", async () => {
  await viewport(1280);
  const screen = await render(<Side chats={60} />);
  const { bottom } = screen
    .getByRole("button", { name: "Account: Ada Rowe" })
    .element()
    .getBoundingClientRect();
  expect(bottom).toBeLessThan(800);
  const last = screen.getByRole("link", { name: "Older chat 60" }).element() as HTMLElement;
  last.focus();
  await expect.poll(() => last.getBoundingClientRect().bottom).toBeLessThan(bottom - 32);
  expect(window.scrollY).toBe(0);
});

test("the first stop is a link past the panel, to the content", async () => {
  await viewport(1280);
  const screen = await render(<Side />);
  await userEvent.tab();
  await expect.element(screen.getByRole("link", { name: "Skip to content" })).toHaveFocus();
});

test("a page with nothing to go between has the panel with where it is and the account alone", async () => {
  await viewport(1280);
  const screen = await render(<Side places={undefined} lists={undefined} search={undefined} />);
  await expect.element(screen.getByRole("navigation", { name: "Places" })).not.toBeInTheDocument();
  await expect.element(button("Account: Ada Rowe")).toBeVisible();
});

test("folded, what is scrolled to stops below the pill", async () => {
  await viewport(800);
  await render(
    <Side>
      <div style={{ height: "300vh" }} />
    </Side>,
  );
  window.scrollTo(0, 1000);
  const pill = document.querySelector("[data-frame-header]") as HTMLElement;
  const { top, bottom } = pill.getBoundingClientRect();
  expect(top).toBeGreaterThanOrEqual(0);
  const room = Number.parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop);
  expect(room).toBeGreaterThanOrEqual(bottom);
  window.scrollTo(0, 0);
});
