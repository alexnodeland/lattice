/**
 * The ids of words sent and not known to be done, kept so that sending them again is the same
 * command, which the server does once (portalr ADR-0080). They are kept only while the outcome is
 * unknown: any answer lets them go, as the server remembers a refusal by its command's id. They
 * are one chat's, and go as the message is seen in the chat.
 */

import { afterEach, expect, test, vi } from "vitest";
import { type Answer, deliver, open, type Serve } from "./test/app";
import { at, chat } from "./test/log";

const serve: Serve = async (request, path) => {
  if (path === "/grantr/v1/checks") {
    const asked: unknown[] = await request.json();
    return Response.json(asked.map(() => true));
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};

const LOG = [chat(1, "thr_1", "One"), chat(2, "thr_2", "Two")];
const ONE = "/t/acme/w/notes/threads/thr_1";

type Posted = { id: string | undefined; thread: unknown; message: unknown };

/** The messages the page posts, as the server is asked, and what it answers to each, in turn. */
function posting(...answers: (string | null)[]) {
  const posts: Posted[] = [];
  const answer = (command: { type: string }, id?: string) => {
    if (command.type !== "post_message") {
      return null;
    }
    const { thread_id, message_id } = command as { thread_id?: unknown; message_id?: unknown };
    posts.push({ id, thread: thread_id, message: message_id });
    return answers[posts.length - 1] ?? null;
  };
  return { posts, answer };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

test("a refusal gets a new command when the same words are sent again, as the server remembers a refusal by its id", async () => {
  const { posts, answer } = posting("forbidden");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const box = screen.getByRole("textbox", { name: "Message" });
  await box.fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText("That wasn't done: the server refused it.")).toBeVisible();
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
  expect(posts[1]?.message).not.toBe(posts[0]?.message);
  await expect.element(box).toHaveValue("");
});

test("ids kept for an unknown outcome are one chat's: the same words in another chat are a message of its own", async () => {
  const { posts, answer } = posting("error");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("Hello?");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(/don't know whether that was sent/)).toBeVisible();
  await router.navigate({
    to: "/t/$tenant/w/$workspace/threads/$thread",
    params: { tenant: "acme", workspace: "notes", thread: "thr_2" },
  });
  await expect.poll(() => router.state.location.pathname).toBe("/t/acme/w/notes/threads/thr_2");
  // What failed in the first chat is not shown in this one, or sent to it by its button.
  expect(screen.getByRole("log", { name: "Messages" }).getByText("Hello?").elements()).toHaveLength(
    0,
  );
  await screen.getByRole("textbox", { name: "Message" }).fill("Hello?");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.thread).toBe("thr_2");
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
  expect(posts[1]?.message).not.toBe(posts[0]?.message);
});

test("once the message is seen in the chat, its ids go with what said we didn't know, and the same words are a new message", async () => {
  const { posts, answer } = posting("error");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(/don't know whether that was sent/)).toBeVisible();
  // It was posted after all, and the chat says so.
  deliver(
    at(3, {
      type: "message_posted",
      thread_id: "thr_1",
      message_id: posts[0]?.message,
      content: "yes",
    }),
  );
  await expect
    .poll(() => screen.getByText(/don't know whether that was sent/).elements().length)
    .toBe(0);
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
  expect(posts[1]?.message).not.toBe(posts[0]?.message);
});

test("while the outcome is unknown, the same words sent again are the same message and command", async () => {
  const { posts, answer } = posting("error");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(/don't know whether that was sent/)).toBeVisible();
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]).toEqual(posts[0]);
});

test("the start of a chat, refused after it was made, is asked again under a command of its own, and goes to that chat", async () => {
  const sent: { type: string; id: string | undefined; thread: unknown }[] = [];
  const { screen, router } = await open("/t/acme/w/notes", serve, (command, id) => {
    const { thread_id } = command as { thread_id?: unknown };
    sent.push({ type: command.type, id, thread: thread_id });
    return command.type === "post_message" &&
      sent.filter((s) => s.type === "post_message").length === 1
      ? "forbidden"
      : null;
  });
  const box = screen.getByRole("textbox", { name: "Message" });
  await expect.element(box).toBeEnabled();
  await box.fill("Plan the launch");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByRole("alert")).toBeVisible();
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => router.state.location.pathname).toMatch(/\/threads\/thr_/);
  const posts = sent.filter((s) => s.type === "post_message");
  expect(posts).toHaveLength(2);
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
  expect(posts[1]?.thread).toBe(posts[0]?.thread);
});

test("words sent and done are done: the same words sent after are a new message", async () => {
  const { posts, answer } = posting(null, null);
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  for (const _ of [1, 2]) {
    await screen.getByRole("textbox", { name: "Message" }).fill("yes");
    await screen.getByRole("button", { name: "Send" }).click();
  }
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
  expect(posts[1]?.message).not.toBe(posts[0]?.message);
});

test("other words after an unknown outcome are another message, under ids of their own", async () => {
  const { posts, answer } = posting("error");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(/don't know whether that was sent/)).toBeVisible();
  await screen.getByRole("textbox", { name: "Message" }).fill("no");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
  expect(posts[1]?.message).not.toBe(posts[0]?.message);
});

test("the start of a chat whose message's outcome is unknown sends it again under the same commands", async () => {
  const sent: { type: string; id: string | undefined }[] = [];
  const { screen } = await open("/t/acme/w/notes", serve, (command, id) => {
    sent.push({ type: command.type, id });
    return command.type === "post_message" &&
      sent.filter((s) => s.type === "post_message").length === 1
      ? "error"
      : null;
  });
  const box = screen.getByRole("textbox", { name: "Message" });
  await expect.element(box).toBeEnabled();
  await box.fill("Plan the launch");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.filter((s) => s.type === "post_message").length).toBe(1);
  await expect.element(screen.getByRole("alert")).toBeVisible();
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.filter((s) => s.type === "post_message").length).toBe(2);
  const posts = sent.filter((s) => s.type === "post_message");
  expect(posts[1]?.id).toBeDefined();
  expect(posts[1]?.id).toBe(posts[0]?.id);
});

