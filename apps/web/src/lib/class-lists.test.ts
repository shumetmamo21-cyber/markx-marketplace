// Two classes that set one thing (D-124): which of them holds is decided by
// the finished stylesheet, not by their order here. "border-line
// border-highland" is grey, and what waited for a shop had no green frame.
// This reads every class list in the code, in every branch it can take.
import { readdirSync, readFileSync } from "node:fs";

import ts from "typescript";
import { describe, expect, it } from "vitest";

import * as ui from "./ui";

const COLOUR = "(?:ink|paper|card|highland|pine|mint|clay|slate|line|mist|sage|white|transparent|current)(?:/\\d+)?";
const LENGTHS = "p px py pt pb pl pr m mx my mt mb ml mr w h min-h min-w max-w max-h gap gap-x gap-y space-y z top left right line-clamp object items justify shadow grid-cols";
const ONE_THING = [
  ...["border", "bg", "text"].map((kind) => `${kind}-${COLOUR}`),
  "text-(?:xs|sm|base|lg|[234]?xl)", "text-(?:left|right|center)", "font-(?:normal|semibold|bold|extrabold)", "rounded(?:-(?:card|sheet|full|none))?",
  "(?:block|inline|inline-block|flex|inline-flex|grid|hidden|contents)", "(?:static|relative|absolute|fixed|sticky)",
  ...LENGTHS.split(" ").map((name) => `-?${name}-(?!(?:x|y)-).+`),
].map((pattern) => new RegExp(`^${pattern}$`));

/** What two of the classes in a list both set, under the same condition ("lg:", "hover:"). */
export function setTwice(list: string): string[] {
  const classes = [...new Set(list.split(/\s+/).filter(Boolean))].map((name) => {
    const [, when = "", what = ""] = /^((?:[^[\]():]*(?:\[[^\]]*\]|\([^)]*\))?[^[\]():]*:)*)(.+)$/.exec(name) ?? [];
    return { name, when, what };
  });
  return ONE_THING.flatMap((pattern) => {
    const same = classes.filter(({ what }) => pattern.test(what));
    return same.filter((one) => same.some((other) => other !== one && other.when === one.when)).map(({ name }) => name);
  });
}

type Code = { consts: Map<string, ts.Expression>; imports: Map<string, [string, string]>; source: ts.SourceFile };
const SRC = new URL("../", import.meta.url);
const code = new Map<string, Code>();
const under = (folder: string): string[] => readdirSync(new URL(folder.split("/").map(encodeURIComponent).join("/"), SRC), { withFileTypes: true })
  .flatMap((entry) => (entry.isDirectory() ? under(`${folder}${entry.name}/`) : /(?<!\.test)\.tsx?$/.test(entry.name) ? [folder + entry.name] : []));
for (const file of ["app/", "components/", "lib/"].flatMap(under)) {
  const source = ts.createSourceFile(file, readFileSync(new URL(file.split("/").map(encodeURIComponent).join("/"), SRC), "utf8"), ts.ScriptTarget.Latest, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const consts = new Map<string, ts.Expression>();
  const imports = new Map<string, [string, string]>();
  const read = (node: ts.Node) => {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) consts.set(node.name.text, node.initializer);
    if (ts.isImportDeclaration(node) && node.importClause?.namedBindings && ts.isNamedImports(node.importClause.namedBindings)) {
      const from = (node.moduleSpecifier as ts.StringLiteral).text;
      const at = from.startsWith("@/") ? from.slice(2) : from.startsWith(".") ? decodeURIComponent(new URL(from, new URL(file.split("/").map(encodeURIComponent).join("/"), "file:///")).pathname.slice(1)) : null;
      if (at) for (const { name, propertyName } of node.importClause.namedBindings.elements) imports.set(name.text, [at, (propertyName ?? name).text]);
    }
    ts.forEachChild(node, read);
  };
  read(source);
  code.set(file, { consts, imports, source });
}

