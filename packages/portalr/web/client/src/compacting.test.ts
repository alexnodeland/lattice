import { expect, test } from "vitest";
import { addedTokens } from "./compacting";

test("lines are counted by their bytes, each after its dash, and rounded up once", () => {
  expect(addedTokens([])).toBe(0);
  expect(addedTokens(["Ask Dana."])).toBe(4); // 12 bytes of 3.6
  expect(addedTokens(["Ask Dana.", "Ask Dana."])).toBe(7);
  // Two bytes each, as the server reads them.
  expect(addedTokens(["éééééé"])).toBe(5);
});
