import { expect, type Page, type WebSocketRoute } from "@playwright/test";
import { Given, Then, When } from "./fixtures";

/**
 * What a scenario watched of the workspace's streams: each socket the page opened, and each
 * request for a fresh token.
 */
type Streams = {
  sockets: WebSocketRoute[];
  renewals: number;
  cutAt: number;
  /** The code to close with after the first part of an answer, once armed. */
  midAnswer: number | null;
  cutMidAnswer: boolean;
};

const watching = new WeakMap<Page, Streams>();

const streams = (page: Page): Streams => {
  const found = watching.get(page);
  if (found === undefined) {
    throw new Error("the streams were not set to be cut: say so before signing in");
  }
  return found;
};

/** A stream is the one to a workspace's `/stream`, whichever library's. */
Given("the workspace's streams can be cut", async ({ page }) => {
  const made: Streams = {
    sockets: [],
    renewals: 0,
    cutAt: 0,
    midAnswer: null,
    cutMidAnswer: false,
  };
  watching.set(page, made);
  await page.routeWebSocket(/\/workspaces\/[^/]+\/stream/, (socket) => {
    const server = socket.connectToServer();
    let ended = false;
    socket.onMessage((message) => server.send(message));
    server.onMessage((message) => {
      if (ended) return;
      socket.send(message);
      // Between two parts of an answer: the first is sent on, nothing after it is.
      const frame = typeof message === "string" ? (JSON.parse(message) as { type?: string }) : {};
      if (made.midAnswer !== null && frame.type === "live") {
        ended = true;
        made.cutMidAnswer = true;
        const code = made.midAnswer;
        made.midAnswer = null;
        made.cutAt = made.sockets.length;
        made.renewals = 0;
        void socket.close({ code, reason: "cut by the scenario" });
      }
    });
    made.sockets.push(socket);
  });
  page.on("request", (request) => {
    if (request.url().includes("grant_type=refresh_token")) {
      made.renewals += 1;
    }
  });
});

When("they write half a sentence in the message box", async ({ page }) => {
  await page.getByRole("textbox", { name: "Message" }).fill("half a sen");
});

/** Closes the page's side with a code of its own, as the server does. */
When("the workspace's stream is closed with {int}", async ({ page }, code: number) => {
  const made = streams(page);
  await expect.poll(() => made.sockets.length).toBeGreaterThan(0);
  made.cutAt = made.sockets.length;
  made.renewals = 0;
  await made.sockets.at(-1)?.close({ code, reason: "cut by the scenario" });
});

/** The latest of the chat's own connection: artifactr's, which the chat's page shows the state of. */
const chatsStream = (made: Streams) =>
  made.sockets.filter((s) => s.url().includes("/artifactr/")).at(-1);

When("the chat's stream is closed with {int}", async ({ page }, code: number) => {
  const made = streams(page);
  await expect.poll(() => chatsStream(made)).toBeDefined();
  made.cutAt = made.sockets.length;
  made.renewals = 0;
  await chatsStream(made)?.close({ code, reason: "cut by the scenario" });
});

/** Closes it again on the connection that came back, once caught up, keeping the renewals. */
When("the chat's stream is closed again with {int}", async ({ page }, code: number) => {
  const made = streams(page);
  await expect.poll(() => made.sockets.length).toBeGreaterThan(made.cutAt);
  made.cutAt = made.sockets.length;
  await page.waitForTimeout(1500); // for it to be caught up, as a server that goes live and refuses
  await chatsStream(made)?.close({ code, reason: "cut by the scenario" });
});

When(
  "the workspace's stream will be closed with {int} after the first part of an answer",
  async ({ page }, code: number) => {
    streams(page).midAnswer = code;
  },
);

When("the token can no longer be renewed", async ({ page }) => {
  await page.route(/grant_type=refresh_token/, (route) =>
    route.fulfill({
      status: 400,
      contentType: "application/json",
      body: JSON.stringify({ error: "invalid_grant", error_description: "revoked" }),
    }),
  );
});

Then("the stream comes back, after one renewal of the token", async ({ page }) => {
  const made = streams(page);
  await expect.poll(() => made.sockets.length).toBeGreaterThan(made.cutAt);
  await expect.poll(() => made.renewals).toBe(1);
});

Then("the stream comes back, with no renewal of the token", async ({ page }) => {
  const made = streams(page);
  await expect.poll(() => made.sockets.length).toBeGreaterThan(made.cutAt);
  expect(made.renewals).toBe(0);
});

Then("the page says {string}", async ({ page }, words: string) => {
  await expect(page.getByRole("alert").getByText(words)).toBeVisible();
});

Then("there is a button to check again", async ({ page }) => {
  await expect(page.getByRole("button", { name: "Check again" })).toBeVisible();
  expect(streams(page).sockets.filter((s) => s.url().includes("/artifactr/"))).toHaveLength(1);
});

Then("there is a button to connect now", async ({ page }) => {
  await expect(page.getByRole("button", { name: "Connect now" })).toBeVisible();
});

Then("the token was renewed once in all", async ({ page }) => {
  await page.waitForTimeout(2000); // for a second renewal, if there were one
  expect(streams(page).renewals).toBe(1);
});

Then("the half sentence is still in the message box", async ({ page }) => {
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue("half a sen");
});

Then("the page says nothing of the connection", async ({ page }) => {
  await page.waitForTimeout(2000); // past the moment a notice would be shown after
  await expect(
    page.getByText(/Connecting again|The connection to this workspace ended/),
  ).toHaveCount(0);
});

Then(
  "the chat still has their message {string} once, after a wait",
  async ({ page }, message: string) => {
    await page.waitForTimeout(1500); // for a second one to show, if there is
    await expect(
      page
        .getByRole("log", { name: "Messages" })
        .getByRole("listitem", { name: "You", exact: true })
        .getByText(message, { exact: true }),
    ).toHaveCount(1);
  },
);

Then("the stream was cut while the answer was coming", async ({ page }) => {
  const made = streams(page);
  await expect.poll(() => made.cutMidAnswer).toBe(true);
});

Then("the answer {string} is there once, whole", async ({ page }, words: string) => {
  await expect(
    page.getByRole("log", { name: "Messages" }).getByText(words, { exact: true }),
  ).toHaveCount(1);
});

Then("the page is signed out", async ({ page }) => {
  await expect(page.getByLabel("Password")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Account: / })).toHaveCount(0);
});
