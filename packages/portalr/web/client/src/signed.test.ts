import { GoTrueClient } from "@supabase/auth-js";
import { expect, test, vi } from "vitest";
import { authUrl, forgetDrafts, Signed } from "./signed";

test("Supabase Auth is the project's, or at a path on this origin", () => {
  const origin = "https://app.example";
  expect(authUrl("https://project.supabase.co", origin)).toBe(
    "https://project.supabase.co/auth/v1",
  );
  expect(authUrl("https://project.supabase.co/", origin)).toBe(
    "https://project.supabase.co/auth/v1",
  );
  expect(authUrl("/", origin)).toBe("https://app.example/auth/v1");
});

/** A tab's session storage, as the browser keeps it: its items are its own keys. */
function tabStorage(items: Record<string, string>) {
  const storage = { ...items };
  Object.defineProperty(storage, "removeItem", {
    value: (key: string) => delete storage[key],
    enumerable: false,
  });
  return storage;
}

test("signing out lets go of every draft this tab keeps, and nothing else", () => {
  const storage = tabStorage({
    "portalr:draft:tn_1/us_1/th_1": "Half a thought",
    "portalr:draft:tn_2/us_1/tn_2/ws_1": "Another",
    "portalr:not-now:/portalr/app/": "kept",
  });
  vi.stubGlobal("sessionStorage", storage);
  forgetDrafts();
  vi.unstubAllGlobals();
  expect(Object.keys(storage)).toEqual(["portalr:not-now:/portalr/app/"]);
});

test("storage refused, signing out still goes on", () => {
  vi.stubGlobal("sessionStorage", undefined);
  expect(() => forgetDrafts()).not.toThrow();
  vi.unstubAllGlobals();
});

const config = { supabase: { url: "https://project.supabase.co", key: "anon" } } as never;

function signedWith(refreshed: unknown) {
  vi.stubGlobal("location", { origin: "https://app.example" });
  const signed = new Signed(config, () => undefined);
  vi.spyOn(signed.auth, "refreshSession").mockResolvedValue(refreshed as never);
  const out = vi.spyOn(signed.auth, "signOut").mockResolvedValue({ error: null });
  return { signed, out };
}

test("a token renewed is renewed, and the person stays signed in", async () => {
  const { signed, out } = signedWith({ data: { session: { access_token: "t" } }, error: null });
  expect(await signed.renew()).toBe(true);
  expect(out).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

test.each([
  ["a session that is gone", { data: { session: null }, error: null }],
  ["a refresh token refused as bad (400)", { data: { session: null }, error: { status: 400 } }],
  ["a refresh token refused as unknown (401)", { data: { session: null }, error: { status: 401 } }],
  [
    "a refresh token refused as not allowed (403)",
    { data: { session: null }, error: { status: 403 } },
  ],
])("%s signs the person out", async (_name, answer) => {
  const { signed, out } = signedWith(answer);
  expect(await signed.renew()).toBe(false);
  expect(out).toHaveBeenCalledOnce();
  vi.unstubAllGlobals();
});

test.each([
  ["too many asks (429)", { name: "AuthApiError", status: 429 }],
  ["a server that had a problem (500)", { name: "AuthApiError", status: 500 }],
  ["a server that can't answer (503)", { name: "AuthApiError", status: 503 }],
  ["a network that couldn't be reached", { name: "AuthRetryableFetchError", status: 0 }],
  ["an error that names no status", { name: "AuthUnknownError" }],
])("%s is not signing out, and the person may connect again", async (_name, error) => {
  const { signed, out } = signedWith({ data: { session: null }, error });
  expect(await signed.renew()).toBe(false);
  expect(out).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

test("a session that ended by itself is said to have, and one the person left is not", async () => {
  vi.stubGlobal("location", { origin: "https://app.example" });
  vi.stubGlobal("sessionStorage", undefined);
  let heard: (event: string, session: null) => void = () => undefined;
  vi.spyOn(GoTrueClient.prototype, "onAuthStateChange").mockImplementation(((
    listener: typeof heard,
  ) => {
    heard = listener;
    return { data: { subscription: { unsubscribe: () => undefined } } };
  }) as never);
  const signed = new Signed(config, () => undefined);
  vi.spyOn(signed.auth, "signOut").mockResolvedValue({ error: null });
  heard("SIGNED_OUT", null);
  expect(signed.ended).toBe(true);
  await signed.signOut();
  heard("SIGNED_OUT", null);
  expect(signed.ended).toBe(false);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