test("a command refused as too large is an answer: shortened, or the same words again, each goes under ids of its own", async () => {
  const { posts, answer } = posting("too_large", null, null);
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const box = screen.getByRole("textbox", { name: "Message" });
  await box.fill("a very long message");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(/it's too long/)).toBeVisible();
  await box.fill("a short one");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  await box.fill("a very long message");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(3);
  expect(new Set(posts.map((each) => each.id)).size).toBe(3);
  expect(new Set(posts.map((each) => each.message)).size).toBe(3);
  await expect.element(box).toHaveValue("");
});

test("the same words after a too large refusal are sent under a new command", async () => {
  const { posts, answer } = posting("too_large", null);
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("a very long message");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(/it's too long/)).toBeVisible();
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
});

const DOUBT = /don't know whether that was sent/;

test("an error after the message's event was seen: no alert is left, and the same words are a new message", async () => {
  const { posts, answer } = posting("error-carried", null);
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const log = screen.getByRole("log", { name: "Messages" });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(log.getByText("yes")).toBeVisible();
  // Whichever came first, the event or the error, the chat has the message, and says nothing of doubt.
  await expect.poll(() => screen.getByText(DOUBT).elements().length).toBe(0);
  expect(log.getByText("yes").elements()).toHaveLength(1);
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.id).not.toBe(posts[0]?.id);
  expect(posts[1]?.message).not.toBe(posts[0]?.message);
});

test("Send again whose result comes before its event: the alert goes, whichever way it is learned", async () => {
  const { posts, answer } = posting("error", "result-first");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const log = screen.getByRole("log", { name: "Messages" });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await log.getByRole("button", { name: "Send again" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]).toEqual(posts[0]);
  await expect.poll(() => screen.getByText(DOUBT).elements().length).toBe(0);
  await expect.element(log.getByText("yes")).toBeVisible();
});

test("Send again whose command the server refuses as made already is done, and the alert goes", async () => {
  const { posts, answer: first } = posting("error");
  // The server has it: an earlier try, from here or another tab, posted it.
  const answer: Answer = (command, id) =>
    posts.length === 0
      ? first(command, id)
      : first(command, id) === null && command.type === "post_message"
        ? {
            type: "invalid_state",
            message: "already exists",
            reason: "already_exists",
            entity: "message",
            id: posts[0]?.message,
          }
        : null;
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const log = screen.getByRole("log", { name: "Messages" });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await log.getByRole("button", { name: "Send again" }).click();
  await expect.poll(() => posts.length).toBe(2);
  await expect.poll(() => screen.getByText(DOUBT).elements().length).toBe(0);
});

test("a late answer in one chat does not clear the ids of another's, and a send in one does not replace another's", async () => {
  const { posts, answer } = posting("error", "error");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("Hello?");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await router.navigate({
    to: "/t/$tenant/w/$workspace/threads/$thread",
    params: { tenant: "acme", workspace: "notes", thread: "thr_2" },
  });
  await screen.getByRole("textbox", { name: "Message" }).fill("Hello?");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  // Back in the first, the same words are still the message whose outcome was unknown.
  await router.navigate({
    to: "/t/$tenant/w/$workspace/threads/$thread",
    params: { tenant: "acme", workspace: "notes", thread: "thr_1" },
  });
  await screen.getByRole("textbox", { name: "Message" }).fill("Hello?");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(3);
  expect(posts[2]?.id).toBe(posts[0]?.id);
  expect(posts[2]?.message).toBe(posts[0]?.message);
  expect(posts[1]?.thread).toBe("thr_2");
});

test("the start of a chat whose create was refused is asked again under a command of its own", async () => {
  const sent: { type: string; id: string | undefined }[] = [];
  const { screen, router } = await open("/t/acme/w/notes", serve, (command, id) => {
    sent.push({ type: command.type, id });
    return command.type === "create_thread" &&
      sent.filter((s) => s.type === "create_thread").length === 1
      ? "forbidden"
      : null;
  });
  const box = screen.getByRole("textbox", { name: "Message" });
  await expect.element(box).toBeEnabled();
  await box.fill("Plan the launch");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByRole("alert")).toBeVisible();
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => router.state.location.pathname).toMatch(/\/threads\/thr_/);
  const creates = sent.filter((s) => s.type === "create_thread");
  expect(creates).toHaveLength(2);
  expect(creates[1]?.id).toBeDefined();
  expect(creates[1]?.id).not.toBe(creates[0]?.id);
});

