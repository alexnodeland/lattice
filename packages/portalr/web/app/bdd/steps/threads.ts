import { expect, type Page } from "@playwright/test";
import { goTo } from "./app";
import { Given, started, Then, When } from "./fixtures";
import { origin, session } from "./runs";

/** Each message is named for who posted it: the reader's are "You", the agent's "Assistant". */
export const posted = (page: Page, by: "You" | "Assistant") =>
  page
    .getByRole("log", { name: "Messages" })
    .getByRole("listitem", { name: by, exact: true })
    .last();

/** Start a chat by its name, on the page of every chat: its own page opens. */
async function startNamed(page: Page, title: string) {
  await goTo(page, "Chats");
  await page.getByRole("button", { name: "Name one first…" }).click();
  await page.getByRole("textbox", { name: "New chat's name" }).fill(title);
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
}

When("they start the chat {string}", async ({ page }, title: string) => {
  await startNamed(page, title);
});

When("they start a chat of their own", async ({ page, scenario }) => {
  scenario.thread = `Thread ${crypto.randomUUID().slice(0, 8)}`;
  await startNamed(page, scenario.thread);
  scenario.threadUrl = page.url();
});

When("they start a chat of their own by writing to the agent", async ({ page, scenario }) => {
  scenario.thread = `Thread ${crypto.randomUUID().slice(0, 8)}`;
  await box(page).fill(scenario.thread);
  await page.getByRole("button", { name: "Send" }).click();
});

/** Its page, by its heading; what they wrote on Home is its name and its first message. */
Then("their chat opens, and the assistant answers it", async ({ page, scenario }) => {
  const thread = started(scenario.thread);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(thread);
  await expect(posted(page, "You")).toContainText(thread);
  await expect(posted(page, "Assistant")).toContainText(`You said: ${thread}`);
});

When("they post {string}", async ({ page }, message: string) => {
  await page.getByRole("textbox", { name: "Message" }).fill(message);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(posted(page, "You")).toContainText(message);
});

When("they have the agent ask before it changes something", async ({ page }) => {
  await page.getByRole("button", { name: /^Chat options/ }).click();
  const options = page.getByRole("dialog", { name: "Chat options" });
  await options.getByRole("radio", { name: "Ask me" }).click();
  await expect(options.getByRole("radio", { name: "Ask me" })).toBeChecked();
  await page.keyboard.press("Escape");
});

Then("the message box says it asks first", async ({ page }) => {
  await expect(page.getByRole("button", { name: /^Chat options: .*Asks first$/ })).toBeVisible();
});

When("they have it compacted at {int} percent", async ({ page }, percent: number) => {
  const options = await limits(page);
  await options.getByRole("textbox", { name: "Compact at, in percent" }).fill(String(percent));
  await options.getByRole("button", { name: "Save" }).click();
});

/** The chat's limits, opened from the message box's options, or as they are open. */
async function limits(page: Page) {
  await page.getByRole("button", { name: /^Chat options/ }).click();
  const options = page.getByRole("dialog", { name: "Chat options" });
  await options.getByRole("button", { name: "Change limits" }).click();
  return options;
}

Then(
  "the choice of model says of {string} {string}",
  async ({ page }, model: string, words: string) => {
    await page.getByRole("button", { name: /^Chat options/ }).click();
    const models = page
      .getByRole("dialog", { name: "Chat options" })
      .getByRole("radiogroup", { name: "Model" });
    await expect(models.getByRole("radio", { name: model })).toHaveAccessibleDescription(words);
  },
);

When("they have it compacted with {string}", async ({ page }, way: string) => {
  const options = await limits(page);
  await options.getByRole("button", { name: /^How it is compacted/ }).click();
  await options.getByRole("radio", { name: way }).click();
  await options.getByRole("button", { name: "Save" }).click();
  await expect(options.getByRole("region", { name: "Chat size" })).toBeVisible();
  await page.keyboard.press("Escape");
});

Then("its limits say it is compacted with {string}", async ({ page }, way: string) => {
  const options = await limits(page);
  await expect(options.getByRole("button", { name: `How it is compacted ${way}` })).toBeVisible();
  await expect(options.getByText(/Set for this chat\.$/)).toBeVisible();
});

