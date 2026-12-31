// D-124: every page names itself, for the browser's tab, its history and for
// whoever hears the page read. A name that is not known leaves the site's own.
import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { Metadata } from "next";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { BRAND } from "@/lib/brand";

vi.mock("server-only", () => ({}));
let answers: Record<string, unknown> = {};
/** MarkX does not answer: every call fails, as `fetch` does. */
let away = false;
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => {
    if (away) throw new TypeError("fetch failed");
    return path in answers ? { data: answers[path], response: { status: 200 } } : { error: { error: { code: "unknown" } }, response: { status: 404 } };
  } }),
}));

const APP = new URL("../app/%5Blang%5D/", import.meta.url);
const under = (folder: URL): URL[] => readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
  const at = new URL(encodeURIComponent(entry.name) + (entry.isDirectory() ? "/" : ""), folder);
  return entry.isDirectory() ? under(at) : entry.name === "page.tsx" ? [at] : [];
});
/** Every page of a visitor, a buyer and a shop, by its place in the app. The
 * home page has the site's own name, and an unknown address its own page. */
const PAGES = ["(shop)", "seller"]
  .flatMap((area) => under(new URL(`${encodeURIComponent(area)}/`, APP)))
  .map((file) => fileURLToPath(file))
  .map((file) => [file.slice(fileURLToPath(APP).length).replace(/\/?page\.tsx$/, ""), file] as const)
  .filter(([place]) => place !== "(shop)" && !place.includes("[...missing]"));

const QUERY = { expires: "1", signature: "s".repeat(20) };
async function says(place: string, lang: "en" | "am" = "en", query: Record<string, string> = QUERY): Promise<Metadata> {
  const file = PAGES.find(([one]) => one === place)?.[1];
  const page = (await import(/* @vite-ignore */ file!)) as { generateMetadata: (props: object) => Promise<Metadata> };
  return page.generateMetadata({ params: Promise.resolve({ lang, slug: "one", kind: "privacy", id: "1", sellerId: "2", orderId: "3", productId: "4", billId: "5" }), searchParams: Promise.resolve(query) });
}

beforeEach(() => {
  away = false;
  answers = {
    "/api/v1/catalog/products/{slug}": { name: "Galaxy A16", description: "" },
    "/api/v1/catalog/categories/{slug}": { name: "Phones" },
    "/api/v1/rules/{kind}": { kind: "privacy", version: 1, holds_from: "2027-01-04", published_at: "2027-01-01T08:00:00Z", holds: true, state: "holds", body: "", versions: [] },
    "/api/v1/catalog/stores/{slug}": { name: "Hana Phones" },
    "/api/v1/me/orders/{order_id}": { code: "MX-BUYER" },
    "/api/v1/track/{order_id}": { code: "MX-GUEST" },
    "/api/v1/seller/{seller_id}/orders/{seller_order_id}": { order_code: "MX-SHOP" },
  };
});

describe("a page's name", () => {
  it("is its own on every page, in the page's language", async () => {
    expect(PAGES.length).toBeGreaterThan(38);
    for (const [place] of PAGES) {
      for (const [lang, t] of [["en", en], ["am", am]] as const) {
        const { title } = await says(place, lang);
        expect(title, `${place} ${lang}`).toMatch(/^[^{}]{2,}$/);
        expect(title, `${place} ${lang}`).not.toBe(t.meta.title);
      }
    }
  }, 30_000);

  it("tells the Seller centre's orders and reviews from the person's own", async () => {
    expect((await says("(shop)/orders")).title).toBe(en.orders.title);
    for (const [place] of PAGES.filter(([one]) => one.startsWith("seller/[sellerId]/"))) {
      const { title } = await says(place);
      expect(title, place).toMatch(new RegExp(` · ${en.seller.title}$`));
      expect(title, place).not.toBe(`undefined · ${en.seller.title}`);
    }
    expect((await says("seller/[sellerId]")).title).toBe(en.seller.title);
  });

  it("is an order's code on the pages of one order, and the part's name on those of the account", async () => {
    expect((await says("(shop)/orders/[id]")).title).toBe("Order MX-BUYER");
    expect((await says("(shop)/track/[id]")).title).toBe("Order MX-GUEST");
    expect((await says("seller/[sellerId]/orders/[orderId]")).title).toBe(`Order MX-SHOP · ${en.seller.title}`);
    expect((await says("(shop)/account", "en", { show: "addresses" })).title).toBe(en.account.addressesTitle);
    expect((await says("(shop)/account", "en", { show: "security" })).title).toBe(en.account.signInAndSecurity);
    expect((await says("(shop)/account", "en", {})).title).toBe(en.account.title);
  });

  it("is left to the site where it is not known: an empty one would take the site's away too", async () => {
    answers = {};
    for (const place of ["(shop)/orders/[id]", "(shop)/track/[id]", "(shop)/s/[slug]", "seller/[sellerId]/orders/[orderId]"]) expect(await says(place), place).not.toHaveProperty("title");
    expect(await says("(shop)/track/[id]", "en", {})).not.toHaveProperty("title");
  });
});

describe(`a page's name when ${BRAND} does not answer`, () => {
  it("is the site's own where it had to be read, and the page's own everywhere else: the page that says so in its place has a name", async () => {
    away = true;
    const read = [];
    for (const [place] of PAGES) {
      const said = await says(place);
      if (!("title" in said)) read.push(place);
      else expect(said.title, place).toMatch(/^[^{}]{2,}$/);
    }
    expect(read.sort()).toEqual(["(shop)/c/[slug]", "(shop)/orders/[id]", "(shop)/p/[slug]", "(shop)/rules/[kind]", "(shop)/s/[slug]", "(shop)/s/[slug]/search", "(shop)/track/[id]", "seller/[sellerId]/orders/[orderId]"]);
    // What is not there is something else: Next.js has a page for that.
    [away, answers] = [false, {}];
    for (const place of ["(shop)/p/[slug]", "(shop)/c/[slug]", "(shop)/rules/[kind]"]) await expect(says(place), place).rejects.toThrow("NEXT_HTTP_ERROR_FALLBACK;404");
  }, 30_000);
});

describe("what a page tells others", () => {
  it("is nothing at all of an order behind a link: whoever has its address has the order (D-048)", async () => {
    const nobody = { robots: { index: false, follow: false }, referrer: "no-referrer" };
    expect(await says("(shop)/track/[id]")).toMatchObject(nobody);
    expect(await says("(shop)/track/[id]", "en", {})).toMatchObject(nobody);
    answers = {};
    expect(await says("(shop)/track/[id]")).toMatchObject(nobody);
  });

  it("is that a person's own pages and a shop's are nothing for search engines", async () => {
    const own = PAGES.filter(([place]) => /^seller|\/(account|cart|checkout|confirm-email|forgot-password|orders|register|reset-password|reviews|sign-in|track)\b|share$/.test(place));
    expect(own.length).toBeGreaterThan(30);
    for (const [place] of own) expect((await says(place)).robots, place).toMatchObject({ index: false });
  });
});
