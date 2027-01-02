// The browsing pages (D-123), drawn without a browser from answers of the API
// that stand here: what they say of money, whose offer is bought, where their
// links lead, and that nothing which could not be read is called empty.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import { SENDS } from "@/lib/api/examples.test.data";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}) }));
// Where the goods should go, as the browser remembers it (D-180).
let mine: { zone: string; area: string; en: string; am: string } | null = null;
vi.mock("@/lib/here", () => ({ myPlace: async () => mine }));
vi.mock("@/lib/session", () => ({ getSignedIn: async () => null, hidesSomething: async () => false }));
vi.mock("./AddToCart", () => ({ AddToCart: ({ offerId, price }: { offerId: string; price?: string }) => createElement("i", null, `BUY ${offerId}${price ? ` BAR ${price}` : ""}`) }));
/** The API's answers by address: a function refuses with a 404 and its code,
 * and what is not here failed. */
let answers: Record<string, unknown> = {};
/** What was asked for last at each address. */
let asked: Record<string, Record<string, unknown> | undefined> = {};
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({
    GET: async (path: string, options?: { params?: { query?: Record<string, unknown> } }) => {
      asked[path] = options?.params?.query;
      const answer = answers[path];
      if (answer === undefined) return { error: {}, response: { status: 500 } };
      if (typeof answer === "function") return { error: { error: { code: answer() as string } }, response: { status: 404 } };
      return { data: answer, response: { status: 200 } };
    },
  }),
}));

import CategoryPage from "../app/[lang]/(shop)/c/[slug]/page";
import HomePage from "../app/[lang]/(shop)/page";
import ProductPage from "../app/[lang]/(shop)/p/[slug]/page";
import ShopPage from "../app/[lang]/(shop)/s/[slug]/page";
import ShopSearchPage from "../app/[lang]/(shop)/s/[slug]/search/page";
import SearchPage from "../app/[lang]/(shop)/search/page";
import { BRAND } from "@/lib/brand";

type Page = (props: never) => Promise<ReactElement>;
const draw = async (page: unknown, slug = "", query: Record<string, string> = {}) =>
  renderToStaticMarkup(await (page as Page)({ params: Promise.resolve({ lang: "en", slug }), searchParams: Promise.resolve(query) } as never)).replaceAll("&amp;", "&").replaceAll("&#x27;", "'");
const plain = (html: string) => html.replace(/<[^>]+>/g, "|").replace(/(\|\s*)+/g, "|");
/** Where a page sends the browser instead of being shown. */
const sentTo = async (page: unknown, slug: string, query: Record<string, string>) => draw(page, slug, query).then(() => "nowhere", (error: { digest?: string }) => error.digest?.split(";")[2]);
/** The part of the page from one heading on. */
const from = (html: string, id: string) => html.slice(html.indexOf(`id="${id}"`));

const API = "/api/v1/catalog/products/{slug}";
const offer = {
  id: "best", variant_id: "v2", condition: "new", currency: "ETB", price_santim: 1000000, total_santim: 1015000, delivery_fee_santim: 15000, delivery_promised_hours: 24, delivery_method: "seller_rider",
  store_slug: "a", store_name: "Shop A", seller_verification_level: 2, in_stock: true, available: 3, is_default: true, default_reason: "lowest_total_delivered", offers_shop_collection: false,
  price_is_fresh: true, price_confirmed_at: new Date().toISOString(), warranty_months: 0, warranty_note: null, digital_delivery: null, made_to_order_days: null, town_code: "addis_ababa", town_name_en: "Addis Ababa", town_name_am: "አዲስ አበባ", brought_in_own_town: true, sent_to_other_towns: false, in_the_same_town: true,
};
const other = { ...offer, id: "other", price_santim: 1020000, total_santim: 1020000, delivery_fee_santim: 0, delivery_promised_hours: 48, store_slug: "b", store_name: "Shop B", is_default: false, default_reason: null, offers_shop_collection: true };
const review = (n: number, store_slug: string) => ({ id: `r${n}`, product_rating: 5, seller_rating: 5, created_at: new Date().toISOString(), variant_label: "", body: "", seller_reply: null, store_slug });
const card = { product_id: "p1", slug: "tecno", name: "Tecno", thumb_url: null, min_price_santim: 1000000, price_is_fresh: true, in_stock: true };
const nothing = { query: "", total: 0, results: [], did_you_mean: [], delivered: [], on_cards: [], zone_code: null };

