// A product in several sizes (D-209), drawn without a browser from answers of the API that stand here: no page
// chooses a size for a buyer, and every price is that of the size it stands for.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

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

import ProductPage from "../app/[lang]/(shop)/p/[slug]/page";
import ShopPage from "../app/[lang]/(shop)/s/[slug]/page";

type Page = (props: never) => Promise<ReactElement>;
const draw = async (page: unknown, slug = "", query: Record<string, string> = {}) =>
  renderToStaticMarkup(await (page as Page)({ params: Promise.resolve({ lang: "en", slug }), searchParams: Promise.resolve(query) } as never)).replaceAll("&amp;", "&").replaceAll("&#x27;", "'");
const plain = (html: string) => html.replace(/<[^>]+>/g, "|").replace(/(\|\s*)+/g, "|");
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

describe("a product in several sizes, on the pages that lead to it and on its own (D-209)", () => {
  const sized = { product_slug: "shoes", product_name: "Shoes", variant_label: "", comes_in: "40, 41", prices_differ: true, thumb_url: null };
  const product = () => {
    answers[API] = { ...(answers[API] as object), slug: "shoes", name: "Shoes", differs_in: ["Size"], variants: [{ id: "v40", label: "Size 40", words: ["40"], colour: null, is_active: true }, { id: "v41", label: "Size 41", words: ["41"], colour: null, is_active: true }] };
    answers[`${API}/offers`] = { zone_code: "bole", zone_name_en: "Bole", zone_name_am: "x", offer_count: 1, offers: [{ ...offer, id: "o40", variant_id: "v40" }, { ...offer, id: "o41", variant_id: "v41", price_santim: 2000000, total_santim: 2015000, is_default: false }] };
  };

  it("has a card on the shop's page whose link chooses no size, with “from” where some cost more", async () => {
    answers["/api/v1/catalog/stores/{slug}/offers"] = [{ ...offer, variant_id: "v40", ...sized }];
    const html = await draw(ShopPage, "a");
    expect(html).toContain('href="/en/p/shoes"');
    expect(plain(html)).toContain("|from ETB 10,000|");
    // One that has a version of its own goes on leading to it.
    answers["/api/v1/catalog/stores/{slug}/offers"] = [{ ...offer, product_slug: "tecno", product_name: "Tecno", variant_label: "128 GB", thumb_url: null }];
    const one = await draw(ShopPage, "a");
    expect(one).toContain('href="/en/p/tecno?variant=v2"');
    expect(plain(one)).toContain("|ETB 10,000|");
  });

  it("chooses nothing for the buyer, and no link of the page does, before they have", async () => {
    product();
    const html = await draw(ProductPage, "shoes");
    expect(html).toContain("BUY null");
    expect(html).not.toContain("BUY o40");
    const next = decodeURIComponent(/deliver-to\?next=([^"]*)"/.exec(html)![1]!);
    expect(next).toMatch(/^\/en\/p\/shoes(#delivery)?$/);
    expect(html).not.toContain("variant=");
    // One that the address names stays named.
    const named = await draw(ProductPage, "shoes", { variant: "v41" });
    expect(named).toContain("BUY o41");
    expect(decodeURIComponent(/deliver-to\?next=([^"]*)"/.exec(named)![1]!)).toMatch(/^\/en\/p\/shoes\?variant=v41/);
  });

  it("says what the chosen one costs at the door, and “from” before one is chosen", async () => {
    product();
    const total = async (query: Record<string, string>) => plain(from(await draw(ProductPage, "shoes", query), "delivery")).slice(0, 260);
    expect(await total({ variant: "v41" })).toContain("ETB 20,150");
    expect(await total({ variant: "v40" })).toContain("ETB 10,150");
    expect(await total({})).toContain("from ETB 10,150");
  });
});
