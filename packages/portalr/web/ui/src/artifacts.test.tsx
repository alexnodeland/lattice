import type { Change } from "@portalr/client/diff";
import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import {
  ArtifactContent,
  Diff,
  glanceAt,
  json,
  kindIn,
  LONGEST_TITLE,
  markdown,
  plainTitle,
  rendererFor,
} from "./artifacts";
import { contrast, over, token } from "./test/colours";

const renderers = new Map([["note", markdown()]]);

test("a kind with a renderer renders through it: a note's Markdown", async () => {
  const screen = await render(
    <ArtifactContent kind="note" data={{ text: "# Launch\n\n**Monday**" }} renderers={renderers} />,
  );
  await expect.element(screen.getByRole("heading", { name: "Launch" })).toBeVisible();
  await expect.element(screen.getByText("Monday")).toBeVisible();
});

test("a kind without one shows its data as JSON, so it is never invisible", async () => {
  const screen = await render(
    <ArtifactContent kind="plan" data={{ steps: ["draft", "ship"] }} renderers={renderers} />,
  );
  const tree = screen.getByRole("region", { name: "JSON" });
  await expect.element(tree.getByText("steps")).toBeVisible();
  await expect.element(tree.getByText('"ship"')).toBeVisible();
});

test("a kind named for something every object has still falls back", () => {
  expect(rendererFor("toString", renderers)).toBe(json);
  expect(rendererFor("constructor", new Map())).toBe(json);
});

test("a Markdown field's HTML never renders", async () => {
  const screen = await render(
    <ArtifactContent kind="note" data={{ text: "<b>bold</b>" }} renderers={renderers} />,
  );
  expect(screen.container.querySelector("b")).toBeNull();
});

test("a renderer says what its changes are read from, and how finely", () => {
  expect(markdown("body").text({ body: "Hello", text: "no" })).toBe("Hello");
  expect(markdown().text({ text: 3 })).toBe("");
  expect(markdown().diff).toBe("words");
  expect(json.text({ a: 1 })).toBe('{\n  "a": 1\n}');
  expect(json.diff).toBe("lines");
});

const launch: Change[] = [
  { kind: "same", text: "Launch on " },
  { kind: "removed", text: "Monday" },
  { kind: "added", text: "Tuesday" },
  { kind: "same", text: "." },
];

test("a diff marks what was added and removed, for eyes and for screen readers", async () => {
  const screen = await render(<Diff changes={launch} />);
  const added = screen.container.querySelector("ins");
  const removed = screen.container.querySelector("del");
  expect(added?.textContent).toBe("added: Tuesday");
  expect(removed?.textContent).toBe("removed: Monday");
  const style = (element: Element | null) => getComputedStyle(element as Element);
  expect(style(added).backgroundColor).toBe(token("wash"));
  expect(style(added).textDecorationColor).toBe(token("accent"));
  const washed = over(style(added).backgroundColor, token("surface"));
  expect(contrast(style(added).color, washed)).toBeGreaterThanOrEqual(7);
  expect(style(removed).textDecorationLine).toBe("line-through");
  expect(contrast(style(removed).color, token("paper"))).toBeGreaterThanOrEqual(4.5);
  await expect.element(screen.getByText("Launch on")).toBeVisible();
});

test("a diff takes a caller's classes", async () => {
  const screen = await render(<Diff changes={launch} className="text-xs" />);
  const diff = screen.container.querySelector("p");
  expect(diff?.classList).toContain("text-xs");
  expect(diff?.classList).not.toContain("text-sm");
});

test("changes too large to compare say so", async () => {
  const screen = await render(<Diff changes={null} />);
  await expect.element(screen.getByText("Too large to compare.")).toBeVisible();
});

test("a title is the first line's words, without Markdown's marks, one line, and cut", () => {
  expect(markdown().title({ text: "# Launch **plan**\n\nOn [Tuesday](https://x.test)." })).toBe(
    "Launch plan",
  );
  expect(plainTitle("\n\n- `code` _in_ a list")).toBe("code in a list");
  expect(plainTitle("> quoted\n")).toBe("quoted");
  expect(plainTitle("a   b\t c")).toBe("a b c");
  expect(plainTitle("---\n***\nafter the rules")).toBe("after the rules");
  const long = plainTitle("x".repeat(500)) ?? "";
  expect([...long]).toHaveLength(LONGEST_TITLE);
  expect(long.endsWith("…")).toBe(true);
  // A letter outside the basic plane, past the cut, isn't split in half; an emoji alone is no title.
  expect(plainTitle("𝒜".repeat(200))).toBe(`${"𝒜".repeat(LONGEST_TITLE - 1)}…`);
  expect(plainTitle("😀😀")).toBeNull();
});