beforeEach(() => {
  mine = null;
  asked = {};
  answers = {
    [API]: { id: "p1", slug: "tecno", name: "Tecno", description: "", category: { slug: "phones", name: "Phones" }, brand: null, sold_by: null, specs: [], variants: [{ id: "v1", label: "64 GB", is_active: true }, { id: "v2", label: "128 GB", is_active: true }] },
    [`${API}/offers`]: { zone_code: "bole", zone_name_en: "Bole", zone_name_am: "ቦሌ", offers: [offer, other] },
    [`${API}/images`]: { catalogue: [], real_photos: [], stores: [] },
    [`${API}/reviews`]: { summary: { count: 1, average: 5, stars: { 5: 1 } }, reviews: Array.from({ length: 10 }, (_, n) => review(n, n ? "shop-a" : "gone")), stores: [{ slug: "shop-a", name: "Shop A", has_page: true }, { slug: "gone", name: "Gone Shop", has_page: false }] },
    "/api/v1/catalog/categories": [],
    "/api/v1/catalog/categories/{slug}": { slug: "phones", name: "Phones", breadcrumbs: [], children: [] },
    "/api/v1/search/home": { popular: [card], newest: [card], best_prices: [card], others: [card], others_total: 1, on_cards: [] },
    "/api/v1/search": nothing,
    "/api/v1/catalog/stores/{slug}": { slug: "a", name: "Shop A", delivery: SENDS, checks: {}, areas_served: [], verification_level: 2, shop_address: "", working_hours: "", return_policy: "", member_since: new Date().toISOString(), completed_orders: 0, figures_days: 90, confirmation_share: null, delivery_success_share: null, median_minutes_to_confirm: null },
    "/api/v1/catalog/stores/{slug}/offers": [{ ...offer, product_slug: "tecno", product_name: "Tecno", variant_label: "128 GB", thumb_url: null }],
    "/api/v1/catalog/stores/{slug}/reviews": { summary: { count: 0, average: null, stars: {} }, reviews: [], stores: [] },
  };
});