When("they have the newest {int} percent stay as it is", async ({ page }, percent: number) => {
  const options = page.getByRole("dialog", { name: "Chat options" });
  await options.getByRole("button", { name: /^How it is compacted/ }).click();
  await options.getByRole("textbox", { name: "Newest part, in percent" }).fill(String(percent));
  await options.getByRole("button", { name: "Save" }).click();
  await expect(options.getByRole("region", { name: "Chat size" })).toBeVisible();
  await page.keyboard.press("Escape");
});

Then("its limits say that the newest {int} percent stays", async ({ page }, percent: number) => {
  const options = await limits(page);
  await expect(options.getByText(`The newest ${percent}% stays as it is`)).toBeVisible();
});

When("they enter {string}", async ({ page }, line: string) => {
  const words = page.getByRole("textbox", { name: "Message" });
  await words.fill(line);
  await words.press("Enter");
});

/** The line where the chat was compacted, whatever it saved there. */
const COMPACTED = /^Compacted here/;

/** What a compaction says, once its line in the chat is pressed. */
const summary = (page: Page) => page.getByRole("dialog", { name: "Summary for the agent" });

When("they open what the agent reads of the older messages", async ({ page }) => {
  await page
    .getByRole("log", { name: "Messages" })
    .getByRole("button", { name: COMPACTED })
    .click();
});

/** By its command, as someone else would: the chat's page hears of it as of anyone's. */
When("they add {string} to its summary from elsewhere", async ({ page, request }, line: string) => {
  const older = page.getByRole("button", { name: COMPACTED });
  await expect(older).toBeVisible();
  const notes = `${origin()}/artifactr/v1/workspaces/notes`;
  const headers = { Authorization: `Bearer ${await session(page)}`, "X-Tenant": "acme" };
  const id = new URL(page.url()).pathname.split("/").at(-1);
  const read = await request.get(`${notes}/threads/${id}`, { headers });
  const thread = (await read.json()) as { compaction: { compaction_id: string } };
  const edited = await request.post(`${notes}/commands`, {
    headers,
    data: {
      type: "command",
      command_id: `elsewhere-${crypto.randomUUID()}`,
      command: {
        type: "edit_summary",
        thread_id: id,
        of: thread.compaction.compaction_id,
        adds: [line],
      },
    },
  });
  expect(await edited.json()).toMatchObject({ ok: true });
});

Then("the summary has {string} under {string}", async ({ page }, words: string, part: string) => {
  await expect(summary(page).getByRole("region", { name: part })).toContainText(words);
});

When("they take out {string} and add {string}", async ({ page }, words: string, line: string) => {
  const window = summary(page);
  await window.getByRole("button", { name: "Change the summary" }).click();
  await window
    .getByRole("button", { name: /^Take out / })
    .and(window.getByRole("button", { name: words }))
    .click();
  await window.getByRole("textbox", { name: "Add a line in your own words" }).fill(line);
  await window.getByRole("button", { name: "Save" }).click();
});

Then("the summary has no {string}", async ({ page }, words: string) => {
  await expect(summary(page).getByText(words)).toHaveCount(0);
});

When(/^they undo the (last change|compaction)$/, async ({ page }, what: string) => {
  await summary(page)
    .getByRole("button", { name: `Undo the ${what}` })
    .click();
  await summary(page).getByRole("button", { name: "Undo", exact: true }).click();
});

Then("the chat says {string}", async ({ page }, words: string) => {
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("log", { name: "Messages" }).getByText(words)).toBeVisible();
});

Then("it was made with the note {string}", async ({ page }, note: string) => {
  await summary(page).getByRole("button", { name: "How it was made" }).click();
  await expect(summary(page).getByText(note, { exact: true })).toBeVisible();
});

Then("the message box says {string}", async ({ page }, words: string) => {
  await expect(page.getByRole("status").filter({ hasText: words })).toBeVisible();
});

Then("the chat has their message {string}", async ({ page }, message: string) => {
  await expect(posted(page, "You")).toContainText(message);
});

Then("the chat's size says {string}", async ({ page }, words: string) => {
  await expect(page.getByRole("region", { name: "Chat size" })).toContainText(words);
});

Then("the assistant says {string}", async ({ page }, text: string) => {
  await expect(posted(page, "Assistant")).toContainText(text);
});

