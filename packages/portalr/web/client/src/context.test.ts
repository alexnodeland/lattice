import { QueryClient } from "@tanstack/react-query";
import type { Server } from "bun";
import { afterAll, beforeAll, expect, test } from "vitest";
import { threadContext } from "./context";
import { type Api, createApi } from "./rest";

const FILL = {
  fill: {
    basis: "measured",
    estimated_tokens: 0,
    fraction: 0.4,
    used_tokens: 4000,
    window: { tokens: 10_000, source: "operator" },
  },
};

const asked: { readonly url: URL; readonly headers: Headers }[] = [];
let server: Server<unknown>;
let api: Api;

beforeAll(() => {
  server = Bun.serve({
    port: 0,
    fetch(request) {
      const url = new URL(request.url);
      asked.push({ url, headers: request.headers });
      if (request.headers.get("x-tenant") === "refused") {
        return Response.json({ detail: { type: "forbidden", message: "no" } }, { status: 403 });
      }
      return Response.json(FILL);
    },
  });
  const origin = `http://127.0.0.1:${server.port}`;
  api = createApi(
    { artifactr: `${origin}/artifactr/v1`, reflexr: `${origin}/reflexr/v1`, grantr: origin },
    () => ({ token: "t0k3n" }),
  );
});

afterAll(() => {
  server.stop(true);
});

test("a thread's context is read in its workspace, for the model named, with the session", async () => {
  const read = await new QueryClient().fetchQuery(
    threadContext(api, "acme", "main", "thr_1", "deep"),
  );
  expect(read).toEqual(FILL);
  const request = asked.at(-1);
  expect(request?.url.pathname).toBe("/artifactr/v1/workspaces/main/threads/thr_1/context");
  expect(request?.url.searchParams.get("model")).toBe("deep");
  expect(request?.headers.get("x-tenant")).toBe("acme");
  expect(request?.headers.get("authorization")).toBe("Bearer t0k3n");
});

test("the agent's own model is no model asked for", async () => {
  await new QueryClient().fetchQuery(threadContext(api, "acme", "main", "thr_1", null));
  expect(asked.at(-1)?.url.searchParams.has("model")).toBe(false);
});

test("a refusal is an error, and the read is kept for no longer than it is shown", async () => {
  const options = threadContext(api, "refused", "main", "thr_1", null);
  await expect(new QueryClient().fetchQuery(options)).rejects.toThrow("couldn't be read");
  expect(options.gcTime).toBe(0);
  expect(options.staleTime).toBe(0);
  expect(options.queryKey).toEqual(["portalr", "refused", "thread-context", "main", "thr_1", null]);
});
