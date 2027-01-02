// The cards, the filter panel and the pages of results (D-123), drawn without
// a browser: what a buyer reads must be what the API said and what they chose.
import { createElement, type ComponentProps } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import type { CardFacts, ProductCard as Card, SearchResult } from "@/lib/api/types";
import { PAGE_SIZE, readFilters, searchQuery } from "@/lib/browse";
import type { Messages } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ useRouter: () => ({}) }));

import { ProductList } from "./ProductList";
import { ProductResults } from "./ProductResults";

const t = en as unknown as Messages;
const card: Card = { product_id: "p1", slug: "tecno", name: "Tecno", brand: null, category_path: "/phones/", thumb_url: "/t.webp", min_price_santim: 980000, price_is_fresh: true, in_stock: true, offer_count: 3, seller_count: 3, best_seller_level: 2 };
const facts: CardFacts = { product_id: "p1", price_santim: 980000, unit: "piece", prices_differ: true, price_from: false, price_is_fresh: true, takes_orders: true, store_slug: "a", store_name: "Shop A", store_level: 2, other_shops: 2, variant_id: "v2", is_digital: false, door_fee_santim: 205000, door_hours: 48, fetch_there: false, not_sent_there: false, rating_average: 4.5, rating_count: 4 };
const categories = [{ id: "c1", slug: "phones", name: "Phones", is_active: true, children: [] }] as unknown as ComponentProps<typeof ProductResults>["categories"];

const plain = (html: string) => html.replace(/<[^>]+>/g, "|").replace(/(\|\s*)+/g, "|").replaceAll("&#x27;", "'").replaceAll("&amp;", "&");
const draw = (one: Partial<CardFacts> = {}, more: { place?: string; zone?: string; eager?: number; card?: Partial<Card> } = {}) =>
  renderToStaticMarkup(createElement(ProductList, { cards: [{ ...card, ...more.card }], facts: [{ ...facts, ...one }], lang: "en", t, place: more.place, zone: more.zone, eager: more.eager }));

describe("a product card", () => {
  it("says the name, the price, the stars and the shop, in this order and nothing between them (D-179)", () => {
    expect(plain(draw())).toBe("|Tecno|ETB 9,800|4.5 out of 5 stars|4.5|(4)|Shop A|Level 2 seller|");
    // How many more shops have it, and that prices differ, stand on the product's own page.
    for (const more of [{ other_shops: 1 }, { other_shops: 7, prices_differ: false }]) expect(plain(draw(more))).toBe(plain(draw()));
  });
  it("says “from” where other sizes of the very same product cost more (D-209)", () => {
    expect(plain(draw({ price_from: true }))).toBe(plain(draw()).replace("ETB 9,800", "from ETB 9,800"));
  });
  it("says what the price is for, where it is not for a piece (D-215)", () => {
    expect(plain(draw({ unit: "kilo" }))).toBe(plain(draw()).replace("ETB 9,800", "ETB 9,800 a kilo"));
  });
  it("has a photo with round corners, and no frame around the words", () => {
    const html = draw();
    expect(html).toMatch(/<a [^>]*class="(?![^"]*border)[^"]*"[^>]*><span class="block aspect-square [^"]*rounded-card border [^"]*"><img src="\/t\.webp"/);
    // Should a photo be missing, its place is not: the cards beside it stay in line.
    expect(draw({}, { card: { thumb_url: null } })).toMatch(/<span class="flex aspect-square [^"]*"><svg/);
  });
  it("says that it is sold out, or that its shop is away", () => {
    expect(plain(draw({ price_santim: null }))).toContain(`|Tecno|${en.card.outOfStock}|`);
    expect(plain(draw({ takes_orders: false, orders_from: null }))).toContain(`|ETB 9,800|${en.opening.cardAway}|`);
  });
  it("marks only a shop of level 2 or higher", () => {
    expect(plain(draw())).toContain("|Level 2 seller|");
    for (const store_level of [0, 1]) expect(plain(draw({ store_level })), String(store_level)).not.toContain("seller|");
  });
  it("says what the delivery of the same offer costs and how long it takes, as the API gave it, and only when the place is known", () => {
    expect(plain(draw({}, { place: "Bole" }))).toMatch(/\|Shop A\|Level 2 seller\|Delivery \|ETB 2,050 · 2 days\|/); // the amount and the time stay together
    expect(plain(draw({ door_hours: 24 }, { place: "Bole" }))).toContain("|Delivery |ETB 2,050 · 24 hours|");
    expect(plain(draw({ door_fee_santim: 0 }, { place: "Bole" }))).toContain("|Free delivery · 2 days|");
    expect(plain(draw())).not.toContain("Delivery");
  });
  const nobody = { door_fee_santim: null, door_hours: null, not_sent_there: true };
  it("says that nobody delivers there, and where, only when a place is chosen", () => {
    expect(plain(draw(nobody, { place: "Hawassa" }))).toContain("|Not delivered to Hawassa|");
    expect(plain(draw(nobody))).not.toContain("Not delivered");
  });
  it("says that it is picked up at the shop in the buyer's own town, where nobody brings it, and not at the buyer's place (D-180, D-207)", () => {
    const html = plain(draw({ ...nobody, not_sent_there: false, fetch_there: true }, { place: "Hawassa" }));
    expect(html).toContain("|Pick up at the shop|");
    expect(html).not.toContain("Hawassa");
    expect(html).not.toContain("Not delivered");
  });
  it("says of a digital item that nothing has to be delivered", () => {
    const html = plain(draw({ door_fee_santim: null, door_hours: null, is_digital: true }, { place: "Bole" }));
    expect(html).toContain(`|${en.digital.noDelivery}|`);
    expect(html).not.toContain("Not delivered");
  });
  it("says nothing of how old the price is: the product's own page does (D-179)", () => {
    expect(plain(draw({ price_is_fresh: false }, { card: { price_is_fresh: false } }))).toBe(plain(draw()));
  });
  it("opens the version of its price, in the place that the address names where the browser remembers none", () => {
    expect(draw()).toContain('href="/en/p/tecno?variant=v2"');
    expect(draw({}, { zone: "bole" })).toContain('href="/en/p/tecno?variant=v2&amp;zone=bole"');
  });
  it("shows the rating, and fetches a photo at once only where it is seen at once", () => {
    expect(plain(draw())).toContain("|4.5|(4)|");
    expect(plain(draw({ rating_count: 1234 }))).toContain("|(1,234)|");
    expect(plain(draw({ rating_average: null, rating_count: 0 }))).not.toContain("(0)");
    expect(draw()).toContain('loading="lazy"');
    expect(draw({}, { eager: 1 })).toContain('loading="eager"');
  });
});

