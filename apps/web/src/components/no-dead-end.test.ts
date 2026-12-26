import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { SearchResult } from "@/lib/api/types";
import { readFilters } from "@/lib/browse";
import { startNamed } from "@/lib/listing";
import { firstSigns } from "@/lib/words-lang";

import { several } from "./admin/SearchWords";
import { NoDeadEnd } from "./NoDeadEnd";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => undefined }), usePathname: () => "/en/search" }));

const card = {
  product_id: "1", slug: "sandal", name: "Leather sandals", brand: null, category_path: "fashion/shoes", min_price_santim: 90000,
  offer_count: 1, seller_count: 1, best_seller_level: 2, in_stock: true, price_is_fresh: true, thumb_url: null,
};
const nothing: SearchResult = { query: "", total: 0, results: [], did_you_mean: [], near: [], near_is_elsewhere: false, without: [], delivered: [], on_cards: [], zone_code: null };
const page = (lang: "en" | "am", words: string, more: Partial<SearchResult> = {}) =>
  renderToStaticMarkup(createElement(NoDeadEnd, { words, result: { ...nothing, ...more }, lang, t: lang === "en" ? en : (am as unknown as typeof en), lite: false }));

describe("no dead ends (D-169)", () => {
  it("asks with the words filled in, and leads a shop to its form with them", () => {
    for (const [lang, t] of [["en", en], ["am", am]] as const) {
      const html = page(lang, "washing machine");
      expect(html).toContain(t.search.requestTitle.replace("'", "&#x27;"));
      expect(html).toMatch(/name="query"[^>]*value="washing machine"/);
      expect(html).toContain(`href="/${lang}/seller?sell=washing%20machine"`);
      expect(html).not.toContain(t.search.near);
    }
  });

  it("calls near what is near, and says so when it is something else", () => {
    expect(page("en", "boots", { near: [card] })).toContain(en.search.near);
    const elsewhere = page("en", "boots", { near: [card], near_is_elsewhere: true });
    expect(elsewhere).toContain(en.search.elsewhere);
    expect(elsewhere).not.toContain(en.search.near);
  });

  it("gives the shop's form the name in its own language", () => {
    expect(startNamed(" ማጠቢያ ማሽን ")).toEqual({ title_am: "ማጠቢያ ማሽን" });
    expect(startNamed("washing machine")).toEqual({ title_en: "washing machine" });
  });
});

it("takes the words of the staff's list however they are parted", () => {
  expect(several("ጫማ፣ ጫማዎች; ሸበጥ፤ ነጠላ ጫማ,\n  sandal ,")).toEqual(["ጫማ", "ጫማዎች", "ሸበጥ", "ነጠላ ጫማ", "sandal"]);
  expect(several(null)).toEqual([]);
});

it("cuts no sign in two, so that the words can stand in an address", () => {
  const words = `${"a".repeat(99)}😀b`;
  expect(encodeURIComponent(firstSigns(words, 100))).toBe(`${"a".repeat(99)}%F0%9F%98%80`);
  expect(readFilters({ q: words }).q).toBe(firstSigns(words, 100));
});