describe("a product's page in the buyer's area", () => {
  const at = { variant: "v2", zone: "bole" };
  it("says the fee, the time and the total of each offer, and keeps the version and the area on every way on", async () => {
    const html = await draw(ProductPage, "tecno", at);
    expect(plain(from(html, "delivery"))).toContain("|Delivered to Bole for ETB 150, within 24 hours|Total to your door: ETB 10,150|");
    expect(plain(from(html, "offers"))).toContain("|Delivered to Bole at no charge, within 2 days|Total to your door: ETB 10,200|");
    // The way to another place comes back to the version that was looked at.
    expect(html).toContain(`href="/en/deliver-to?next=${encodeURIComponent("/en/p/tecno?variant=v2")}"`);
    expect(html).toContain('href="/en/p/tecno?variant=v1&zone=bole"');
    expect(html).toContain('href="/en/p/tecno?variant=v2&zone=bole&reviews=r9#reviews"');
  });
  it("says whether the best offer's shop can be collected from", async () => {
    expect(plain(await draw(ProductPage, "tecno", at))).toContain(`|${en.product.deliveryOnly}|`);
  });
  it("goes by the place that the browser remembers, whatever an old link names, and says where the shop stands (D-180)", async () => {
    mine = { zone: "hawassa", area: "a", en: "Hawassa", am: "ሐዋሳ" };
    const far = { ...offer, delivery_fee_santim: 25000, delivery_promised_hours: 72, delivery_method: "transport", in_the_same_town: false, total_santim: 1025000 };
    const never = { ...other, delivery_fee_santim: null, delivery_method: null, delivery_promised_hours: null, in_the_same_town: false, town_name_en: "Bahir Dar" };
    answers[`${API}/offers`] = { zone_code: "hawassa", zone_name_en: "Hawassa", zone_name_am: "ሐዋሳ", offers: [far, never] };
    const html = await draw(ProductPage, "tecno", at);
    expect(asked[`${API}/offers`]).toMatchObject({ zone: "hawassa" });
    expect(html).toMatch(/data-deliver-to=""[^]*?Deliver to <b>Hawassa<\/b>/);
    expect(plain(from(html, "delivery"))).toContain(`|Delivered to Hawassa for ETB 250, within 3 days|Total with delivery: ETB 10,250|${en.product.byTransport}|`);
    expect(plain(from(html, "offers"))).toContain("|This product is not delivered to Hawassa. The shop is in Bahir Dar.|");
    // The place is remembered: it stands in no address of the page.
    expect(html).not.toContain("zone=");
  });
  it('sells each offer by its own "Add to cart", and the best one from the bar', async () => {
    expect([...(await draw(ProductPage, "tecno", at)).matchAll(/BUY [^<]*/g)].map(([words]) => words)).toEqual(["BUY best BAR ETB 10,000", "BUY other"]);
  });
  it("names the shop of every review, with a link only where there is a page", async () => {
    const html = await draw(ProductPage, "tecno", at);
    expect(plain(html)).toContain("Shop: Gone Shop");
    expect(plain(html)).toContain("|Shop: Shop A|");
    expect(html).toMatch(/<a [^>]*wrap-anywhere[^>]*>Shop: Shop A</); // a name of one long word goes on in the next line
    expect(html).not.toContain("/en/s/gone");
    expect(plain(html).match(/\|1 review\|/g)).toHaveLength(2); // at the top and beside the stars
  });
});

describe("the version a product's page shows", () => {
  const smaller = { ...offer, id: "smaller", variant_id: "v1", price_santim: 800000 };
  const shown = async (query: Record<string, string> = {}) => /aria-current="true"[^>]*>([^<]*)</.exec(await draw(ProductPage, "tecno", query))?.[1];
  const sells = (...offers: object[]) => { answers[`${API}/offers`] = { zone_code: null, offers }; };

  it("is one that can be bought, and the prices are that version's", async () => {
    sells(offer, { ...smaller, in_stock: false, is_default: false });
    expect(await shown()).toBe("128 GB");
    expect(await draw(ProductPage, "tecno")).toContain("BUY best BAR ETB 10,000");
    sells(offer, smaller);
    expect(await shown()).toBe("64 GB");
    expect(await draw(ProductPage, "tecno")).toContain("BUY smaller BAR ETB 8,000");
  });
  it("is the one the address names, and says when it is sold out", async () => {
    sells(offer, { ...smaller, in_stock: false, is_default: false });
    expect(await shown({ variant: "v1" })).toBe("64 GB");
    const html = await draw(ProductPage, "tecno", { variant: "v1" });
    expect(plain(html)).toContain(`|${en.product.outOfStock}|`);
    expect(html).not.toContain("BUY");
    // Nothing is promised about bringing what cannot be bought.
    expect(plain(html)).not.toContain(en.product.deliveryTitle);
  });
});