Then("the agent asks {string}", async ({ page }, question: string) => {
  await expect(page.getByRole("form", { name: "The agent asks" })).toContainText(question);
});

/**
 * An option of the agent's questions, by its label: a radio, which may be recommended, or a box.
 * Several questions are stepped (portalr ADR-0080): an option of a later question is a step on,
 * so Next is pressed first where the option isn't on this step.
 */
When("they choose {string}", async ({ page }, label: string) => {
  const asked = page.getByRole("form", { name: "The agent asks" });
  // One locator for either, so the click waits for the card: a count, which doesn't wait, read
  // before the card came found no radio and chose a checkbox that isn't there.
  const option = asked
    .getByRole("radio", { name: new RegExp(`^${label}( Recommended)?$`) })
    .or(asked.getByRole("checkbox", { name: label, exact: true }));
  await asked.waitFor();
  // On to the step that holds it, however many steps on it is; a set has a handful at most.
  for (let step = 0; step < 8 && (await option.count()) === 0; step += 1) {
    await asked.getByRole("button", { name: "Next" }).click();
  }
  await option.click();
});

When("they write {string}", async ({ page }, words: string) => {
  await page.getByRole("textbox", { name: "Your answer" }).fill(words);
});

/** Answer: on to the review where the questions are stepped, then the one Answer. */
When("they answer", async ({ page }) => {
  const asked = page.getByRole("form", { name: "The agent asks" });
  const next = asked.getByRole("button", { name: "Next" });
  for (let step = 0; step < 8 && (await next.count()) > 0; step += 1) {
    await next.click();
  }
  await asked.getByRole("button", { name: "Answer" }).click();
});

Then("the agent's questions say {string} was chosen", async ({ page }, label: string) => {
  const asked = page.getByRole("region", { name: "The agent asked" });
  await expect(asked.getByText(label, { exact: true })).toBeVisible();
});

Then("the chat says {int} turn(s) failed", async ({ page }, failed: number) => {
  await expect(
    page.getByRole("log", { name: "Messages" }).getByText("The assistant couldn't finish."),
  ).toHaveCount(failed);
});

When("they try it again", async ({ page }) => {
  await page.getByRole("button", { name: "Try again" }).click();
});

Then(
  "the chat says its turn reached its limit of {int} requests to the model",
  async ({ page }, limit: number) => {
    await expect(
      page
        .getByRole("log", { name: "Messages" })
        .getByText(
          `This turn reached its limit of ${limit} requests to the model. What it did is kept.`,
        ),
    ).toBeVisible();
  },
);

When("they go on", async ({ page }) => {
  await page.getByRole("button", { name: "Go on" }).click();
});

Then("the agent asks to run {string}", async ({ page }, tool: string) => {
  await expect(page.getByRole("region", { name: `Approve ${tool}?` })).toBeVisible();
});

When("they approve it", async ({ page }) => {
  await page.getByRole("button", { name: "Approve" }).click();
});

Then("they see the proposal {string}", async ({ page }, what: string) => {
  await expect(page.getByRole("region", { name: `Proposal: ${what}` })).toBeVisible();
});

When("they accept it", async ({ page }) => {
  await page.getByRole("button", { name: "Accept", exact: true }).click();
});

When("they reject it", async ({ page }) => {
  await page.getByRole("button", { name: "Reject", exact: true }).click();
});

// Once decided, a proposal is a line of the thread, not a card (portalr ADR-0092).
Then("the proposal is {string}", async ({ page }, status: string) => {
  await expect(
    page.getByRole("log").getByRole("listitem").filter({ hasText: status }),
  ).toBeVisible();
});

Then("the note says {string}", async ({ page }, text: string) => {
  const note = await proposedTo(page);
  const read = await page.evaluate(async (id) => {
    const session = JSON.parse(localStorage.getItem("portalr") ?? "{}") as {
      access_token?: string;
    };
    const response = await fetch(`/artifactr/v1/workspaces/notes/artifacts/${id}`, {
      headers: { Authorization: `Bearer ${session.access_token}`, "X-Tenant": "acme" },
    });
    return ((await response.json()) as { data: { text: string } }).data.text;
  }, note);
  expect(read).toBe(text);
});

