// The name of the marketplace stands in one place, and a text of the web app that writes
// it out fails here (D-196).
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { sizeOf, Wordmark } from "../components/Wordmark";
import { A_BRAND, A_BRAND_FIRST, BRAND, BRAND_AM, named, SHORTS, SIGN } from "./brand";

const WEB = fileURLToPath(new URL("../..", import.meta.url));
type Called = { latin: string; amharic: string; common: string[] };
const place = JSON.parse(readFileSync(join(WEB, "../../brand/name.json"), "utf8")) as Called & { earlier: Called[] };
const ever = [place, ...place.earlier].flatMap((one) => [
  // A name that is an ordinary word too cannot be told from the word (`common`, brand/make.py).
  ...(one.common.includes("latin") ? [] : [`(?<![A-Za-z])${one.latin}(?![a-z])`]), ...(one.common.includes("amharic") ? [] : [one.amharic]),
]);
const written = new RegExp(ever.length ? ever.join("|") : "(?!)");

const files = readdirSync(join(WEB, "src"), { recursive: true, encoding: "utf8" })
  .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file) && !file.endsWith("schema.d.ts") && !file.endsWith("called.ts")) // made by brand/make.py, which a check holds
  .map((file) => join(WEB, "src", file));

/** Every string and every word on a page in the code; comments are not among them. */
function texts(file: string): string[] {
  const source = ts.createSourceFile(file, readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isStringLiteralLike(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node) || ts.isJsxText(node)) found.push(node.text);
    ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

describe("the name of the marketplace (D-196)", () => {
  it("is written out in no text of the web app", () => {
    expect(files.length).toBeGreaterThan(200);
    // The name of a header that only a program sees.
    const wrong = files.flatMap((file) => texts(file).filter((text) => written.test(text) && text !== "X-MarkX-Client").map((text) => `${relative(WEB, file)}: ${text.trim().slice(0, 80)}`));
    expect(wrong).toEqual([]);
  });

  it("stands on a page wherever a text has its mark, and no mark is left", () => {
    expect(named("[[A brand]] bill of [[brand]], [[a brand]] bill, የ[[brand:am]]ን")).toBe(`${A_BRAND_FIRST} bill of ${BRAND}, ${A_BRAND} bill, የ${BRAND_AM}ን`);
    for (const all of [en, am]) {
      expect(JSON.stringify(all)).not.toMatch(/\[\[|\]\]/);
      expect(JSON.stringify(all)).toMatch(all === en ? BRAND : BRAND_AM);
    }
    expect([BRAND, BRAND_AM]).toEqual([place.latin, place.amharic]);
  });

  it("goes to a visitor's browser without the names before it", () => {
    const own = readFileSync(join(WEB, "src/lib/name.json"), "utf8");
    for (const one of place.earlier) for (const word of [one.latin, one.amharic].filter((some) => some !== place.latin && some !== place.amharic)) expect(own).not.toContain(word);
    for (const short of SHORTS) expect(short).toMatch(/^[A-Z]{2}$/);
  });

  it("stands beside its sign, on two lines of a phone when it has two words, and is read as one", () => {
    const drawn = (name: string) => renderToStaticMarkup(createElement(Wordmark, { label: "Everything", name }));
    const read = (html: string) => html.replace(/<svg.*?<\/svg>/s, "").replace(/<[^>]*>/g, "");
    for (const name of ["Zuq", "Ovelindasquare", "Abuvo Telisk"]) {
      expect(read(drawn(name))).toBe(`${name}, Everything`);
      for (const { d } of SIGN) expect(drawn(name)).toContain(`d="${d}"`);
    }
    // The longer the name, the smaller its letters on a phone, and on the smallest one the way to the
    // account makes room, which stands in the menu and at the bottom too.
    expect(["Zuq", "MarkX", "Hiwotmart", "Ovelindasquare", "Abuvo Telisk"].map((name) => sizeOf(name))).toEqual([
      { letters: "text-lg min-[360px]:text-xl", account: "inline-flex" },
      { letters: "text-lg min-[360px]:text-xl", account: "inline-flex" },
      { letters: "text-base wide:text-xl", account: "hidden min-[360px]:inline-flex" },
      { letters: "text-xs wide:text-xl", account: "hidden min-[390px]:inline-flex" },
      { letters: "text-base wide:text-xl", account: "inline-flex" },
    ]);
  });

  it("is in no file's own name that a visitor downloads", () => {
    expect(readdirSync(join(WEB, "public")).filter((file) => /markx/i.test(file))).toEqual([]);
    expect(existsSync(join(WEB, "public/card.png"))).toBe(true);
  });
});
