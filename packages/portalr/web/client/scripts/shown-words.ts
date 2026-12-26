/**
 * The words a person reads in the portal are chats, files and automations; the code keeps threads,
 * artifacts and rules (portalr ADR-0104). This finds a shown string in `app`, `admin` or `ui` that
 * says thread, artifact or rule as a whole word, by reading each source with the TypeScript
 * compiler's parser: JSX text, the attributes a person meets, and any other string that reads as
 * words. Comments, imports, types and test files are not read.
 *
 * `moon run client:test` runs it (`src/shown-words.test.ts`); `bun run scripts/shown-words.ts`
 * lists what it finds.
 */
import { readdir, readFile } from "node:fs/promises";
import { join, relative } from "node:path";
import ts from "typescript";

/** The names the portal replaces on screen, as whole words, in any case and either number. */
const WORDS = /\b(threads?|artifacts?|rules?)\b/i;

/** The attributes and properties whose string a person reads, even as one lowercase word. */
const SHOWN = new Set([
  "label",
  "title",
  "aria-label",
  "alt",
  "placeholder",
  "caption",
  "summary",
  "confirm",
  "body",
  "description",
  "error",
  "waiting",
  "meta",
  "message",
  "hint",
  "heading",
  "empty",
  "noun",
  "text",
  "tooltip",
  "announce",
  "legend",
  "detail",
]);

/** The attributes that name code or a style, never words a person reads. */
const CODE = new Set([
  "className",
  "class",
  "htmlFor",
  "to",
  "href",
  "src",
  "search",
  "params",
  "testId",
  "viewBox",
  "d",
  "fill",
  "stroke",
]);

/** Calls whose strings are styles, not words. */
const STYLES = new Set(["cn", "cva", "clsx", "tv", "twMerge"]);

/**
 * What the check lets through, each with its reason. A finding is skipped when its file ends with
 * `file` and its text contains `text`. Keep this short: a string that is a person's word belongs
 * in the new words.
 */
const EXCEPTIONS: readonly Exception[] = [];

/** A string the check lets through: where it is, what it says, and why. */
export interface Exception {
  file: string;
  text: string;
  reason: string;
}

export interface Finding {
  file: string;
  line: number;
  text: string;
  /** Where the string sits in the source: its first and last character. */
  start: number;
  end: number;
}

/** Whether a string reads as words a person might meet, rather than a name in code. */
function readsAsWords(text: string): boolean {
  // Spaces count where they trim to nothing too: `thread ${id}` is a word and its gap.
  return /\s/.test(text) || /^[A-Z]/.test(text);
}

/** The name of an attribute or property, if the node is the value of one. */
function nameOf(node: ts.Node): string | undefined {
  const parent = node.parent;
  if (ts.isJsxExpression(parent) && ts.isJsxAttribute(parent.parent)) {
    return parent.parent.name.getText();
  }
  if (ts.isJsxAttribute(parent)) {
    return parent.name.getText();
  }
  if (ts.isPropertyAssignment(parent) && parent.initializer === node) {
    return parent.name.getText().replaceAll(/^["']|["']$/g, "");
  }
  return undefined;
}

/** Whether a string sits where no person reads it: a type, an import, a style or a data attribute. */
function isCode(node: ts.Node): boolean {
  for (let child = node, at: ts.Node | undefined = node.parent; at; child = at, at = at.parent) {
    if (
      ts.isImportDeclaration(at) ||
      ts.isExportDeclaration(at) ||
      ts.isLiteralTypeNode(at) ||
      ts.isTypeNode(at) ||
      ts.isImportTypeNode(at) ||
      ts.isExternalModuleReference(at)
    ) {
      return true;
    }
    if (ts.isCallExpression(at) && STYLES.has(at.expression.getText())) {
      return true;
    }
    if (ts.isJsxAttribute(at)) {
      const name = at.name.getText();
      return CODE.has(name) || name.startsWith("data-") || name === "aria-controls";
    }
    // `kind === "rule"` and `case "rule":` compare code, but a case's statements are not that.
    if (ts.isCaseClause(at) && at.expression === child) {
      return true;
    }
    if (ts.isBinaryExpression(at) && /^[!=]==?$/.test(at.operatorToken.getText())) {
      return true;
    }
    if (ts.isPropertyAssignment(at) && CODE.has(at.name.getText())) {
      return true;
    }
  }
  return false;
}

/** Each shown string in a source that says thread, artifact or rule, with its line. */
export function shownWords(
  source: string,
  file = "source.tsx",
  exceptions: readonly Exception[] = EXCEPTIONS,
): Finding[] {
  const sourceFile = ts.createSourceFile(
    file,
    source,
    ts.ScriptTarget.Latest,
    true,
    file.endsWith(".ts") ? ts.ScriptKind.TS : ts.ScriptKind.TSX,
  );
  const found: Finding[] = [];
  const check = (node: ts.Node, text: string, shown: boolean): void => {
    if (!WORDS.test(text) || isCode(node)) {
      return;
    }
    if (!shown && !readsAsWords(text)) {
      return;
    }
    const { line } = sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile));
    found.push({
      file,
      line: line + 1,
      text: text.replaceAll(/\s+/g, " ").trim(),
      start: node.getStart(sourceFile),
      end: node.getEnd(),
    });
  };
  const visit = (node: ts.Node): void => {
    if (ts.isJsxText(node)) {
      check(node, node.text, true);
    } else if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      check(node, node.text, SHOWN.has(nameOf(node) ?? ""));
    } else if (ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) {
      check(node, node.text, SHOWN.has(nameOf(node.parent.parent) ?? ""));
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return found.filter(
    (finding) =>
      !exceptions.some(
        (exception) => file.endsWith(exception.file) && finding.text.includes(exception.text),
      ),
  );
}

/** The packages whose shown words are held to this, from the workspace's root. */
const SHOWN_IN = ["app/src", "admin/src", "ui/src"] as const;

/** Whether a source file is one a person's screen is made from. */
function isShown(entry: string): boolean {
  return (
    /\.tsx?$/.test(entry) &&
    !/\.test\.tsx?$/.test(entry) &&
    !/(^|\/)(test|generated|glyphs|__screenshots__)\//.test(entry) &&
    !entry.endsWith("routeTree.gen.ts")
  );
}

/** Every finding in app, admin and ui, by file and line. */
export async function allShownWords(): Promise<string[]> {
  const web = join(import.meta.dirname, "..", "..");
  const lines: string[] = [];
  for (const where of SHOWN_IN) {
    for (const entry of (await readdir(join(web, where), { recursive: true })).sort()) {
      if (isShown(entry)) {
        const file = join(web, where, entry);
        for (const { line, text } of shownWords(await readFile(file, "utf8"), file)) {
          lines.push(`${relative(web, file)}:${line}: ${text}`);
        }
      }
    }
  }
  return lines;
}

if (import.meta.main) {
  const found = await allShownWords();
  console.log(found.join("\n"));
  process.exitCode = found.length === 0 ? 0 : 1;
}
