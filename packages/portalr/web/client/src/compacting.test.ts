import { expect, test } from "vitest";
import { addedTokens } from "./compacting";

test("lines are counted by their bytes, with what is sent around them, and rounded up once", () => {
  expect(addedTokens([])).toBe(0);
  expect(addedTokens(["Ask Dana."])).toBe(61); // 205 and 12 bytes, of 3.6
  expect(addedTokens(["Ask Dana.", "Ask Dana."])).toBe(64);
  // Two bytes each, as the server reads them.
  expect(addedTokens(["éééééé"])).toBe(62);
});
