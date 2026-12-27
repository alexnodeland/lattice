import { pageTitle } from "@portalr/ui";
/**
 * The app as a route, over a stubbed server and a stubbed artifactr stream, for route-level tests:
 * alice is signed in, a member of acme who can open notes; a test's own `serve` answers the rest,
 * and its `answer` what the stream says of each command. reflexr's stream replays the log a test
 * gives it, and artifactr's an empty one. The query client is the app's own, with its retries.
 */

import {
  type Config,
  createApi,
  createCommands,
  createQueries,
  createQueryClient,
  type SessionChange,
  Signed,
} from "@portalr/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { vi } from "vitest";
import { render } from "vitest-browser-react";
import { routeTree } from "../routeTree.gen";

const CONFIG: Config = {
  supabase: { url: "http://127.0.0.1:9", key: "sb_publishable_x" },
  surfaces: { artifactr: "/artifactr/v1", reflexr: "/reflexr/v1", grantr: "", portalr: "" },
  readers: { tempo: false },
  people: false,
  editors: { "files:wordcraft": "https://wordcraft.example.test/" },
  apps: null,
  links: {},
  aliases: {},
  replay: false,
};

/** alice, signed in, as Supabase Auth would say, without asking it. */
class Alice extends Signed {
  readonly #heard = new Set<(change: SessionChange) => void>();
  override signedIn = async () => "alice";
  override watch(watcher: (change: SessionChange) => void) {
    this.#heard.add(watcher);
    return super.watch(watcher);
  }

  /** The session ends, as signing out does: the tab's drafts go first, then what watches hears. */
  end() {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith("portalr:draft:")) {
        sessionStorage.removeItem(key);
      }
    }
    for (const watcher of this.#heard) {
      watcher("ended");
    }
  }
}

/** Nobody signed in: the sign-in page's world. */
class Nobody extends Signed {
  override signedIn = async () => null;
}

/** A test's answers, past who alice is: undefined for none. */
export type Serve = (request: Request, path: string) => Promise<Response | undefined>;

/**
 * What the stream says of a command: its rejection's type, or its type, message and fields, or
 * null to carry it out (a message posted is then in the log, its event before its result; "result-first"
 * sends it after, and "error-carried" carries it out and then sends an error that names no command,
 * as one that comes after the work; "quiet" sends no event at all, and "slow-forbidden" refuses it late); "close" closes the connection for good instead of answering, and "wait"
 * leaves it without an answer, as a server that is still at it does.
 */
export type Answer = (
  command: { type: string },
  commandId?: string,
) =>
  | string
  | ({ readonly type: string; readonly message: string } & Readonly<Record<string, unknown>>)
  | null;

/** The artifactr streams open now, to which `deliver` sends what the log says next. */
const streams = new Set<{ emit(frame: unknown): void }>();

/** An event the workspace's log says after the replay, as if it had just happened. */
export function deliver(frame: unknown) {
  for (const stream of streams) {
    stream.emit(frame);
  }
}

/** A WebSocket that replays its library's log, or none, then answers each command as `answer` says. */
function socketAnswering(
  answer: Answer,
  logs: { readonly artifactr: readonly unknown[]; readonly reflexr: readonly unknown[] },
  /** A stream whose replay never completes, as one still catching up on its history. */
  replaying?: "artifactr" | "reflexr",
) {
  /** What the server has answered, by command id, across the connections the page makes. */
  const results = new Map<string, unknown>();
  /** The messages it has posted, by id, which it takes once whatever command posts them. */
  const posted = new Set<string>();
  let seq = 1000;
  return class {
    onopen: (() => void) | null = null;
    onmessage: ((message: { data: string }) => void) | null = null;
    onclose: ((closed: { code: number }) => void) | null = null;
    readonly #log: readonly unknown[];
    readonly #replaying: boolean;

    constructor(url: string) {
      const library = url.includes("/reflexr/") ? "reflexr" : "artifactr";
      this.#log = logs[library];
      this.#replaying = replaying === library;
      if (library === "artifactr") {
        streams.add({ emit: (frame) => this.#emit(frame) });
      }
      queueMicrotask(() => this.onopen?.());
    }

    #emit(frame: unknown) {
      queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(frame) }));
    }

    send(data: string) {
      const frame = JSON.parse(data) as { type: string; command_id?: string; command?: never };
      if (frame.type === "hello") {
        this.#emit({ type: "welcome", head_seq: this.#log.length });
        for (const event of this.#log) {
          this.#emit(event);
        }
        if (!this.#replaying) {
          this.#emit({ type: "replay_complete" });
        }
        return;
      }
      const refused = answer(frame.command ?? { type: "" }, frame.command_id);
      // As the server does, every result is remembered by its command's id: the same id sent
      // again gets the same answer, a refusal or not, whatever `answer` would say now.
      const remembered = frame.command_id === undefined ? undefined : results.get(frame.command_id);
      if (remembered !== undefined) {
        this.#emit(remembered);
        return;
      }
      if (refused === "close") {
        // The connection ends for good, as the server refusing what it was sent would end it.
        this.onclose?.({ code: 4400 });
        return;
      }
      if (refused === "wait") {
        return;
      }
      if (refused === "slow-forbidden") {
        // A refusal that comes late, as one does where the person has gone to another page.
        const rejection = { type: "forbidden", message: "forbidden" };
        const result = {
          type: "command_result",
          command_id: frame.command_id,
          ok: false,
          rejection,
        };
        if (frame.command_id !== undefined) {
          results.set(frame.command_id, result);
        }
        setTimeout(() => this.#emit(result), 400);
        return;
      }
      if (refused === "error") {
        // An error that names no command, as a server sends for a failure it can't attribute.
        this.#emit({ type: "error", message: "command failed on the server" });
        return;
      }
      const post = frame.command as
        | { type: string; thread_id?: string; message_id?: string; content?: string }
        | undefined;
      const message = post?.type === "post_message" ? post.message_id : undefined;
      const again = message !== undefined && posted.has(message);
      const carried =
        refused === null ||
        refused === "quiet" ||
        refused === "result-first" ||
        refused === "error-carried";
      if (message !== undefined && carried && !again) {
        posted.add(message);
      }
      const event = () =>
        this.#emit({
          type: "event",
          seq: ++seq,
          id: `evt_${seq}`,
          ts: "2026-10-20T00:00:00Z",
          workspace_id: "notes",
          actor: { kind: "user", id: "alice" },
          event: {
            type: "message_posted",
            thread_id: post?.thread_id,
            message_id: message,
            content: post?.content,
          },
        });
      const stand = (reason: unknown) =>
        reason === "result-first" || reason === "error-carried" || reason === "quiet"
          ? null
          : reason;
      const rejection = again
        ? {
            type: "invalid_state",
            message: "already exists",
            reason: "already_exists",
            entity: "message",
            id: message,
          }
        : (() => {
            const left = stand(refused);
            return typeof left === "string" ? { type: left, message: left } : left;
          })();
      const result = {
        type: "command_result",
        command_id: frame.command_id,
        ok: rejection === null,
        ...(rejection !== null && { rejection }),
      };
      if (frame.command_id !== undefined) {
        results.set(frame.command_id, result); // as the server does, every result
      }
      if (rejection === null && message !== undefined && refused === null) {
        event();
      }
      if (refused === "error-carried") {
        event();
        this.#emit({ type: "error", message: "command failed on the server" });
        return;
      }
      this.#emit(result);
      if (rejection === null && message !== undefined && refused === "result-first") {
        event();
      }
    }

    close() {}
  };
}