describe("what could not be read", () => {
  it("is never called empty", async () => {
    answers = { [API]: answers[API], "/api/v1/catalog/categories/{slug}": answers["/api/v1/catalog/categories/{slug}"], "/api/v1/catalog/stores/{slug}": answers["/api/v1/catalog/stores/{slug}"] };
    expect(plain(await draw(HomePage))).toContain(`|${en.home.notLoaded}|`);
    await expect(draw(SearchPage)).rejects.toThrow();
    await expect(draw(CategoryPage, "phones")).rejects.toThrow();
  });
  it("is never called empty on a product's page", async () => {
    delete answers[`${API}/offers`];
    expect(await draw(ProductPage, "tecno").catch(() => "the error page")).not.toContain(en.product.noOffers);
  });
  it("is never called empty on a shop's page", async () => {
    delete answers["/api/v1/catalog/stores/{slug}/offers"];
    expect(await draw(ShopPage, "a").catch(() => "the error page")).not.toContain(en.store.noOffers);
  });
  it("is never called gone: only what the API does not know is", async () => {
    const all = answers;
    for (const [page, slug, path] of [[ProductPage, "tecno", API], [ShopPage, "a", "/api/v1/catalog/stores/{slug}"], [CategoryPage, "phones", "/api/v1/catalog/categories/{slug}"]] as const) {
      answers = Object.fromEntries(Object.entries(all).filter(([address]) => address !== path));
      const thrown = await draw(page, slug).then(() => null, (error: { digest?: string }) => error);
      expect(thrown, path).not.toBeNull();
      expect(thrown?.digest ?? "", path).not.toContain("404");
    }
  });
});

describe("the ways on", () => {
  it('open from "See all" what the group on the home page shows', async () => {
    const html = await draw(HomePage);
    for (const [id, href] of [["popular", "/en/search?stock=1"], ["newest", "/en/search?stock=1&sort=newest"], ["best-prices", "/en/search?stock=1&sort=price"]]) expect(from(html, id!)).toMatch(new RegExp(`^[^]{0,400}href="${href!.replace(/[?]/g, "\\?")}"`));
  });
  it("tell an empty category from filters that leave nothing", async () => {
    expect(plain(await draw(CategoryPage, "phones"))).toContain(`|${en.search.categoryEmpty}|`);
    expect(plain(await draw(CategoryPage, "phones", { condition: "used" }))).toContain(`|${en.search.noneTitle}|`);
  });
  it(`lead round a category or an area that ${BRAND} has no more`, async () => {
    answers["/api/v1/search"] = () => "zone_not_found";
    expect(await sentTo(SearchPage, "", { q: "tecno", zone: "gone", sort: "price" })).toBe("/en/search?q=tecno&sort=price");
    expect(await sentTo(CategoryPage, "phones", { zone: "gone", stock: "1" })).toBe("/en/c/phones?stock=1");
    answers["/api/v1/search"] = () => "category_not_found";
    expect(await sentTo(SearchPage, "", { q: "tecno", category: "pagers" })).toBe("/en/search?q=tecno");
  });
  it("end with the last page of the results", async () => {
    answers["/api/v1/search"] = { ...nothing, total: 60 };
    expect(await sentTo(SearchPage, "", { q: "tecno", page: "900" })).toBe("/en/search?q=tecno&page=3");
    expect(await sentTo(CategoryPage, "phones", { page: "4" })).toBe("/en/c/phones?page=3");
  });
  it("say how many there are, in thousands too", async () => {
    answers["/api/v1/search"] = { ...nothing, total: 1234 };
    expect(plain(await draw(SearchPage, "", { q: "tecno" }))).toContain("|1,234 products for “tecno”|");
    expect(plain(await draw(CategoryPage, "phones"))).toContain("|1,234 products|");
  });
  it("of a category go by the category, never by the words of an earlier search", async () => {
    await draw(CategoryPage, "phones", { q: "nokia", sort: "price" });
    expect(asked["/api/v1/search"]).toMatchObject({ category: "phones", sort: "price" });
    expect(asked["/api/v1/search"]!.q ?? "").toBe("");
    await draw(SearchPage, "", { q: "nokia" });
    expect(asked["/api/v1/search"]).toMatchObject({ q: "nokia" });
  });

  it("clear the filters and keep the words", async () => {
    expect(from(await draw(SearchPage, "", { q: "tecno", stock: "1" }), "filters-title").split("</form>")[1]).toMatch(/href="\/en\/search\?q=tecno"[^>]*>Clear filters/);
  });
  it("stand on a shop's page in its own words until it has said its hours", async () => {
    const shop = answers["/api/v1/catalog/stores/{slug}"] as object;
    const drawn = async (more: object) => { answers["/api/v1/catalog/stores/{slug}"] = { ...shop, working_hours: "Monday to Friday, by hand", ...more }; return draw(ShopPage, "a"); };
    expect(await drawn({ hours_said: false })).toContain("Monday to Friday, by hand");
    expect(await drawn({ hours_said: true })).not.toContain("Monday to Friday, by hand");
  });
  it("open from a shop's page the version whose price stands there", async () => {
    expect(await draw(ShopPage, "a")).toContain('href="/en/p/tecno?variant=v2"');
  });
});