const chosen = { q: "tecno", category: "phones", condition: "used", max: "9000", stock: "1", rating: "4", level: "2", zone: "bole", speed: "48", sort: "price" };
const page = (raw: Record<string, string>, total = 1, path = "/en/search") => {
  const result: SearchResult = { query: "", total, results: total ? [card] : [], did_you_mean: [], delivered: [], on_cards: [facts], near: [], near_is_elsewhere: false, without: [], zone_code: raw.zone ?? null };
  return renderToStaticMarkup(createElement(ProductResults, { path, filters: readFilters(raw), result, categories, place: raw.zone ? "Bole" : null, lang: "en", t, empty: "EMPTY" }));
};
/** What the form of the panel would send, as a browser reads the page. */
const sent = (html: string) => {
  const form = html.slice(html.indexOf("<form"), html.indexOf("</form>"));
  const out: Record<string, string> = {};
  for (const [tag] of form.matchAll(/<input[^>]*>/g)) {
    const at = (name: string) => tag.match(new RegExp(` ${name}="([^"]*)"`))?.[1] ?? "";
    if (!/type="(radio|checkbox)"/.test(tag) || / checked=""/.test(tag)) out[at("name")] = at("value");
  }
  for (const [, name, inside] of form.matchAll(/<select[^>]*name="([^"]*)"[^>]*>(.*?)<\/select>/g)) out[name!] = inside!.match(/<option value="([^"]*)" selected=""/)?.[1] ?? "";
  return out;
};

describe("the filter panel", () => {
  it("asks the API for everything chosen", () => {
    expect(searchQuery(readFilters({ ...chosen, page: "2" }), "en")).toEqual({ q: "tecno", lang: "en", sort: "price", limit: PAGE_SIZE, offset: PAGE_SIZE, category: "phones", condition: "used", max_price: 900000, in_stock: true, min_rating: 4, min_level: 2, zone: "bole", max_delivery_hours: 48 });
  });
  it("has everything chosen marked, so that the next filter does not lose it", () => {
    expect(sent(page(chosen))).toEqual(chosen);
  });
  it("sends nothing that was not chosen", () => {
    expect(Object.fromEntries(Object.entries(sent(page({}))).filter(([, value]) => value))).toEqual({ sort: "relevance" });
  });
});

describe("what is chosen", () => {
  it("stands beside the button in words, each with the address without it", () => {
    const html = page(chosen);
    for (const words of ["Phones", "Used", "Up to ETB 9,000", en.search.inStock, "4 stars and up", "Level 2 and up", "Bole", "Within 2 days", en.search.sortPrice]) expect(html, words).toContain(`aria-label="Remove: ${words}"`);
    expect(html).toMatch(/aria-label="Remove: Up to ETB 9,000"[^>]* href="\/en\/search\?q=tecno&amp;category=phones&amp;condition=used&amp;rating=4&amp;level=2&amp;zone=bole&amp;speed=48&amp;stock=1&amp;sort=price"/);
  });
  it("says why a total or a speed needs the buyer's area", () => {
    expect(page({ sort: "total" })).toContain(en.search.needZone);
    expect(page({ sort: "total", zone: "bole" })).not.toContain(en.search.needZone);
  });
});

describe("the pages of results", () => {
  const links = (html: string) => [...html.matchAll(/<a [^>]*href="([^"]*page=[^"]*|[^"]*)"[^>]*>(?:<svg.*?<\/svg>)?(Next|Previous)/g)].map(([, href, words]) => [words, href!.replaceAll("&amp;", "&")]);
  it("keep the words and the filters", () => {
    expect(links(page({ q: "tecno", zone: "bole", stock: "1", page: "2" }, 3 * PAGE_SIZE))).toEqual([["Previous", "/en/search?q=tecno&zone=bole&stock=1"], ["Next", "/en/search?q=tecno&zone=bole&stock=1&page=3"]]);
  });
  it("end with the last one", () => {
    expect(links(page({ page: "3" }, 3 * PAGE_SIZE))).toEqual([["Previous", "/en/search?page=2"]]);
    expect(links(page({}, PAGE_SIZE))).toEqual([]);
  });
});