/** The note the agent says it proposed an edit to: it names its own (tests/app/notes.py). */
export async function proposedTo(page: Page): Promise<string> {
  const answer = posted(page, "Assistant");
  await expect(answer).toContainText("proposed an edit to");
  const note = /proposed an edit to (art_[0-9a-f]+)/.exec((await answer.textContent()) ?? "")?.[1];
  if (note === undefined) {
    throw new Error("the assistant named no note");
  }
  return note;
}

When("they find the assistant's answer helpful", async ({ page }) => {
  await posted(page, "Assistant").getByRole("button", { name: "Helpful", exact: true }).click();
});

Then("the answer shows them finding it helpful", async ({ page }) => {
  await expect(
    posted(page, "Assistant").getByRole("button", { name: "Helpful", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
});

/** Past the 32,000 tokens the test application's model reads (`tests/app/notes.py`). */
const LONG = "All of the minutes, word for word. ".repeat(4500).trim();
const box = (page: Page) => page.getByRole("textbox", { name: "Message" });

When("they send more than the chat has room for", async ({ page }) => {
  await box(page).fill(LONG);
  await page.getByRole("button", { name: "Send" }).click();
});

Then("the chat says it wasn't sent, and they still have their words", async ({ page }) => {
  const said = page.getByRole("alert").filter({ hasText: "This chat doesn't have room" });
  await expect(said).toContainText("of 32,000 tokens used");
  await expect(said).toContainText("It wasn't sent. A shorter message would fit.");
  await expect(box(page)).toHaveValue(LONG);
});

When("they take their words to a new chat", async ({ page }) => {
  // The page's own: the panel has one beside its chats.
  await page.getByRole("main").getByRole("link", { name: "New chat" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("What should we work on?");
});

Then("the new chat has their words", async ({ page }) => {
  await expect(box(page)).toHaveValue(LONG);
  await expect(box(page)).toBeFocused();
});

/**
 * The server's first answer to a message is an error frame that names no command, and the message
 * never reaches it: as one that failed on the server's side does, the portal can't tell if it was
 * done. The stream is the page's own, which the test application serves.
 */
Given(
  "the server's first answer to a message is an error that names no command",
  async ({ page }) => {
    let failing = true;
    await page.routeWebSocket(/\/artifactr\/v1\/workspaces\/[^/]+\/stream/, (socket) => {
      const server = socket.connectToServer();
      socket.onMessage((message) => {
        const frame = typeof message === "string" ? (JSON.parse(message) as Frame) : null;
        if (failing && frame?.type === "command" && frame.command?.type === "post_message") {
          failing = false;
          socket.send(JSON.stringify({ type: "error", message: "command failed on the server" }));
          return;
        }
        server.send(message);
      });
    });
    // The page's stream is open already: it connects again through the route.
    await page.reload();
    await expect(page.getByRole("main")).toBeVisible();
  },
);

interface Frame {
  readonly type?: string;
  readonly command?: { readonly type?: string };
}

When("they go back to the chat {string}", async ({ page }, title: string) => {
  await page.getByRole("link", { name: title, exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
});

Then(
  "the chat has their message {string}, which may not have been sent",
  async ({ page }, message: string) => {
    const log = page.getByRole("log", { name: "Messages" });
    await expect(log.getByText(message)).toBeVisible();
    await expect(log.getByRole("button", { name: "Send again" })).toBeVisible();
  },
);

When("they press Send again on it", async ({ page }) => {
  await page
    .getByRole("log", { name: "Messages" })
    .getByRole("button", { name: "Send again" })
    .click();
});

Then("the chat has their message {string} once", async ({ page }, message: string) => {
  const log = page.getByRole("log", { name: "Messages" });
  const theirs = log.getByRole("listitem", { name: "You", exact: true });
  await expect(theirs).toHaveCount(1);
  await expect(theirs).toContainText(message);
  await expect(log.getByRole("button", { name: "Send again" })).toHaveCount(0);
});

Then("they are told that it may not have been sent", async ({ page }) => {
  await expect(page.getByRole("alert").getByText(/don't know whether that was sent/)).toBeVisible();
});

Then("the chat shows nothing of the message {string}", async ({ page }, message: string) => {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/./);
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue("");
  await expect(page.getByRole("log", { name: "Messages" }).getByText(message)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Send again" })).toHaveCount(0);
  await expect(page.getByText(message)).toHaveCount(0);
});