describe("the groups of the home page", () => {
  const HOME = "/api/v1/search/home";
  const some = (group: string, count: number) => Array.from({ length: count }, (_, n) => ({ ...card, product_id: `${group}${n}`, slug: `${group}-${n}`, name: `${group} ${n}` }));
  const headings = (html: string) => [...html.matchAll(/<h2 id="([^"]+)"/g)].map(([, id]) => id);
  const shown = (html: string) => [...html.matchAll(/<li><a [^>]*href="\/en\/p\/([a-z]+-\d+)"/g)].map(([, slug]) => slug);

  it("show every product of the page on a phone too, in their order, and nothing before them", async () => {
    answers[HOME] = { popular: some("popular", 12), newest: some("new", 12), best_prices: some("best", 12), others: some("other", 24), others_total: 64, on_cards: [] };
    const html = await draw(HomePage);
    expect(shown(html)).toEqual([...some("popular", 12), ...some("new", 12), ...some("best", 12), ...some("other", 24)].map((one) => one.slug));
    expect(html).not.toMatch(/max-md:hidden|rail/);
    expect(headings(html)).toEqual(["popular", "newest", "best-prices", "others", "protection"]);
    // The first thing to be read is the heading of the first products: no banner, no categories.
    expect(plain(html)).toMatch(new RegExp(`^\\|${en.brand.tagline}\\|${en.town.ask.replace("?", "\\?")}\\|${en.home.popular}\\|${en.home.seeAll}\\|popular 0\\|`));
    expect(html).not.toContain("/categories");
  });
  it("are one with all products while there are few, and no heading stands over nothing", async () => {
    answers[HOME] = { popular: [], newest: [], best_prices: [], others: some("one", 11), others_total: 11, on_cards: [] };
    const html = await draw(HomePage);
    expect(headings(html)).toEqual(["others", "protection"]);
    expect(plain(html)).toContain(`|${en.home.all}|one 0|`);
    expect(shown(html)).toHaveLength(11);
    expect(html).not.toContain(en.home.showMore);
    // A row that the API leaves out has no heading either.
    answers[HOME] = { popular: some("popular", 12), newest: some("new", 12), best_prices: [], others: some("other", 24), others_total: 24, on_cards: [] };
    expect(headings(await draw(HomePage))).toEqual(["popular", "newest", "others", "protection"]);
  });
  it('go on with "Show more", each time with 24 more, until all are there', async () => {
    const others = (count: number, total: number) => { answers[HOME] = { popular: some("popular", 12), newest: some("new", 12), best_prices: some("best", 12), others: some("other", count), others_total: total, on_cards: [] }; };
    others(24, 64);
    expect(await draw(HomePage)).toMatch(new RegExp(`href="/en\\?more=1"[^>]*>.*${en.home.showMore}`));
    expect(asked[HOME]).toMatchObject({ others: 24 });
    others(48, 64);
    expect(await draw(HomePage, "", { more: "1" })).toContain('href="/en?more=2"');
    expect(asked[HOME]).toMatchObject({ others: 48 });
    others(64, 64);
    expect(await draw(HomePage, "", { more: "2" })).not.toContain(en.home.showMore);
    // An address that somebody wrote by hand; and at its end the page leads to all products.
    for (const more of ["-3", "x", "1e9"]) { await draw(HomePage, "", { more }); expect(asked[HOME]!.others).toBe(more === "1e9" ? 48 : 24); }
    others(480, 5000);
    expect(await draw(HomePage, "", { more: "9999" })).toMatch(new RegExp(`href="/en/search"[^>]*>${en.home.allProducts}`));
    expect(asked[HOME]).toMatchObject({ others: 480 });
  });
});

