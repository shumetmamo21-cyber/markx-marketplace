import { describe, expect, it } from "vitest";

import openapi from "./api/openapi.json";
import { address, chosen, LAST_PAGE, needsArea, pageCount, PAGE_SIZE, productAddress, readFilters, searchQuery, withoutGone } from "./browse";
import { BRAND } from "@/lib/brand";

// D-123: the filters and the order of a page of products live in its address.

const none = readFilters({});

describe("what the address asks for", () => {
  it("starts with no filter, the best matches first, on page one", () => {
    expect(none).toEqual({ q: "", category: "", condition: "", max: "", stock: false, rating: "", level: "", zone: "", speed: "", sort: "relevance", page: 1 });
    expect(chosen(none)).toEqual([]);
    expect(address("/en/search", none)).toBe("/en/search");
  });

  it("reads every filter", () => {
    const all = readFilters({ q: " tecno ", category: "phones", condition: "used", max: "9000", stock: "1", rating: "4", level: "2", zone: "bole", speed: "24", sort: "total", page: "3" });
    expect(all).toEqual({ q: "tecno", category: "phones", condition: "used", max: "9000", stock: true, rating: "4", level: "2", zone: "bole", speed: "24", sort: "total", page: 3 });
  });

  it(`leaves out what is no choice of ${BRAND}'s`, () => {
    const odd = readFilters({ category: "Phones & more", condition: "broken", max: "-5", rating: "5", level: "9", zone: "Bole; drop", speed: "1", sort: "cheapest", stock: "yes", page: "-2" });
    expect(odd).toEqual(none);
    for (const max of ["", "0", "abc", "1e400", "9007199254740991"]) expect(readFilters({ max }).max, max).toBe("");
    for (const page of ["0", "x", ""]) expect(readFilters({ page }).page, page).toBe(1);
  });

  it("reads a price as people and phones write it", () => {
    for (const [typed, max] of [["9000", "9000"], ["9,000", "9000"], [" 12 500 ", "12500"], ["9000.50", "9000"], ["1e4", "10000"]] as const) {
      expect(readFilters({ max: typed }).max, typed).toBe(max);
    }
  });

  it("reads the first of a name given twice, and at most 100 letters of the words", () => {
    expect(readFilters({ q: ["one", "two"] }).q).toBe("one");
    expect(readFilters({ q: "a".repeat(300) }).q).toHaveLength(100);
  });
});

describe("the question for the API", () => {
  it("asks in santim, for one page", () => {
    const query = searchQuery(readFilters({ q: "tecno", max: "9000", page: "2", rating: "4", level: "1" }), "am");
    expect(query).toMatchObject({ q: "tecno", lang: "am", max_price: 900000, limit: PAGE_SIZE, offset: PAGE_SIZE, min_rating: 4, min_level: 1, sort: "relevance", in_stock: false });
    expect(query.category).toBeUndefined();
    expect(query.zone).toBeUndefined();
  });

  it("never asks for a total or a delivery time without the buyer's area", () => {
    const placeless = readFilters({ sort: "total", speed: "24" });
    expect(needsArea(placeless)).toBe(true);
    expect(searchQuery(placeless, "en")).toMatchObject({ sort: "relevance", max_delivery_hours: undefined });
    const placed = readFilters({ sort: "total", speed: "24", zone: "bole" });
    expect(needsArea(placed)).toBe(false);
    expect(searchQuery(placed, "en")).toMatchObject({ sort: "total", max_delivery_hours: 24, zone: "bole" });
    expect(needsArea(readFilters({ speed: "24" }))).toBe(true);
    expect(needsArea(none)).toBe(false);
  });
});

describe("the address of a product", () => {
  it("is the product's own, unless its card is about another version or an area", () => {
    expect(productAddress("en", "tecno-spark-20")).toBe("/en/p/tecno-spark-20");
    expect(productAddress("am", "tecno-spark-20", null, null)).toBe("/am/p/tecno-spark-20");
    expect(productAddress("en", "tecno-spark-20", "0197-v256")).toBe("/en/p/tecno-spark-20?variant=0197-v256");
    expect(productAddress("en", "tecno-spark-20", null, "bole")).toBe("/en/p/tecno-spark-20?zone=bole");
    expect(productAddress("en", "tecno-spark-20", "0197-v256", "bole")).toBe("/en/p/tecno-spark-20?variant=0197-v256&zone=bole");
  });
});

describe("the address of a change", () => {
  const some = readFilters({ q: "tecno", stock: "1", zone: "bole", sort: "price", page: "4" });

  it("keeps the rest and goes back to page one", () => {
    expect(address("/en/search", some, { condition: "new" })).toBe("/en/search?q=tecno&condition=new&zone=bole&stock=1&sort=price");
    expect(address("/en/search", some, { page: 5 })).toBe("/en/search?q=tecno&zone=bole&stock=1&sort=price&page=5");
  });

  it("reads back as it was written, whatever the words are", () => {
    const words = readFilters({ q: "ስልክ & \"64 GB\" #1", category: "phones", max: "1500", level: "3", speed: "72", zone: "bole", page: "2" });
    const back = new URL(address("/am/search", words, { page: words.page }), "https://markx.example");
    expect(readFilters(Object.fromEntries(back.searchParams))).toEqual(words);
  });

  it("offers to take away each thing chosen, and nothing else", () => {
    expect(chosen(some).map((c) => c.key)).toEqual(["sort", "stock", "zone"]);
    for (const { key, without } of chosen(some)) {
      expect(chosen({ ...some, ...without }).map((c) => c.key), key).not.toContain(key);
    }
    // The words searched for are the page itself, not a filter of it.
    const cleared = chosen(some).reduce((filters, { without }) => ({ ...filters, ...without }), some);
    expect(address("/en/search", cleared)).toBe("/en/search?q=tecno");
  });
});

describe(`what ${BRAND} does not have any more`, () => {
  it("is left out, and the rest is kept", () => {
    const old = readFilters({ q: "tecno", category: "pagers", zone: "bole", stock: "1", page: "2" });
    const category = withoutGone(old, "category_not_found");
    expect(address("/en/search", old, category ?? {})).toBe("/en/search?q=tecno&zone=bole&stock=1");
    const zone = withoutGone(old, "zone_not_found");
    expect(address("/en/search", old, zone ?? {})).toBe("/en/search?q=tecno&category=pagers&stock=1");
  });

  it("never sends anyone round in a circle", () => {
    expect(withoutGone(readFilters({ q: "tecno" }), "category_not_found")).toBeNull();
    expect(withoutGone(readFilters({ category: "phones" }), "zone_not_found")).toBeNull();
    expect(withoutGone(readFilters({ category: "phones", zone: "bole" }), "unknown")).toBeNull();
  });
});

describe("pages", () => {
  it("has at least one", () => {
    expect([0, 1, PAGE_SIZE, PAGE_SIZE + 1, PAGE_SIZE * 3].map(pageCount)).toEqual([1, 1, 1, 2, 3]);
  });

  it("offers no page further than the API goes, and asks for none", () => {
    const { offset } = Object.fromEntries(openapi.paths["/api/v1/search"].get.parameters.map((p) => [p.name, p.schema as { maximum?: number }]));
    const furthest = offset?.maximum ?? 0;
    expect(searchQuery(readFilters({ page: "999999" }), "en").offset).toBeLessThanOrEqual(furthest);
    expect(LAST_PAGE * PAGE_SIZE).toBeGreaterThan(furthest);
    expect(pageCount(1_000_000)).toBe(LAST_PAGE);
  });
});
