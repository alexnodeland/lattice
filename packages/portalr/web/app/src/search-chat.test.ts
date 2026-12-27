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

const drawn = (extract: string, matches: readonly (readonly number[])[] = []) =>
  piecesOf(extract, matches)
    .map((piece) => piece.text)
    .join("");

test("strong emphasis where it is plain, code ticks and a heading's marks are left out, and the match stays on its words", () => {
  const text = "**Ask the bank about the version of the transfer rules**";
  // The server's offsets are into the text as it is, marks and all.
  const at = text.indexOf("version");
  expect(drawn(text)).toBe("Ask the bank about the version of the transfer rules");
  expect(found(text, [[at, at + 7]])).toEqual(["version"]);
  // A match that takes the marks with it takes only the words.
  expect(found("a **bold** b", [[2, 10]])).toEqual(["bold"]);
  expect(drawn("(**bold**), **it**. and **end**")).toBe("(bold), it. and end");
  expect(drawn("run `rm -rf x` now")).toBe("run rm -rf x now");
  expect(drawn("**`x`** and ``a ` b``")).toBe("x and a ` b");
  expect(drawn("# One\ntext\n### Two\nmore")).toBe("One\ntext\nTwo\nmore");
  // Marks before an emoji don't shift it: offsets count code points.
  const emoji = "**😀 moved the invoices**";
  const from = [...emoji].indexOf("i");
  expect(found(emoji, [[from, from + 8]])).toEqual(["invoices"]);
});

test("what was said is left as it was: code, globs, a sum, single stars, underscores, a pair that isn't plain", () => {
  // What a reader of code would write, and what the review found rewritten.
  for (const text of [
    "def f(*args, **kwargs) and src/*.ts and __init__",
    "f(**a, **b)",
    "`a*b*c` and `**x**` and `__init__`",
    "2 ** 3 = 8",
    "a * b and c * d",
    "a lone * here, *this* and _that_ and __this__",
    "snake_case_name and my_var_name",
    "**Ask the bank about",
    "a `tick",
    "x**a** and **a**b and ***a***",
    "#hashtag and a # alone",
  ]) {
    expect(drawn(text)).toBe(text.replace(/`([^`]+)`/gu, "$1"));
  }
});
