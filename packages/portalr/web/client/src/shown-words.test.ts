import { expect, test } from "vitest";
import { allShownWords, shownWords } from "../scripts/shown-words";

/** A source's findings, as text; `@{` stands for a template's placeholder. */
const found = (source: string) =>
  shownWords(source.replaceAll("@{", "$" + "{")).map(({ text }) => text);

// Chats, files and automations are what a person reads; the code keeps threads, artifacts and
// rules (portalr ADR-0104). app, admin and ui hold no shown string that says the code's words.
test("no shown string in app, admin or ui says thread, artifact or rule", async () => {
  expect(await allShownWords()).toEqual([]);
});

test("a word in JSX text is found, with its line", () => {
  expect(shownWords("const a = (\n  <p>Open the thread</p>\n);\n")).toMatchObject([
    { line: 2, text: "Open the thread" },
  ]);
});

test("the words a person meets in an attribute are found, even as a single lowercase word", () => {
  expect(found('const a = <Menu label="thread" />;')).toEqual(["thread"]);
  expect(found('const a = <Button aria-label="Rules" title="Archive the rule" />;')).toEqual([
    "Rules",
    "Archive the rule",
  ]);
  expect(found('const a = <Menu label={"artifact"} />;')).toEqual(["artifact"]);
});

test("a string or a template that reads as words is found wherever it is", () => {
  expect(found('const a = "No artifacts yet";')).toEqual(["No artifacts yet"]);
  expect(found("const a = `Not saved: @{why} in the thread`;")).toEqual(["in the thread"]);
  expect(found("const a = `thread @{id}`;")).toEqual(["thread"]);
  expect(found("const a = `@{x} of the rules`;")).toEqual(["of the rules"]);
  expect(found("const a = `Rule`;")).toEqual(["Rule"]);
  expect(found('const a = { label: "rule", title: "A rule" };')).toEqual(["rule", "A rule"]);
});

test("every spelling is found, and only whole words", () => {
  expect(found('const a = "THREADS and an Artifact";')).toEqual(["THREADS and an Artifact"]);
  expect(found('const a = "Rulers and threading and artifactr";')).toEqual([]);
});

test("a name in code is let through", () => {
  const source = `
    import { thread } from "./artifact thread";
    export type Kind = "thread" | "artifact" | "rule";
    const key = "artifact";
    const path = \`/artifacts/@{id}\`;
    const id = \`portalr:model:@{thread}\`;
    const action = "artifactr:post_message";
    const a = <p id="rule" className="rule list" data-testid="the thread" htmlFor="artifact" />;
    const b = cn("flex thread", on && "artifact card");
    const c = kind === "rule" || kind !== "the thread";
    switch (kind) {
      case "the rule":
        return "Chats";
    }
    // The thread's rule
    /* An artifact */
  `;
  expect(found(source)).toEqual([]);
});

test("a case's statements are read, though its label is code", () => {
  expect(found('switch (k) { case "rule": return "the rule"; }')).toEqual(["the rule"]);
});

test("a single capitalised word is words, and a lowercase one is a name", () => {
  expect(found('const a = ["Threads", "threads"];')).toEqual(["Threads"]);
});

test("a template that is a name in code is let through, and one with a gap is not", () => {
  expect(found("const a = `thread:@{id}`;")).toEqual([]);
  expect(found("const a = `thread @{id}`;")).toEqual(["thread"]);
});

test("a listed exception is let through, in its file alone", () => {
  const source = 'const a = "The rule of three";';
  const saying = { file: "maths.tsx", text: "rule of three", reason: "a saying" };
  const exceptions = [saying];
  expect(shownWords(source, "src/maths.tsx", exceptions)).toEqual([]);
  expect(shownWords(source, "src/other.tsx", exceptions)).toHaveLength(1);
  expect(shownWords(source, "src/maths.tsx", [{ ...saying, text: "other" }])).toHaveLength(1);
});

test("a .ts source is read as TypeScript, where a generic arrow is not a tag", () => {
  const source = 'const f = <T>(x: T) => "Open the thread";';
  expect(shownWords(source, "src/words.ts")).toHaveLength(1);
});

test("the new words are let through", () => {
  expect(found('const a = <p title="No chats yet">Open the file in an automation</p>;')).toEqual(
    [],
  );
});