test("Send again refused is an answer: sent again after that, it is the same message under a new command", async () => {
  const { posts, answer } = posting("error", "forbidden", null);
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const log = screen.getByRole("log", { name: "Messages" });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await log.getByRole("button", { name: "Send again" }).click();
  await expect.poll(() => posts.length).toBe(2);
  await expect.element(log.getByRole("button", { name: "Send again" })).toBeVisible();
  await log.getByRole("button", { name: "Send again" }).click();
  await expect.poll(() => posts.length).toBe(3);
  expect(posts[2]?.message).toBe(posts[0]?.message);
  expect(posts[2]?.id).not.toBe(posts[1]?.id);
});

const GO = (thread: string) =>
  ({
    to: "/t/$tenant/w/$workspace/threads/$thread",
    params: { tenant: "acme", workspace: "notes", thread },
  }) as const;

test("a message whose outcome is unknown is drawn, with its way to send it again, when the person comes back from the list of chats", async () => {
  const { posts, answer } = posting("error", null);
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await router.navigate({
    to: "/t/$tenant/w/$workspace/chats",
    params: { tenant: "acme", workspace: "notes" },
  });
  await router.navigate(GO("thr_1"));
  const log = screen.getByRole("log", { name: "Messages" });
  await expect.element(log.getByText("yes")).toBeVisible();
  await log.getByRole("button", { name: "Send again" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]).toEqual(posts[0]);
});

test("words typed while Send again is on its way are the same message, not a second one", async () => {
  const { posts, answer } = posting("error", "wait");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const log = screen.getByRole("log", { name: "Messages" });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await log.getByRole("button", { name: "Send again" }).click();
  await expect.poll(() => posts.length).toBe(2);
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(3);
  expect(posts[2]).toEqual(posts[0]);
});

test("a message on its way when the person leaves the chat is drawn on their return, and its words sent again are the same message", async () => {
  const { posts, answer } = posting("wait");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("slow");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate(GO("thr_2"));
  await router.navigate(GO("thr_1"));
  await expect
    .element(screen.getByRole("log", { name: "Messages" }).getByText("slow"))
    .toBeVisible();
  await screen.getByRole("textbox", { name: "Message" }).fill("slow");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]).toEqual(posts[0]);
});

test("a refusal's alert is not cleared as another message is learned to be posted", async () => {
  const { posts, answer } = posting("error", "forbidden", null);
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  const log = screen.getByRole("log", { name: "Messages" });
  await screen.getByRole("textbox", { name: "Message" }).fill("first");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await screen.getByRole("textbox", { name: "Message" }).fill("second");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText("That wasn't done: the server refused it.")).toBeVisible();
  await log.getByRole("button", { name: "Send again" }).click();
  await expect.poll(() => posts.length).toBe(3);
  await expect.element(screen.getByText("That wasn't done: the server refused it.")).toBeVisible();
});

