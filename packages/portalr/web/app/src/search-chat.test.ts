import { expect, test } from "vitest";
import { LONGEST, PAUSE, piecesOf } from "./on-demand/search-chat";

const found = (extract: string, matches: readonly (readonly number[])[]) =>
  piecesOf(extract, matches)
    .filter((piece) => piece.found)
    .map((piece) => piece.text);

test("the server counts code points, so an emoji before a match is one place and not two", () => {
  // Python's offsets: the emoji is 0, a space 1, "moved" 2 to 6, and "invoices" 12 to 20.
  const text = "😀 moved the invoices.";
  expect(text.indexOf("invoices")).toBe(13);
  expect(found(text, [[12, 20]])).toEqual(["invoices"]);
  // Read as UTF-16 units, as a string's indexes are, it would be the wrong word.
  expect(text.slice(12, 20)).toBe(" invoice");
  // Two emoji, one of them in the match, and one that is a pair of code points, a flag.
  expect(found("😀😀 a 😀 b", [[5, 8]])).toEqual(["😀 b"]);
  expect(found("🇳🇴 norsk", [[3, 8]])).toEqual(["norsk"]);
});

test("the pieces, in order, are all of the extract", () => {
  const pieces = piecesOf("the rate is 4.5% and the rate fell", [
    [4, 8],
    [25, 29],
  ]);
  expect(pieces.map((piece) => piece.text).join("")).toBe("the rate is 4.5% and the rate fell");
  expect(pieces.filter((piece) => piece.found).map((piece) => piece.text)).toEqual([
    "rate",
    "rate",
  ]);
  // None found, or an extract with nothing in it.
  expect(piecesOf("plain", [])).toEqual([{ text: "plain", found: false }]);
  expect(piecesOf("", [])).toEqual([]);
});

test("spans that overlap are joined, out of order are sorted, and ones that can't be are left out", () => {
  expect(
    found("abcdefgh", [
      [4, 7],
      [2, 5],
    ]),
  ).toEqual(["cdefg"]);
  expect(
    found("abcdefgh", [
      [2, 4],
      [3, 3],
      [5, 2],
      [-1, 3],
      [1.5, 3],
    ]),
  ).toEqual(["cd"]);
  // One that runs past the end stops there; a span with a missing end is no span.
  expect(found("abc", [[1, 99]])).toEqual(["bc"]);
  expect(found("abc", [[1]])).toEqual([]);
  expect(found("abc", [[7, 9]])).toEqual([]);
});

test("a search waits for a pause in the typing and takes at most what the server takes", () => {
  expect(PAUSE).toBeGreaterThanOrEqual(150);
  expect(LONGEST).toBe(500);
});
