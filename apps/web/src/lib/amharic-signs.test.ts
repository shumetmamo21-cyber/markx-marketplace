// How Amharic is written on the pages (D-200): with its own comma, and a shop's name in «…» wherever
// something is joined to it.
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { listed } from "./i18n";
import am from "../../messages/am.json";

const texts = (of: unknown, at = ""): [string, string][] =>
  typeof of === "string" ? [[at, of]] : Object.entries(of as object).flatMap(([key, value]) => texts(value, at ? `${at}.${key}` : key));
const files = (folder: string): string[] =>
  readdirSync(folder).flatMap((name) => {
    const one = path.join(folder, name);
    return statSync(one).isDirectory() ? files(one) : /\.tsx?$/.test(name) && !name.includes(".test.") ? [one] : [];
  });

describe("the signs of Amharic", () => {
  it("no text has a Latin comma beside Amharic letters", () => {
    expect(texts(am).filter(([, text]) => /[\u1200-\u137f»})],(?!\d)|, ?[\u1200-\u137f«{]/.test(text))).toEqual([]);
  });

  it("no page puts several things in a row with a Latin comma whatever the language", () => {
    expect(listed(["ቦሌ", null, "", "ኦሮሚያ"], "am")).toBe("ቦሌ፣ ኦሮሚያ");
    expect(listed(["Bole", undefined, "Oromia"], "en")).toBe("Bole, Oromia");
    expect(files("src").filter((file) => /join\((["'`]), \1\)/.test(readFileSync(file, "utf8")))).toEqual([]);
  });

  it("a shop's name stands in « » where something is joined to it", () => {
    const joined = texts(am).filter(([, text]) => /[\u1200-\u135a]\{(?:shop|store|seller)\}|\{(?:shop|store|seller)\}[\u1200-\u135a]/.test(text));
    expect(joined).toEqual([]);
  });
});
