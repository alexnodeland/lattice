import { afterEach, expect, test, vi } from "vitest";
import { draftKey, moveDraft, store, stored } from "./drafts";

const at = (place: string) => stored(draftKey(place));

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

test("a draft moved is at its new place, and no longer at its old one", () => {
  store(draftKey("acme/alice/thr_1"), "Plan the launch");
  moveDraft("acme/alice/thr_1", "acme/alice/notes", "as it was sent");
  expect(at("acme/alice/notes")).toBe("Plan the launch");
  expect(at("acme/alice/thr_1")).toBeNull();
});

test("words already there stay, before those moved", () => {
  store(draftKey("acme/alice/notes"), "An older thought");
  store(draftKey("acme/alice/thr_1"), "Plan the launch");
  moveDraft("acme/alice/thr_1", "acme/alice/notes", "");
  expect(at("acme/alice/notes")).toBe("An older thought\n\nPlan the launch");
});

test("with nothing written, what was sent goes instead", () => {
  moveDraft("acme/alice/thr_1", "acme/alice/notes", "as it was sent");
  expect(at("acme/alice/notes")).toBe("as it was sent");
});

test("storage refused, moving a draft does nothing, and doesn't fail", () => {
  const refuse = () => {
    throw new DOMException("refused", "SecurityError");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(refuse);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(refuse);
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(refuse);
  expect(() => moveDraft("acme/alice/thr_1", "acme/alice/notes", "words")).not.toThrow();
});
