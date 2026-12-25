import { readFileSync } from "node:fs";

import { expect, test } from "vitest";

// The list of who reads which text (D-157) goes into "Amharic to read" as "Where: …".
test("where each text is met is what the code says today", { timeout: 60_000 }, async () => {
  const { OUT, asFile, pagesOfTexts } = (await import("../../scripts/where-texts.mjs" as string)) as { OUT: string; asFile: (pages: object) => string; pagesOfTexts: () => Record<string, string[]> };
  const pages = pagesOfTexts();
  expect(Object.keys(pages).length).toBeGreaterThan(2_500);
  expect(pages["cart.title"]).toContain("/cart");
  // When this fails: `node scripts/where-texts.mjs` here, then
  // `uv run python -m scripts.amharic_texts` in apps/api.
  expect(readFileSync(OUT, "utf8") === asFile(pages), "apps/api/scripts/amharic_pages.json is out of date").toBe(true);
});