/** Every text an expression can become; what comes from outside the code counts as none. */
function texts(file: string, node: ts.Expression | undefined, depth = 0): string[] {
  const next = (one: ts.Expression | undefined) => texts(file, one, depth + 1);
  if (!node || depth > 8) return [""];
  if (ts.isStringLiteralLike(node)) return [node.text];
  if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node)) return next(node.expression);
  if (ts.isConditionalExpression(node)) return [...next(node.whenTrue), ...next(node.whenFalse)];
  if (ts.isBinaryExpression(node)) return ["", ...next(node.left), ...next(node.right)];
  if (ts.isTemplateExpression(node)) return node.templateSpans.reduce((made, span) => made.flatMap((before) => next(span.expression).map((mid) => before + mid + span.literal.text)), [node.head.text]);
  if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) return next(node.expression);
  if (ts.isObjectLiteralExpression(node)) return node.properties.flatMap((one) => (ts.isPropertyAssignment(one) ? next(one.initializer) : []));
  if (!ts.isIdentifier(node)) return [""];
  const { consts, imports } = code.get(file)!;
  if (consts.has(node.text)) return next(consts.get(node.text));
  const [from, name] = imports.get(node.text) ?? ["", ""];
  const home = [`${from}.ts`, `${from}.tsx`].find((path) => code.has(path));
  return home ? texts(home, code.get(home)!.consts.get(name), depth + 1) : [""];
}

describe("the class lists of every page", () => {
  it("set nothing twice, in any branch", () => {
    expect(setTwice("rounded-card border border-line p-3 border-highland")).toEqual(["border-line", "border-highland"]);
    expect(setTwice("hover:bg-mint lg:hover:bg-mist hover:bg-white")).toEqual(["hover:bg-mint", "hover:bg-white"]);
    expect(setTwice("max-[20rem]:gap-2 gap-3 lg:gap-5 aria-[current=true]:gap-1")).toEqual([]);
    expect(setTwice("border border-line text-sm text-slate text-center px-4 pb-2 pt-4 gap-x-3 gap-y-1 min-w-0 w-full max-w-md hover:border-highland")).toEqual([]);

    const lists = new Map<string, string>();
    for (const [file, { source }] of code) {
      const look = (node: ts.Node) => {
        if (ts.isJsxAttribute(node) && node.name.getText().endsWith("lassName") && node.initializer) {
          const value = ts.isJsxExpression(node.initializer) ? node.initializer.expression : (node.initializer as ts.StringLiteral);
          for (const list of texts(file, value)) lists.set(list, `${file}:${source.getLineAndCharacterOfPosition(node.getStart()).line + 1}`);
        }
        ts.forEachChild(node, look);
      };
      look(source);
    }
    expect(lists.size).toBeGreaterThan(500);
    expect([...lists].map(([list, at]) => [at, setTwice(list)] as const).filter(([, twice]) => twice.length)).toEqual([]);
  });

  // With letters twice as large a button on a small phone is 230 px wide, and
  // the space beside its words took 80 of them. Where the letters are wide too,
  // as on GitHub's computer, "Call +251911000950" stood in four lines.
  it("keep the space beside the words of a button and a choice as it is when the letters grow", () => {
    const beside = (list: string) => [...list.matchAll(/(?:^|\s)(?:px|gap)-(\S+)/g)].map(([, space = ""]) => space);
    const still = (space: string) => /^\[min\(([\d.]+)rem,(\d+)px\)\]$/.exec(space)?.slice(1).map(Number);
    for (const [name, space] of [["BUTTON", 20], ["BUTTON_QUIET", 20], ["BUTTON_DANGER", 20], ["BUTTON_FINAL", 20], ["CHOICE", 12]] as const) {
      const [rem, px] = still(beside(ui[name]).at(-1) ?? "") ?? [];
      // The same as ever with letters of the usual size.
      expect([name, px, rem! * 16], ui[name]).toEqual([name, space, space]);
    }
    expect(beside(ui.CHOICE).map(still)).toEqual([[0.75, 12], [0.75, 12]]);
  });
});