test("another chat's message learned to be posted does not clear this chat's alert", async () => {
  const { posts, answer } = posting("error", "forbidden");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("in one");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await router.navigate(GO("thr_2"));
  await screen.getByRole("textbox", { name: "Message" }).fill("in two");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText("That wasn't done: the server refused it.")).toBeVisible();
  // The first chat's message was posted after all, as this one is open.
  deliver(
    at(5, {
      type: "message_posted",
      thread_id: "thr_1",
      message_id: posts[0]?.message,
      content: "in one",
    }),
  );
  await new Promise((done) => setTimeout(done, 300));
  await expect.element(screen.getByText("That wasn't done: the server refused it.")).toBeVisible();
});

test("a message learned to be posted while its chat is not open clears the doubt when the chat is", async () => {
  const { posts, answer } = posting("error");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await screen.getByRole("textbox", { name: "Message" }).fill("yes");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.element(screen.getByText(DOUBT)).toBeVisible();
  await router.navigate(GO("thr_2"));
  deliver(
    at(5, {
      type: "message_posted",
      thread_id: "thr_1",
      message_id: posts[0]?.message,
      content: "yes",
    }),
  );
  await router.navigate(GO("thr_1"));
  const log = screen.getByRole("log", { name: "Messages" });
  await expect.element(log.getByText("yes")).toBeVisible();
  expect(log.getByRole("button", { name: "Send again" }).elements()).toHaveLength(0);
  expect(screen.getByText(DOUBT).elements()).toHaveLength(0);
});

const BOX = (screen: Awaited<ReturnType<typeof open>>["screen"]) =>
  screen.getByRole("textbox", { name: "Message" });
const draftKeys = () =>
  Object.keys(sessionStorage).filter((key) => key.startsWith("portalr:draft:"));

test("the session ending with a message on its way leaves nothing of it, to the next person", async () => {
  const { posts, answer } = posting("wait");
  const { screen, signOut } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("alice's words");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await expect
    .element(screen.getByRole("log", { name: "Messages" }).getByText("alice's words"))
    .toBeVisible();
  signOut();
  await expect.poll(() => screen.getByText("alice's words").elements().length).toBe(0);
  expect(draftKeys()).toEqual([]);
  expect(JSON.stringify({ ...sessionStorage })).not.toContain("alice's words");
});

test("the session ending with the connection down leaves nothing of the unsent message", async () => {
  const { posts, answer } = posting("close");
  const { screen, signOut } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("lost words");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await expect
    .element(
      screen.getByRole("log", { name: "Messages" }).getByRole("button", { name: "Send again" }),
    )
    .toBeVisible();
  signOut();
  await expect.poll(() => screen.getByText("lost words").elements().length).toBe(0);
  expect(draftKeys()).toEqual([]);
});

test("a late answer after the session has ended puts nothing back", async () => {
  const { posts, answer } = posting("slow-forbidden");
  const { screen, signOut } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("late words");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  signOut();
  await new Promise((done) => setTimeout(done, 700));
  expect(screen.getByText("late words").elements()).toHaveLength(0);
  expect(JSON.stringify({ ...sessionStorage })).not.toContain("late words");
});

test("words kept in the box that are the message on its way are in one place: the chat, with the box empty", async () => {
  const { posts, answer } = posting("wait");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("slow");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate(GO("thr_2"));
  // As a phone's keyboard leaves it, with a space after.
  sessionStorage.setItem("portalr:draft:acme/alice/thr_1", "slow ");
  await router.navigate(GO("thr_1"));
  await expect
    .element(screen.getByRole("log", { name: "Messages" }).getByText("slow"))
    .toBeVisible();
  await expect.element(BOX(screen)).toHaveValue("");
});

test("other words kept in the box stay there, beside a message on its way", async () => {
  const { posts, answer } = posting("wait");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("slow");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate(GO("thr_2"));
  sessionStorage.setItem("portalr:draft:acme/alice/thr_1", "something else");
  await router.navigate(GO("thr_1"));
  await expect.element(BOX(screen)).toHaveValue("something else");
});