/** The server: who alice is, in every tenant and in acme, then `serve`'s answers, then a refusal. */
function server(serve: Serve) {
  return async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = new Request(input, init);
    const path = new URL(request.url).pathname;
    if (path === "/grantr/v1/me") {
      const tenant = request.headers.get("X-Tenant");
      if (tenant !== null && tenant !== "acme") {
        // Alice is a member of acme alone.
        return Response.json({ detail: "the caller isn't a member" }, { status: 403 });
      }
      return tenant !== null
        ? Response.json({ tenant: "acme", user: "alice", roles: [], workspaces: ["notes"] })
        : Response.json({ memberships: [{ tenant: "acme", user: "alice", roles: ["member"] }] });
    }
    return (await serve(request, path)) ?? Response.json({ detail: "not here" }, { status: 403 });
  };
}

/**
 * What a test changes of the app's world: artifactr's and reflexr's logs, the config's surfaces,
 * the editors the deployment hosts, WordCraft's unless told, and the origin its mini apps run on,
 * none unless told.
 */
export interface World {
  readonly artifactrLog?: readonly unknown[];
  readonly reflexrLog?: readonly unknown[];
  /** A stream that is still catching up on its history: its replay never completes. */
  readonly replaying?: "artifactr" | "reflexr";
  readonly surfaces?: Partial<Config["surfaces"]>;
  readonly editors?: Config["editors"];
  readonly apps?: Config["apps"];
  /** The portal's own origin, and its other origins' places, which it doesn't name unless told. */
  readonly origin?: Config["origin"];
  readonly aliases?: Config["aliases"];
  /** Each connected app's address, by its integration. */
  readonly links?: Config["links"];
  /** The tools the deployment reads, past the defaults. */
  readonly readers?: Config["readers"];
  /** Whether the deployment records session replays, which it doesn't unless told. */
  readonly replay?: boolean;
  /** Whether nobody is signed in, which alice is unless told. */
  readonly signedOut?: boolean;
}

/** The app, opened at `path`, over `serve` and streams that answer as `answer` does. */
export async function open(
  path: string,
  serve: Serve,
  answer: Answer = () => null,
  world: World = {},
) {
  streams.clear();
  const fetched = vi.fn(server(serve));
  vi.stubGlobal("fetch", fetched);
  vi.stubGlobal(
    "WebSocket",
    socketAnswering(
      answer,
      { artifactr: world.artifactrLog ?? [], reflexr: world.reflexrLog ?? [] },
      world.replaying,
    ),
  );
  const queryClient = createQueryClient(() => undefined);
  const config = {
    ...CONFIG,
    surfaces: { ...CONFIG.surfaces, ...world.surfaces },
    editors: world.editors ?? CONFIG.editors,
    apps: world.apps ?? CONFIG.apps,
    ...(world.origin !== undefined && { origin: world.origin }),
    aliases: world.aliases ?? CONFIG.aliases,
    links: world.links ?? CONFIG.links,
    readers: { ...CONFIG.readers, ...world.readers },
    replay: world.replay ?? CONFIG.replay,
  };
  const api = createApi(config.surfaces, () => ({ token: "t0k3n" }));
  const alice = new Alice(config, () => undefined);
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
    context: {
      config,
      signed: world.signedOut ? new Nobody(config, () => undefined) : alice,
      api,
      queries: createQueries(api),
      commands: createCommands(api, () => undefined),
      queryClient,
      title: (...parts: string[]) => pageTitle(config.brand, "app", ...parts),
    },
  });
  const screen = await render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { screen, router, fetched, queryClient, signOut: () => alice.end() };
}
