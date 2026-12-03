import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { COLOURS, contrast } from "./theme";

// D-113: the founder's colours are white and green. These checks fail on the
// yellow-and-dark theme before it and hold the line after it.

const SRC = fileURLToPath(new URL("..", import.meta.url));
const CSS = readFileSync(join(SRC, "app", "globals.css"), "utf8");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "api" ? [] : sourceFiles(path);
    return /\.(tsx?|css)$/.test(name) && !name.endsWith(".test.ts") ? [path] : [];
  });
}
const FILES = sourceFiles(SRC).map((path) => ({ path: path.slice(SRC.length), text: readFileSync(path, "utf8") }));

function themeTokens(css: string): Record<string, string> {
  const block = /@theme\s*\{([\s\S]*?)\n\}/.exec(css)?.[1] ?? "";
  return Object.fromEntries([...block.matchAll(/--color-([a-z]+):\s*(#[0-9a-f]{6});/gi)].map((m) => [m[1] ?? "", (m[2] ?? "").toLowerCase()]));
}

describe("the white and green theme (D-113)", () => {
  it("defines exactly the palette in theme.ts, with no yellow", () => {
    expect(themeTokens(CSS)).toEqual(COLOURS);
    expect(CSS).not.toMatch(/adey|#f5b700/i);
    expect(COLOURS.paper).toBe("#ffffff");
  });

  it("keeps every pairing used for words at WCAG AA (4.5:1) or better", () => {
    const pairs: [keyof typeof COLOURS, keyof typeof COLOURS][] = [
      ["ink", "paper"], ["ink", "mint"], ["slate", "paper"], ["slate", "mint"],
      ["highland", "paper"], ["highland", "mint"], ["pine", "mint"], ["clay", "paper"], ["clay", "mint"],
    ];
    for (const [words, ground] of pairs) {
      expect(contrast(COLOURS[words], COLOURS[ground]), `${words} on ${ground}`).toBeGreaterThanOrEqual(4.5);
    }
    // White words on the green buttons and bars, and on red danger buttons.
    for (const ground of ["highland", "pine", "clay"] as const) {
      expect(contrast("#ffffff", COLOURS[ground]), `white on ${ground}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("leaves no yellow or dark accent anywhere in the site", () => {
    const banned = /\b(?:bg|text|border|ring|fill|stroke|from|to|via)-adey\b|--color-adey|#f5b700|(?<![\w:-])bg-ink\b|\bborder-ink\b|\bring-ink\b|bg-\[#/i;
    const offenders = FILES.filter((file) => banned.test(file.text)).map((file) => file.path);
    expect(offenders).toEqual([]);
  });

  it("paints every solid button green, or red for danger", () => {
    // A solid button: a class list, in quotes or a template, that is big
    // enough to tap (min-h-12 or 14), bold, and has a background colour.
    const solid = /["`]([^"`\n]*\bmin-h-1[24]\b[^"`\n]*\bfont-bold\b[^"`\n]*)["`]/g;
    const wrong: string[] = [];
    for (const file of FILES) {
      for (const match of file.text.matchAll(solid)) {
        const backgrounds = (match[1] ?? "").split(/\s+/).filter((c) => /^bg-/.test(c) && !/^bg-(white|transparent)$/.test(c));
        if (backgrounds.some((c) => c !== "bg-highland" && c !== "bg-clay")) wrong.push(`${file.path}: ${backgrounds.join(" ")}`);
      }
    }
    expect(wrong).toEqual([]);
  });
});