test("a message refused after its page is gone is kept, drawn as not sent, to send again", async () => {
  const { posts, answer } = posting("slow-forbidden");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("kept words");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate(GO("thr_2"));
  await new Promise((done) => setTimeout(done, 700));
  await router.navigate(GO("thr_1"));
  const log = screen.getByRole("log", { name: "Messages" });
  await expect.element(log.getByText("kept words")).toBeVisible();
  await expect.element(log.getByRole("button", { name: "Send again" })).toBeVisible();
});

test("a message refused while its page is there keeps its words in the box, and nothing in the chat", async () => {
  const { posts, answer } = posting("slow-forbidden");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("boxed words");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await expect.element(BOX(screen)).toHaveValue("boxed words");
  expect(
    screen
      .getByRole("log", { name: "Messages" })
      .getByRole("button", { name: "Send again" })
      .elements(),
  ).toHaveLength(0);
});

test("words the server did, whose message the chat doesn't show yet, are done: the same words after are a message of their own", async () => {
  const { posts, answer } = posting("quiet", "quiet");
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("again");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await BOX(screen).fill("again");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]?.message).not.toEqual(posts[0]?.message);
  expect(posts[1]?.id).not.toEqual(posts[0]?.id);
});

/** Open the chat again as a reload does: the page's memory gone, the tab's storage as it was. */
async function reloaded(screen: { unmount: () => unknown }) {
  await screen.unmount();
  return open(ONE, serve, () => null, { artifactrLog: LOG });
}

const MINE = "portalr:draft:acme/alice/thr_1";

test.each([
  ["an unknown outcome", "error"],
  ["a message on its way", "wait"],
] as const)("words of %s come back to the box after a reload", async (_, how) => {
  const { posts, answer } = posting(how);
  const { screen } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("keep me");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await expect.poll(() => sessionStorage.getItem(MINE)).toBe("keep me");
  const again = await reloaded(screen);
  await expect.element(BOX(again.screen)).toHaveValue("keep me");
});

test("the words of a message refused while its page was away come back after a reload", async () => {
  const { posts, answer } = posting("slow-forbidden");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("away words");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate(GO("thr_2"));
  await new Promise((done) => setTimeout(done, 700));
  expect(sessionStorage.getItem(MINE)).toBe("away words");
  const again = await reloaded(screen);
  await expect.element(BOX(again.screen)).toHaveValue("away words");
});

test.each([
  ["an unknown outcome", "error"],
  ["a message on its way", "wait"],
] as const)("words of %s come back after the workspace is left and returned to", async (_, how) => {
  const { posts, answer } = posting(how);
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("round trip");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate({ to: "/t/$tenant", params: { tenant: "acme" } });
  await router.navigate(GO("thr_1"));
  // The workspace's memory went with it: the words are in the box again, from the draft.
  await expect.element(BOX(screen)).toHaveValue("round trip");
});

test("the words of a message the server did are not kept: the box comes back empty", async () => {
  const { posts, answer } = posting("quiet");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("done words");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate(GO("thr_2"));
  await router.navigate(GO("thr_1"));
  await expect.element(BOX(screen)).toHaveValue("");
  expect(sessionStorage.getItem(MINE)).toBeNull();
});

test("newer words in the box as the session ends are not written back to storage", async () => {
  const { posts, answer } = posting("wait");
  const { screen, signOut } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("on its way");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await BOX(screen).fill("newer words");
  await expect.poll(() => sessionStorage.getItem(MINE)).toBe("newer words");
  signOut();
  await expect.poll(() => screen.getByText("on its way").elements().length).toBe(0);
  await new Promise((done) => setTimeout(done, 200));
  expect(draftKeys()).toEqual([]);
});

test("a message that arrives while the person is on another page forgets its words, and the box is empty on return", async () => {
  const { posts, answer } = posting("error");
  const { screen, router } = await open(ONE, serve, answer, { artifactrLog: LOG });
  await BOX(screen).fill("arrives");
  await screen.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => posts.length).toBe(1);
  await router.navigate(GO("thr_2"));
  expect(sessionStorage.getItem(MINE)).toBe("arrives");
  deliver(
    at(5, {
      type: "message_posted",
      thread_id: "thr_1",
      message_id: posts[0]?.message,
      content: "arrives",
    }),
  );
  await expect.poll(() => sessionStorage.getItem(MINE)).toBeNull();
  await router.navigate(GO("thr_1"));
  await expect.element(BOX(screen)).toHaveValue("");
});
