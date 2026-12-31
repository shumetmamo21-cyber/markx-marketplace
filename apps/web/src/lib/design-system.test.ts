import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { CATEGORY_DRAWINGS, categoryDrawing } from "./drawings";
import * as icons from "./icons";
import { COLOURS, contrast } from "./theme";
import * as ui from "./ui";
import { BRAND } from "@/lib/brand";

// D-123: one set of colours, type sizes, corners, shadows and icons for the
// whole site (docs/design/DESIGN_SYSTEM.md). Tailwind's own scales are cleared
// in globals.css, so a class outside the site's lists would draw nothing: this
// finds it before anybody sees the page.

const SRC = fileURLToPath(new URL("..", import.meta.url));
const CSS = readFileSync(join(SRC, "app", "globals.css"), "utf8");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "api" ? [] : sourceFiles(path);
    return /\.tsx?$/.test(name) && !name.endsWith(".test.ts") ? [path] : [];
  });
}
const FILES = sourceFiles(SRC).map((path) => ({ path: path.slice(SRC.length), text: readFileSync(path, "utf8") }));
const TOKENS = /@theme\s*\{([\s\S]*?)\n\}/.exec(CSS)?.[1] ?? "";
const names = (scale: string) => [...TOKENS.matchAll(new RegExp(`--${scale}-([a-z0-9]+):\\s*[^;]+;`, "g"))].map((m) => m[1] ?? "").filter((name) => !name.includes("--"));

