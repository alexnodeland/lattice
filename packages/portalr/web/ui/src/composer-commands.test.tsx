/** The commands a message box takes (portalr ADR-0116): what is one, what lists them, what runs. */

import { afterEach, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";
import { Composer } from "./chat";
import { begunBy, type ComposerCommand, commandIn, type Ran } from "./composer-commands";

const command = (
  name: string,
  run: ComposerCommand["run"] = async () => ({}),
): ComposerCommand => ({ name, line: `Does ${name}`, run });

/** A box with three commands, the last one not the reader's to run. */
async function box(ran: Ran = {}, draft?: string) {
  const run = vi.fn(async (_rest: string) => ran);
  const onSend = vi.fn(async () => ({ outcome: "done" as const }));
  const commands = [
    { ...command("compact", run), takes: "a note" },
    command("context", run),
    { ...command("autocompact"), run: undefined },
  ];
  const screen = await render(
    // Room above it, where the list is.
    <div className="pt-60">
      <Composer onSend={onSend} commands={commands} {...(draft && { draft })} />
    </div>,
  );
  const words = screen.getByRole("textbox", { name: "Message" });
  await words.click();
  return { screen, words, run, onSend, list: screen.getByRole("listbox", { name: "Commands" }) };
}

afterEach(() => sessionStorage.clear());

test("only a known name, first and alone or with what follows it, is a command", () => {
  const commands = [command("compact"), command("context")];
  const found = (text: string) => {
    const one = commandIn(text, commands);
    return one && [one.command.name, one.rest];
  };
  expect(found("/compact")).toEqual(["compact", ""]);
  expect(found("  /Compact  keep the dates\nand names ")).toEqual([
    "compact",
    "keep the dates\nand names",
  ]);
  for (const message of [
    "/etc/hosts",
    "/compacted",
    "/",
    "compact",
    "see /compact",
    "/compact/x",
  ]) {
    expect(found(message), message).toBeNull();
  }
});

test("what is being written offers the commands it begins, until the name ends", () => {
  const commands = [command("compact"), command("context"), { ...command("copy"), run: undefined }];
  const offered = (text: string) => begunBy(text, commands).map(({ name }) => name);
  expect(offered("/")).toEqual(["compact", "context"]);
  expect(offered("/COM")).toEqual(["compact"]);
  expect(["/compact ", "/x", "", "a /", "/etc/hosts"].flatMap(offered)).toEqual([]);
});

test("a slash lists them with none chosen, the arrows choose, and Enter runs the one chosen", async () => {
  const { screen, words, run, onSend, list } = await box();
  await words.fill("/");
  await expect.element(list.getByRole("option")).toHaveLength(2);
  await expect.element(screen.getByRole("status").getByText("2 commands")).toBeInTheDocument();
  expect(words.element().getAttribute("aria-activedescendant")).toBeNull();
  // Nothing is chosen yet: Enter chooses the first and runs nothing.
  await userEvent.keyboard("{Enter}");
  expect(run).not.toHaveBeenCalled();
  const compact = list.getByRole("option", { name: /compact/ });
  await expect.element(compact).toHaveAttribute("aria-selected", "true");
  await userEvent.keyboard("{ArrowDown}{ArrowDown}");
  const context = list.getByRole("option", { name: /context/ });
  await expect.element(context).toHaveAttribute("aria-selected", "true");
  expect(words.element().getAttribute("aria-activedescendant")).toBe(context.element().id);
  await userEvent.keyboard("{ArrowUp}{Enter}");
  await expect.poll(() => run.mock.calls).toEqual([[""]]);
  await expect.element(words).toHaveValue("");
  await expect.element(list).not.toBeInTheDocument();
  expect(onSend).not.toHaveBeenCalled();
});

test("Tab finishes the name for what follows it, and the line is run, not sent", async () => {
  const { screen, words, run, onSend, list } = await box();
  await words.fill("/comp");
  await expect.element(list.getByRole("option")).toHaveLength(1);
  await userEvent.keyboard("{Tab}");
  await expect.element(words).toHaveValue("/compact ");
  await expect.element(words).toHaveFocus();
  await expect.element(list).not.toBeInTheDocument();
  await expect.element(screen.getByText("Add a note, or send it as it is.")).toBeVisible();
  await userEvent.keyboard("keep the dates");
  await expect.element(screen.getByText(/^Add a note/)).not.toBeInTheDocument();
  await userEvent.keyboard("{Enter}");
  await expect.poll(() => run.mock.calls).toEqual([["keep the dates"]]);
  expect(onSend).not.toHaveBeenCalled();
});

test("Escape closes the list and keeps the words, which open it again as they change", async () => {
  const { words, list } = await box();
  await words.fill("/co");
  await expect.element(list).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(list).not.toBeInTheDocument();
  await expect.element(words).toHaveValue("/co");
  await userEvent.keyboard("n");
  await expect.element(list.getByRole("option", { name: /context/ })).toBeVisible();
});

test("a press runs one that takes nothing, and finishes the name of one that may, the words focused", async () => {
  const { screen, words, run, list } = await box();
  await words.fill("/");
  await list.getByRole("option", { name: /context/ }).click();
  await expect.poll(() => run.mock.calls).toEqual([[""]]);
  await expect.element(words).toHaveFocus();
  await words.fill("/");
  await list.getByRole("option", { name: /compact/ }).click();
  await expect.element(words).toHaveValue("/compact ");
  await expect.element(words).toHaveFocus();
  expect(run).toHaveBeenCalledOnce();
  // As it is, from the button: the focus is on the words after, not on a button that is disabled.
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => run.mock.calls).toEqual([[""], [""]]);
  await expect.element(words).toHaveFocus();
});