describe("the offers of a product", () => {
  const list = 'id="offers"';
  it("stand in a list of their own from two shops on: the only one is not said twice", async () => {
    expect(await draw(ProductPage, "tecno")).toContain(list);
    answers[`${API}/offers`] = { zone_code: null, offers: [offer] };
    const html = await draw(ProductPage, "tecno");
    expect(html).not.toContain(list);
    expect(html.match(/BUY best/g)).toHaveLength(1);
  });
});

describe("the search in one shop (D-193)", () => {
  const inShop = { ...nothing, store_name: "Shop A" };
  it("asks for that shop's goods with the words and the filters, and not for its level", async () => {
    answers["/api/v1/search"] = { ...inShop, query: "tecno", total: 1, results: [card] };
    const html = await draw(ShopSearchPage, "a", { q: "tecno", max: "9000", level: "3", sort: "price" });
    expect(asked["/api/v1/search"]).toMatchObject({ store: "a", q: "tecno", max_price: 900000, sort: "price", min_level: undefined });
    expect(plain(html)).toContain("|1 product for “tecno”|");
    expect(html).toContain('action="/en/s/a/search"');
    expect(html).toContain('href="/en/s/a"');
    expect(html).not.toContain('name="level"');
    expect(html).toContain('name="category"');
    // Another shop may have it.
    expect(html).toMatch(new RegExp(`href="/en/search\\?q=tecno"[^>]*>${en.search.everywhere}`));
  });
  it("says of what it has not that it has not, and of a shop that is not there that there is none", async () => {
    answers["/api/v1/search"] = inShop;
    expect(plain(await draw(ShopSearchPage, "a", { q: "xyz" }))).toContain("|Nothing found for “xyz”.|");
    answers["/api/v1/search"] = () => "store_not_found";
    await expect(draw(ShopSearchPage, "gone")).rejects.toThrow("NEXT_HTTP_ERROR_FALLBACK;404");
  });
  it("is where a shop's page leads that is long, and at whose end it goes on", async () => {
    const OFFERS = "/api/v1/catalog/stores/{slug}/offers";
    const [first] = answers[OFFERS] as object[];
    const many = (count: number) => { answers[OFFERS] = Array.from({ length: count }, (_, n) => ({ ...first, id: `o${n}` })); };
    many(24);
    expect(await draw(ShopPage, "a")).not.toContain("/en/s/a/search");
    many(25);
    expect(await draw(ShopPage, "a")).toContain('action="/en/s/a/search"');
    // 480 of them and one more: the page says that there are others, and where.
    many(481);
    const end = await draw(ShopPage, "a", { more: "19" });
    expect(end).toContain(en.store.searchEnd);
    expect(end).toMatch(new RegExp(`href="/en/s/a/search"[^>]*>${en.store.searchAll}`));
    many(480);
    expect(await draw(ShopPage, "a", { more: "19" })).not.toContain(en.store.searchEnd);
  });
  it("and every search say at the last page that one can turn to that there is more", async () => {
    answers["/api/v1/search"] = { ...nothing, total: 5000, results: [card] };
    expect(await draw(SearchPage, "", { page: "42" })).toContain(en.search.goesOn);
    expect(await draw(SearchPage, "", { page: "41" })).not.toContain(en.search.goesOn);
    answers["/api/v1/search"] = { ...nothing, total: 42 * 24, results: [card] };
    expect(await draw(SearchPage, "", { page: "42" })).not.toContain(en.search.goesOn);
  });
});