/** Every class name in quotes, without what stands before its last ":". */
function classes(text: string): string[] {
  return [...text.matchAll(/["'`]([^"'`\n]*)["'`]/g)].flatMap((m) => (m[1] ?? "").split(/[\s${}]+/)).map((c) => c.slice(c.lastIndexOf(":") + 1));
}
function outside(prefix: RegExp, allowed: (name: string) => boolean): string[] {
  return FILES.flatMap(({ path, text }) => classes(text).filter((c) => prefix.test(c) && !allowed(c)).map((c) => `${path}: ${c}`));
}

describe("one design system for every page (D-123)", () => {
  it("clears Tailwind's own type sizes, corners and shadows", () => {
    for (const scale of ["text", "radius", "shadow"]) expect(TOKENS).toMatch(new RegExp(`--${scale}-\\*: initial;`));
    expect(names("text")).toEqual(["xs", "sm", "base", "lg", "xl", "2xl", "3xl", "4xl"]);
    expect(names("radius")).toEqual(["card", "sheet"]);
    expect(names("shadow")).toEqual(["card", "raised", "bar"]);
  });

  it("uses only its own colours", () => {
    const colours = new Set([...Object.keys(COLOURS), "white", "transparent", "current"]);
    const painted = /^(?:bg|text|border|ring|fill|stroke|from|to|via|outline|divide|accent|decoration|placeholder|caret)-([a-z]+)(?:-\d+)?(?:\/\d+)?$/;
    // Words with these beginnings that are no colours.
    const others = new Set(["left", "right", "center", "justify", "start", "end", "wrap", "nowrap", "balance", "pretty", "ellipsis", "clip", "xs", "sm", "base", "lg", "xl", "x", "y", "t", "b", "l", "r", "none", "solid", "dashed", "offset", "inset", "image", "cover", "contain", "collapse"]);
    const wrong = outside(painted, (c) => {
      const word = painted.exec(c)?.[1] ?? "";
      return others.has(word) || (colours.has(word) && !/-\d+$/.test(c.replace(/\/\d+$/, "")));
    });
    expect(wrong).toEqual([]);
  });

  it("uses only its own type sizes, corners and shadows", () => {
    const sizes = new Set(names("text").map((name) => `text-${name}`));
    expect(outside(/^text-(?:\d*x[ls]|sm|base|lg|\[)/, (c) => sizes.has(c))).toEqual([]);
    const corner = new RegExp(`^rounded-(?:[trbl]{1,2}-)?(?:${names("radius").join("|")}|full|none)$`);
    expect(outside(/^rounded(?:-|$)/, (c) => corner.test(c))).toEqual([]);
    const shadows = new Set([...names("shadow"), "none"].map((name) => `shadow-${name}`));
    expect(outside(/^(?:drop-)?shadow(?:-|$)/, (c) => shadows.has(c))).toEqual([]);
    // The space between lines belongs to the type size, and differs between
    // the two scripts.
    expect(outside(/^leading-/, () => false)).toEqual([]);
  });

  it("has no colour, type size, corner or shadow written by hand in a page", () => {
    const found = (pattern: RegExp, except: string[] = []) =>
      FILES.filter(({ path }) => !except.includes(path)).flatMap(({ path, text }) => [...text.matchAll(pattern)].map((m) => `${path}: ${m[0]}`));
    // Tailwind's square or round brackets: "bg-[#fff]", "text-[11px]", "text-(--mine)".
    expect(found(/(?<![\w-])(?:bg|text|border|ring|fill|stroke|from|to|via|outline|divide|accent|decoration|placeholder|caret|shadow|rounded|leading|font)-(?:\[|\()[^\])]*[\])]/g)).toEqual([]);
    // A style of its own may say how wide or how far in, never how it looks.
    expect(found(/style=\{\{[^\n]*\b(?:color|background\w*|fontSize|fontWeight|fontFamily|lineHeight|letterSpacing|border\w*|boxShadow|outline\w*|fill|stroke|opacity)\s*:/g)).toEqual([]);
    expect(found(/\bfontSize\b/g, ["components/ShareCards.tsx"])).toEqual([]);
    // Black on white: the code a phone's camera reads (D-107).
    expect(found(/["'`]#[0-9a-fA-F]{3,8}["'`]/g, ["lib/theme.ts", "lib/qr.ts", "components/ShareCards.tsx"])).toEqual([]);
  });

  it("ticks a box and chooses among several in the site's green", () => {
    expect(CSS).toMatch(/\n {2}html \{[^}]*accent-color: var\(--color-highland\);/);
  });

  it("sets the lines of Amharic further apart than those of English", () => {
    const amharic = /:root:lang\(am\) \{([^}]*)\}/.exec(CSS)?.[1] ?? "";
    const height = (rules: string, size: string) => Number(new RegExp(`--text-${size}--line-height: ([\\d.]+);`).exec(rules)?.[1]);
    for (const size of names("text")) expect(height(amharic, size), size).toBeGreaterThan(height(TOKENS, size));
  });

  it("draws every icon from the one set, each with its own line", () => {
    const lines = Object.values(icons);
    expect(new Set(lines).size).toBe(lines.length);
    for (const [name, line] of Object.entries(icons)) {
      expect(line, name).toMatch(/^M[\d\s.,a-zA-Z-]+$/);
      expect(FILES.some(({ path, text }) => path !== "lib/icons.ts" && new RegExp(`\\b${name}\\b`).test(text)), `${name} is drawn somewhere`).toBe(true);
    }
    // None is written in its place, but for the menu's three lines (D-118).
    expect(FILES.filter(({ text }) => /<Icon\s[^>]*\bd=["'`{]\s*["'`]?M\d/.test(text)).map(({ path }) => path)).toEqual(["components/SideMenu.tsx"]);
    // Only the components that draw: an icon, a drawing, the wordmark, the
    // price chart. Everything else asks them.
    const drawn = FILES.filter(({ path, text }) => path.endsWith(".tsx") && text.includes("<svg")).map(({ path }) => path).sort();
    expect(drawn).toEqual(["components/Drawing.tsx", "components/Icon.tsx", "components/PriceHistoryChart.tsx", "components/Wordmark.tsx"]);
  });

  it("keeps words readable on the faintest green too", () => {
    for (const words of ["ink", "slate", "highland", "pine", "clay"] as const) {
      expect(contrast(COLOURS[words], COLOURS.mist), `${words} on mist`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("makes everything that is tapped at least 48 px high", () => {
    for (const [name, shape] of Object.entries(ui)) {
      if (["CARD", "BADGE", "HEADING", "PRODUCT_GRID", "RESULTS_GRID"].includes(name)) continue;
      expect(shape.split(" "), name).toContain("min-h-12");
    }
  });

  it("answers a tap at once on every way through the shop", () => {
    // `PageLink` and `PageForm` show the shape of the page that is coming; a
    // plain link or form stands still until it is there. The side menu does
    // the same with its own links (D-118).
    const browsing = [
      ...["page", "categories/page", "c/[slug]/page", "search/page", "p/[slug]/page", "s/[slug]/page", "cart/page", "not-found"].map((page) => `app/[lang]/(shop)/${page}.tsx`),
      ...["AddToCart", "BottomNavLink", "FilterPanel", "LanguageSwitch", "PageNotFound", "ProductCard", "ProductResults", "Reviews", "SearchBox", "SearchForm", "SiteHeader"].map((name) => `components/${name}.tsx`),
    ];
    for (const path of browsing) {
      const text = FILES.find((file) => file.path === path)?.text;
      expect(text, path).toBeDefined();
      expect(text, path).not.toMatch(/from "next\/link"|method="get"/);
    }
    const menu = FILES.find(({ path }) => path === "components/SideMenu.tsx")?.text ?? "";
    expect(menu.match(/<Link\b/g)?.length).toBe(menu.match(/<Opening page=/g)?.length);
  });

  it(`has a picture of its own for every broad category ${BRAND} starts with`, () => {
    // The categories the migrations put in (D-114, D-115). Whatever staff add
    // later shows the present box, as "other" does.
    const migrations = join(SRC, "..", "..", "api", "migrations", "versions");
    const broad = readdirSync(migrations).filter((name) => name.endsWith(".py")).flatMap((name) =>
      [...readFileSync(join(migrations, name), "utf8").matchAll(/^    \("([a-z-]+)", None, \d+, "/gm)].map((m) => m[1] ?? ""));
    expect(broad.length).toBeGreaterThan(9);
    // And the two that MarkX began with, which are broad ones on the live site (D-179).
    expect(Object.keys(CATEGORY_DRAWINGS).sort()).toEqual([...broad, "phone-accessories", "phones"].sort());
    const drawn = Object.values(CATEGORY_DRAWINGS).map((shapes) => JSON.stringify(shapes));
    expect(new Set(drawn).size).toBe(drawn.length);
    expect(categoryDrawing("computers", "electronics")).toBe(CATEGORY_DRAWINGS.electronics);
    for (const slug of ["phones", "mobile-phones", "smartphones"]) expect(categoryDrawing(slug, "electronics"), slug).toBe(CATEGORY_DRAWINGS.phones);
    for (const slug of ["phone-accessories", "accessories-for-mobiles"]) expect(categoryDrawing(slug), slug).toBe(CATEGORY_DRAWINGS["phone-accessories"]);
    expect(categoryDrawing("electronics-accessories", "electronics")).toBe(CATEGORY_DRAWINGS.electronics);
    expect(categoryDrawing("added-later")).toBe(CATEGORY_DRAWINGS.other);
    expect(categoryDrawing("constructor")).toBe(CATEGORY_DRAWINGS.other);
  });
});