test("only paired marks go from a title: a name with underscores or a sum is as written", () => {
  expect(plainTitle("my_file_name and 2*3")).toBe("my_file_name and 2*3");
  expect(plainTitle("_emphasis_ and __strong__ and `code` and ~~gone~~")).toBe(
    "emphasis and strong and code and gone",
  );
  expect(plainTitle("an *unpaired star")).toBe("an *unpaired star");
  // Two stars that don't flank a word aren't a pair.
  expect(plainTitle("2*3 + 4*5")).toBe("2*3 + 4*5");
  expect(plainTitle("a * b * c")).toBe("a * b * c");
  expect(plainTitle("**bold** and *it*")).toBe("bold and it");
  // JSON's title is plain text: Markdown's marks aren't stripped from it.
  expect(json.title({ title: "  a_b  *c*  \n d " })).toBe("a_b *c* d");
});

test("a title is read from a line's first 400 characters, so a hostile line is quick", () => {
  const hostile = `a${"[](".repeat(100_000)}x`;
  const started = performance.now();
  expect(plainTitle(hostile)).not.toBeNull();
  expect(plainTitle(`a${"[\\".repeat(100_000)}x`)).not.toBeNull();
  expect(json.title({ title: "y".repeat(1_000_000) })?.length).toBe(LONGEST_TITLE);
  expect(performance.now() - started).toBeLessThan(1000);
});

test("a title is null, not an error, where the data hold none or odd ones", () => {
  expect(plainTitle("")).toBeNull();
  expect(plainTitle("   \n\n")).toBeNull();
  expect(plainTitle("# \n---")).toBeNull();
  expect(markdown().title({})).toBeNull();
  expect(markdown().title({ text: 3 })).toBeNull();
  expect(markdown("body").title({ body: "Plans\nmore" })).toBe("Plans");
  expect(json.title({ title: "Q3 numbers" })).toBe("Q3 numbers");
  expect(json.title({ title: 7 })).toBeNull();
  expect(json.title({ title: { nested: true } })).toBeNull();
  expect(json.title({ name: "no title field" })).toBeNull();
  expect(json.title({})).toBeNull();
});

test("a kind is said in the screen's words: a rule as an automation, any other as it is", () => {
  expect(kindIn("rule")).toBe("automation");
  expect(kindIn("note")).toBe("note");
});

/** A note's glance. */
const glanced = (text: string) => glanceAt("note", { text }, renderers);

test("a note at a glance is its first lines after its title, without Markdown's marks", () => {
  expect(
    glanced("# Moving day\n\nStart at **nine**, by [the plan](https://x.test).\n\n---\n- Pause it"),
  ).toEqual({ lines: ["Start at nine, by the plan.", "• Pause it"] });
  // A list's marks are dots, a task's box and a number's too.
  expect(glanced("List\n* one\n2. two\n- [x] three")).toEqual({
    lines: ["• one", "• two", "• three"],
  });
  // No more lines than a card shows, however long the note.
  const long = glanced(`Title\n${"a line\n".repeat(5000)}`);
  expect(long).toEqual({ lines: Array.from({ length: 8 }, () => "a line") });
});

test("a first line too long to be the title whole is read in the glance", () => {
  const line = "word ".repeat(40).trim();
  expect(glanced(line)).toEqual({ lines: [line] });
  // Its title alone, or nothing at all, leaves nothing to see.
  expect(glanced("# Moving day")).toBeNull();
  expect(glanced("")).toBeNull();
  expect(glanceAt("note", { text: 4 }, renderers)).toBeNull();
});

test("a kind with no glance of its own shows the line about it, and one with neither nothing", () => {
  const app = { ...json, about: (data: Readonly<Record<string, unknown>>) => String(data.for) };
  const kinds = new Map([["app", app]]);
  expect(glanceAt("app", { for: "Splits a bill." }, kinds)).toEqual({ lines: ["Splits a bill."] });
  expect(glanceAt("app", { for: " " }, kinds)).toBeNull();
  expect(glanceAt("plan", { title: "Plan" }, kinds)).toBeNull();
});
