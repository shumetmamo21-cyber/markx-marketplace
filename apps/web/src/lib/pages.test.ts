import { readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { hasPage } from "./pages";

const APP = join(import.meta.dirname, "../app/[lang]");

/** The first word of every address that has a page: a folder's name, and
 * through a group such as `(shop)` the folders inside it. */
function firstWords(folder: string): string[] {
  return readdirSync(folder, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !entry.name.startsWith("["))
    .flatMap(({ name }) => (name.startsWith("(") ? firstWords(join(folder, name)) : [name]));
}

describe("which addresses have a page", () => {
  const words = firstWords(APP);

  it("knows the first word of every page there is", () => {
    expect(words).toContain("search");
    expect(words.filter((word) => !hasPage(word))).toEqual([]);
    expect(hasPage("")).toBe(true); // the home page
  });

  it("knows no other word", () => {
    for (const word of ["no-such-page", "Search", "cart2", "constructor", "(shop)", "[...missing]"]) expect(hasPage(word)).toBe(false);
  });
});
