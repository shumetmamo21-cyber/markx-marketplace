import { readFileSync } from "node:fs";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../app/globals.css", () => ({}));

import GlobalError from "../app/global-error";
import { FALLBACK_TEXT } from "./fallback-text";

// D-124: Next.js puts the whole-site error page into the script of every page.
// Whatever it imports is paid for on every visit, a second time where the page
// has it already: `next/link` in it cost each page about 4 KB.

describe("the whole-site error page", () => {
  it("brings nothing but its own words and the site's styles", () => {
    const source = readFileSync(new URL("../app/global-error.tsx", import.meta.url), "utf8");
    expect([...source.matchAll(/^import .*?"([^"]+)";$/gm)].map(([, from]) => from)).toEqual(["./globals.css", "@/lib/fallback-text"]);
  });
  it("still leads home, by loading the page afresh, in both languages", () => {
    const html = renderToStaticMarkup(createElement(GlobalError, { error: null, retry: () => undefined }));
    expect(html).toContain('<a href="/" ');
    for (const text of [FALLBACK_TEXT.am, FALLBACK_TEXT.en]) for (const words of [text.pageTitle, text.pageLead, text.tryAgain, text.goHome]) expect(html).toContain(words);
  });
});
