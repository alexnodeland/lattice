/**
 * A phone's message box (portalr ADR-0106): "+" opens the system's chooser at once, and one control
 * opens the chat's options as a sheet, named, that keeps the focus and gives it back: the model,
 * fixed while a turn runs, whether the agent asks first, and how full the chat is.
 */

import { afterEach, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { axeViolations } from "../../ui/src/test/axe";
import { open } from "./test/app";
import { serve as notes, WORLD } from "./test/notes";
import { sized } from "./test/size";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
});

const MODELS = {
  models: [
    { id: "default", label: "Default" },
    { id: "fast", label: "Fast", window: 32_000 },
    { id: "other", label: "Other", family: "Not a description" },
  ],
};
const UPLOADS = {
  allowed: true,
  limit: 1000,
  kinds: [{ kind: "word_document", extensions: [".docx"], limit: 1000, enabled: true }],
};
const serve: typeof notes = async (request, path) =>
  path === "/portalr/v1/models"
    ? Response.json(MODELS)
    : path.endsWith("/uploads")
      ? Response.json(UPLOADS)
      : path.endsWith("/context")
        ? Response.json(sized(14_200))
        : notes(request, path);

const at = (seq: number, event: unknown) => ({
  type: "event",
  seq,
  id: `evt_${seq}`,
  ts: "2026-10-27T09:00:00Z",
  workspace_id: "notes",
  actor: { kind: "user", id: "alice" },
  event,
});
/** A chat with nothing running: its model may be chosen. */
const QUIET = [at(1, { type: "thread_created", thread_id: "thr_q", title: "Quiet" })];

async function thread(path = "/t/acme/w/notes/threads/thr_1", log: unknown = WORLD) {
  await page.viewport(375, 667);
  const sent: { type: string; mode?: string; model?: string; content?: string }[] = [];
  const { screen } = await open(
    path,
    serve,
    (command) => {
      sent.push(command);
      return null;
    },
    log as typeof WORLD,
  );
  const box = screen.getByRole("textbox", { name: "Message" });
  await expect.element(box).toBeInTheDocument();
  const options = screen.getByRole("button", { name: /^Chat options/ });
  await expect.element(options).toBeVisible();
  return { screen, sent, box, options };
}

/** The options, opened with a tap, which reads the models: nothing had the focus before it. */
async function opened(path?: string, log?: unknown) {
  const there = await thread(path, log);
  await there.options.click();
  const sheet = there.screen.getByRole("dialog", { name: "Chat options" });
  await expect.element(sheet).toBeVisible();
  await expect
    .element(sheet.getByRole("radiogroup", { name: "Model" }), { timeout: 10_000 })
    .toBeVisible();
  return { ...there, sheet };
}

test("the options open as a sheet with nothing axe finds wrong, each choice a finger's size, and Done gives the focus back", async () => {
  const { screen, sheet, options } = await opened("/t/acme/w/notes/threads/thr_q", {
    artifactrLog: QUIET,
  });
  expect(sheet.element().getAttribute("aria-modal")).toBe("true");
  for (const radio of sheet.getByRole("radio").elements()) {
    expect(radio.getBoundingClientRect().height).toBeGreaterThanOrEqual(44);
  }
  expect(await axeViolations(sheet.element())).toEqual([]);
  await sheet.getByRole("button", { name: "Done" }).click();
  await expect.element(screen.getByRole("dialog")).not.toBeInTheDocument();
  await expect.element(options).toHaveFocus();
});

test("a model chosen is said by the control and sent with the next message", async () => {
  const { screen, sent, box, sheet } = await opened("/t/acme/w/notes/threads/thr_q", {
    artifactrLog: QUIET,
  });
  const models = sheet.getByRole("radiogroup", { name: "Model" });
  await expect.element(models.getByRole("radio", { name: "Default" })).toBeChecked();
  await expect
    .element(models.getByRole("radio", { name: "Fast" }))
    .toHaveAccessibleDescription("Small and quick. Reads up to 32,000 tokens.");
  // What isn't known is not said: no line from a family.
  expect(sheet.element().textContent).not.toContain("Not a description");
  await models.getByRole("radio", { name: "Fast" }).click();
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("button", { name: "Chat options: Fast" })).toHaveFocus();
  await box.fill("Hello");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.find((c) => c.type === "post_message")?.model).toBe("fast");
});

test("while a turn runs the model is fixed for it: the sheet says so, and its choices can't be taken", async () => {
  const { sheet } = await opened();
  const models = sheet.getByRole("radiogroup", { name: "Model" });
  await expect
    .element(models)
    .toHaveAccessibleDescription("The turn that is running keeps its model.");
  await expect.element(models.getByRole("radio", { name: "Fast" })).toBeDisabled();
});

test("the limits are the same sheet's, with nothing axe finds wrong: Escape goes back to the options, and then closes it", async () => {
  const { screen, sheet, options } = await opened("/t/acme/w/notes/threads/thr_q", {
    artifactrLog: QUIET,
  });
  const change = sheet.getByRole("button", { name: "Change limits" });
  await change.click();
  const most = sheet.getByRole("textbox", { name: "Most tokens with Default" });
  await expect.element(most).toHaveValue("32,000");
  // The keyboard a phone shows for it has digits alone.
  expect(most.element().getAttribute("inputmode")).toBe("numeric");
  const { height } = sheet.getByRole("button", { name: "Save" }).element().getBoundingClientRect();
  expect(height).toBeGreaterThanOrEqual(44);
  expect(await axeViolations(sheet.element())).toEqual([]);
  // What closes the sheet says it saves nothing.
  await expect.element(sheet.getByRole("button", { name: "Cancel" })).toBeVisible();
  expect(sheet.getByRole("button", { name: "Done" }).elements()).toHaveLength(0);
  await userEvent.keyboard("{Escape}");
  await expect.element(change).toHaveFocus();
  await expect.element(sheet.getByRole("button", { name: "Done" })).toBeVisible();
  expect(await axeViolations(sheet.element())).toEqual([]);
  await userEvent.keyboard("{Escape}");
  await expect.element(screen.getByRole("dialog")).not.toBeInTheDocument();
  await expect.element(options).toHaveFocus();
});

test("+ opens the system's chooser, with no sheet before it", async () => {
  const { screen } = await thread();
  const clicked = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => undefined);
  await screen.getByRole("button", { name: "Add files" }).click();
  expect(clicked.mock.instances.map((input) => (input as HTMLInputElement).type)).toEqual(["file"]);
  expect(screen.getByRole("dialog").elements()).toHaveLength(0);
});

test("written, Send stands where Answer stood: never both", async () => {
  const { screen, box } = await thread();
  // A window whose tray holds less than the question: its Answer is out of view, and the bar has it.
  await page.viewport(390, 520);
  const bar = () => document.querySelector("[data-thumb-bar]") as HTMLElement | null;
  await expect.poll(() => bar()?.checkVisibility()).toBe(true);
  await box.fill("Hello");
  await expect.element(screen.getByRole("button", { name: "Send" })).toBeVisible();
  expect(bar()?.checkVisibility() ?? false).toBe(false);
  await box.fill("");
  await expect.poll(() => bar()?.checkVisibility()).toBe(true);
  expect(
    (
      screen.getByRole("button", { name: "Send" }).query() as HTMLElement | null
    )?.checkVisibility() ?? false,
  ).toBe(false);
});