test("a line is a draft until it has run, so that a reload meanwhile loses nothing, and stays one if it couldn't", async () => {
  const kept = () => Object.values({ ...sessionStorage });
  const { words, run } = await box({}, "th_1");
  let answer = (_ran: Ran) => {};
  run.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
  await words.fill("/compact it");
  await userEvent.keyboard("{Enter}");
  await expect.element(words).toHaveValue("");
  expect(kept()).toEqual(["/compact it"]);
  answer({});
  await expect.poll(kept).toEqual([]);
  await words.fill("/compact it");
  await userEvent.keyboard("{Enter}");
  await expect.element(words).toHaveValue("");
  answer({ kept: true });
  await expect.element(words).toHaveValue("/compact it");
  expect(kept()).toEqual(["/compact it"]);
});

test("what isn't a command is a message, a path as much as a name no command has", async () => {
  const { words, run, onSend } = await box();
  for (const message of ["/etc/hosts is wrong", "/compacted"]) {
    await words.fill(message);
    await userEvent.keyboard("{Enter}");
    await expect.poll(() => onSend.mock.lastCall).toEqual([message]);
  }
  expect(run).not.toHaveBeenCalled();
});

test("what came of one is said until the words change, and what it couldn't do keeps the words", async () => {
  const { screen, words } = await box({ kept: true, said: "Write a number." });
  await words.fill("/compact soon");
  await userEvent.keyboard("{Enter}");
  await expect.element(screen.getByText("Write a number.")).toBeVisible();
  await expect.element(words).toHaveValue("/compact soon");
  await userEvent.keyboard("er");
  await expect.element(screen.getByText("Write a number.")).not.toBeInTheDocument();
});

test("one the reader may not run isn't listed, and written out says so, never sent", async () => {
  const { screen, words, onSend, list } = await box();
  await words.fill("/auto");
  await expect.element(list).not.toBeInTheDocument();
  await words.fill("/autocompact 200k");
  await userEvent.keyboard("{Enter}");
  await expect.element(screen.getByText("You can't use /autocompact in this chat.")).toBeVisible();
  await expect.element(words).toHaveValue("/autocompact 200k");
  expect(onSend).not.toHaveBeenCalled();
});

test("a box with no commands has no list, and a slash is sent", async () => {
  const onSend = vi.fn(async () => ({ outcome: "done" as const }));
  const screen = await render(<Composer onSend={onSend} />);
  await screen.getByRole("textbox", { name: "Message" }).fill("/compact");
  await userEvent.keyboard("{Enter}");
  await expect.poll(() => onSend.mock.lastCall).toEqual(["/compact"]);
  expect(screen.getByRole("status").elements()).toHaveLength(0);
});
