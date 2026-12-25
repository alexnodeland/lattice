import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { expect, test } from "vitest";
import { GENERATED, generate, LICENCE, MAPPING, pathOf } from "./icons";

// The modules are what icons.json and Phosphor's package say: `moon run ui:icons` rewrites them.
test("src/glyphs holds exactly what the generator writes", async () => {
  const files = await generate();
  expect((await readdir(GENERATED)).sort()).toEqual(Object.keys(files).sort());
  for (const [file, text] of Object.entries(files)) {
    expect(await readFile(join(GENERATED, file), "utf8"), file).toBe(text);
  }
});

test("each icon is one name of the kit's and one of Phosphor's, and none is used twice", () => {
  const phosphor = Object.values(MAPPING);
  expect(new Set(phosphor).size).toBe(phosphor.length);
  for (const name of Object.keys(MAPPING)) {
    expect(name).toMatch(/^[a-z][A-Za-z0-9]*$/);
  }
});

test("a drawing's paths are one d, and anything else is refused", () => {
  const wrap = (inner: string) => `<svg viewBox="0 0 256 256" fill="currentColor">${inner}</svg>`;
  expect(pathOf(wrap('<path d="M0,0Z"/><path d="M1,1Z"/>'), "two")).toBe("M0,0ZM1,1Z");
  expect(() => pathOf(wrap('<circle r="1"/>'), "round")).toThrow("round: more than paths");
  expect(() => pathOf(wrap(""), "empty")).toThrow("empty: no path");
});

test("the licence the wheel carries is the package's", async () => {
  expect(await readFile(join(import.meta.dirname, "..", "licenses", "phosphor.txt"), "utf8")).toBe(
    await readFile(LICENCE, "utf8"),
  );
});
