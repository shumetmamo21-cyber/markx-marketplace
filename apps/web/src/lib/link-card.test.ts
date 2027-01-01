// D-141: what a chat shows for a link that somebody sends, and what search engines are
// told. A page that everybody may open has a card with a picture and no price; a page
// about a person, an order, a team or the staff says "MarkX" and nothing else.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { Metadata } from "next";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { firstWords, searchEnginesMayList } from "./link-card";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Wordmark } from "@/components/Wordmark";
import { BRAND, SIGN } from "@/lib/brand";

vi.mock("server-only", () => ({}));
let answers: Record<string, unknown> = {};
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => (path in answers ? { data: answers[path], response: { status: 200 } } : { error: { error: { code: "unknown" } }, response: { status: 404 } }) }),
}));

// Two photos sent in the same second: the beginning of their ids is the same.
const PHOTOS = ["01a2a5cb-1f00-7abc-8def-9c1d2e3f4a5b", "01a2a5cb-1f00-7abd-8def-0a1b2c3d4e5f"];
const APP = new URL("../app/%5Blang%5D/", import.meta.url);
const under = (folder: URL): URL[] => readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
  const at = new URL(encodeURIComponent(entry.name) + (entry.isDirectory() ? "/" : ""), folder);
  return entry.isDirectory() ? under(at) : entry.name === "page.tsx" ? [at] : [];
});
const PAGES = under(APP).map((file) => fileURLToPath(file)).map((file) => [file.slice(fileURLToPath(APP).length).replace(/\/?page\.tsx$/, ""), file] as const).filter(([place]) => !place.includes("[...missing]"));
/** Everybody may open these, and a link to them says what they are. */
const PUBLIC = ["(shop)/ask", "(shop)/banned-items", "(shop)/c/[slug]", "(shop)/categories", "(shop)/help", "(shop)/p/[slug]", "(shop)/rules/[kind]", "(shop)/s/[slug]", "(shop)/s/[slug]/search", "(shop)/search", "(shop)/selling"];
/** The head Next.js reads for a page: its own, or its layout's. */
async function head(place: string, lang: "en" | "am" = "en"): Promise<Metadata> {
  const props = { params: Promise.resolve({ lang, slug: "one", kind: "privacy", id: "1", sellerId: "2", orderId: "3", productId: "4", billId: "5" }), searchParams: Promise.resolve({ expires: "1", signature: "s".repeat(20) }) };
  const parts = [PAGES.find(([one]) => one === place)![1]];
  if (place.startsWith("admin/(desk)")) parts.unshift(fileURLToPath(new URL("admin/(desk)/layout.tsx", APP)));
  let all: Metadata = {};
  for (const part of parts) {
    const page = (await import(/* @vite-ignore */ part)) as { metadata?: Metadata; generateMetadata?: (props: object) => Promise<Metadata> };
    all = { ...all, ...page.metadata, ...(page.generateMetadata ? await page.generateMetadata(props) : {}) };
  }
  return all;
}
const layout = async (lang: "en" | "am") => ((await import("../app/[lang]/layout")) as unknown as { generateMetadata: (props: object) => Promise<Metadata> }).generateMetadata({ params: Promise.resolve({ lang }) });

beforeEach(() => {
  vi.stubEnv("MARKX_PUBLIC_ORIGIN", "https://markx.example");
  answers = {
    "/api/v1/catalog/products/{slug}": { name: "Galaxy A16", slug: "galaxy-a16", description: "128 GB." },
    "/api/v1/catalog/products/{slug}/images": { on_a_card: true, catalogue: [{ id: PHOTOS[0], main_url: "/m.webp", thumb_url: "/t.webp" }] },
    "/api/v1/catalog/categories/{slug}": { name: "Phones", slug: "phones" },
    "/api/v1/rules/{kind}": { kind: "privacy", version: 1, holds_from: "2027-01-04", published_at: "2027-01-01T08:00:00Z", holds: true, state: "holds", body: "", versions: [] },
    "/api/v1/catalog/stores/{slug}": { name: "Hana Phones", slug: "hana-phones", description: "", logo_url: "https://media.example/stores/x/logo-abc-256.webp" },
    "/api/v1/me/orders/{order_id}": { code: "MX-BUYER" },
    "/api/v1/track/{order_id}": { code: "MX-GUEST" },
    "/api/v1/seller/{seller_id}/orders/{seller_order_id}": { order_code: "MX-SHOP" },
    "/api/v1/catalog/public-pages": { products: ["galaxy-a16"], stores: ["hana-phones"], categories: ["phones"], files: 1 },
  };
});
afterEach(() => vi.unstubAllEnvs());

describe("the card of a link", () => {
  it("shows a product's and a shop's own picture and name, in the language of the link, and no price", async () => {
    for (const lang of ["en", "am"] as const) {
      const product = (await head("(shop)/p/[slug]", lang)).openGraph as Record<string, unknown>;
      expect(product).toMatchObject({ title: "Galaxy A16", description: "128 GB.", url: `/${lang}/p/galaxy-a16`, locale: lang === "am" ? "am_ET" : "en_US" });
      expect(product.images).toEqual([{ url: "/api/v1/cards/products/galaxy-a16.jpg?v=9c1d2e3f4a5b", width: 1200, height: 630 }]);
      expect(JSON.stringify(product)).not.toMatch(/ETB|ብር|price/i);
      const shop = (await head("(shop)/s/[slug]", lang)).openGraph as Record<string, unknown>;
      expect(shop).toMatchObject({ title: "Hana Phones", url: `/${lang}/s/hana-phones`, description: (lang === "am" ? am : en).meta.description });
      expect(shop.images).toEqual([{ url: "/api/v1/cards/stores/hana-phones.jpg?v=plestoresxlogoabc256webp", width: 1200, height: 630 }]);
    }
  });

  it("has another address for another photo, and only the first words", async () => {
    const card = async () => (await head("(shop)/p/[slug]")).openGraph as { images: { url: string }[]; description: string };
    const before = (await card()).images[0]!.url;
    answers["/api/v1/catalog/products/{slug}/images"] = { on_a_card: true, catalogue: [{ id: PHOTOS[1], main_url: "/m.webp", thumb_url: "/t.webp" }] };
    expect((await card()).images[0]!.url).not.toBe(before);
    answers["/api/v1/catalog/products/{slug}"] = { name: "Galaxy A16", slug: "galaxy-a16", description: "A phone\n with  words. ".repeat(250) };
    const { description } = await card();
    expect(description.length).toBeLessThanOrEqual(201);
    expect(description).toMatch(/^A phone with words\. A phone .*[^ ]…$/);
    expect(firstWords("ስ".repeat(400))).toBe(`${"ስ".repeat(200)}…`);
    expect(firstWords(" \n ")).toBeUndefined();
  });

  it(`has no photo of a product that is off sale: the page names ${BRAND}'s own picture`, async () => {
    const images = answers["/api/v1/catalog/products/{slug}/images"] as object;
    answers["/api/v1/catalog/products/{slug}/images"] = { ...images, on_a_card: false };
    expect((await head("(shop)/p/[slug]")).openGraph?.images).toEqual([{ url: "/card.png", width: 1200, height: 630 }]);
  });

  it("does not repeat what somebody looks for", async () => {
    const props = { params: Promise.resolve({ lang: "en" }), searchParams: Promise.resolve({ q: "a private wish" }) };
    const { openGraph } = await ((await import("../app/[lang]/(shop)/search/page")) as unknown as { generateMetadata: (props: object) => Promise<Metadata> }).generateMetadata(props);
    expect(JSON.stringify(openGraph)).not.toContain("private");
  });

  it(`is ${BRAND}'s own picture on every other public page, and where there is no photo`, async () => {
    answers["/api/v1/catalog/products/{slug}/images"] = { catalogue: [] };
    answers["/api/v1/catalog/stores/{slug}"] = { name: "Hana Phones", slug: "hana-phones", description: "", logo_url: null };
    const own = [{ url: "/card.png", width: 1200, height: 630 }];
    for (const place of PUBLIC) {
      const { openGraph, alternates } = await head(place);
      expect(openGraph?.images, place).toEqual(own);
      expect(Object.keys(alternates?.languages ?? {}), place).toEqual(["am", "en"]);
    }
    for (const [lang, t] of [["en", en], ["am", am]] as const) {
      const home = await layout(lang);
      expect(home.openGraph).toMatchObject({ title: t.meta.title, images: own, url: `/${lang}` });
      expect(String(home.metadataBase)).toBe("https://markx.example/");
    }
    expect(existsSync(new URL("../../public/card.png", import.meta.url))).toBe(true);
  });

  it(`says only ${BRAND} for everything about a person, an order, a team or the staff`, async () => {
    const closed = PAGES.filter(([place]) => place !== "(shop)" && !PUBLIC.includes(place));
    expect(closed.length).toBeGreaterThan(60);
    for (const [place] of closed) {
      const { openGraph, twitter, description, alternates } = await head(place);
      expect(openGraph, place).toEqual({ title: `${BRAND}`, ...(place === "(shop)/track/[id]" ? { images: ["/card.png"] } : {}) });
      expect([description, alternates, twitter], place).toEqual([null, null, null]);
    }
  }, 30_000);
});

describe("search engines", () => {
  it("are asked on every page not to list the site, until one setting lets them", async () => {
    const { proxy } = await import("../proxy");
    const tag = (path: string) => proxy(new NextRequest(`https://markx.example${path}`)).headers.get("X-Robots-Tag");
    for (const path of ["/en", "/am/p/galaxy-a16", "/", "/en/no-such-page"]) {
      expect(tag(path), path).toBe("noindex, nofollow");
      vi.stubEnv("MARKX_SEARCH_ENGINES", "allow");
      expect(tag(path), path).toBeNull();
      vi.stubEnv("MARKX_SEARCH_ENGINES", "Yes");
      expect(tag(path), path).toBe("noindex, nofollow");
    }
  });

  it("and only at a domain of its own, never at the address made of the server's number (D-197)", () => {
    const may = (origin: string) => searchEnginesMayList({ MARKX_SEARCH_ENGINES: "allow", MARKX_PUBLIC_ORIGIN: origin, NODE_ENV: "production" });
    for (const origin of ["https://abuvo.com", "https://abuvo.shop", "https://abuvo-telisk.com.et"]) expect(may(origin), origin).toBe(true);
    for (const origin of ["https://35-234-81-91.sslip.io", "https://35-234-81-91.nip.io", "https://35.234.81.91", "https://rehearsal.invalid", "https://host.test", "https://server", "", "nonsense"]) expect(may(origin), origin).toBe(false);
    // The API has the same list (`markx/core/addresses.py`), and so has the script that moves the site.
    const numbered = [...readFileSync(new URL("../../../api/markx/core/addresses.py", import.meta.url), "utf8").match(/NUMBERED = \((.*)\)/)![1]!.matchAll(/"([^"]+)"/g)].map((found) => found[1]!);
    expect(numbered.length).toBeGreaterThan(4);
    for (const end of numbered) expect(may(`https://abuvo${end}`), end).toBe(false);
  });
  it("and chats are kept out of nothing by robots.txt; the list of pages is named once they may be listed", async () => {
    const robots = (await import("../app/robots")).default;
    expect(robots()).toEqual({ rules: { userAgent: "*", allow: "/" } });
    vi.stubEnv("MARKX_SEARCH_ENGINES", "allow");
    expect(robots()).toEqual({ rules: { userAgent: "*", allow: "/" }, sitemap: "https://markx.example/sitemap.xml" });
  });

  it("find every public page in both languages, and no other", async () => {
    const { GET } = await import("../app/sitemap.xml/route");
    const { PUBLIC_PAGES } = await import("./sitemap");
    const file = await (await GET()).text();
    expect(file.startsWith('<?xml version="1.0" encoding="UTF-8"?>\n<urlset ')).toBe(true);
    const urls = [...file.matchAll(/<loc>([^<]+)<\/loc>/g)].map(([, url]) => url);
    // Each says where its other language stands.
    expect(file.match(/<xhtml:link rel="alternate" hreflang="(am|en)" href="https:\/\/markx\.example\/(am|en)/g)?.length).toBe(36);
    for (const path of ["", "/categories", "/selling", "/help", "/ask", "/banned-items", "/c/phones", "/s/hana-phones", "/p/galaxy-a16"]) {
      for (const lang of ["am", "en"]) expect(urls).toContain(`https://markx.example/${lang}${path}`);
    }
    expect(urls.length).toBe(18);
    // When the list cannot be read there is none: a short one would say the rest is gone.
    delete answers["/api/v1/catalog/public-pages"];
    await expect(GET()).rejects.toThrow();
    // Each of them has a card; the search is no page of its own.
    expect(PUBLIC_PAGES.filter(Boolean).map((path) => `(shop)${path}`).sort()).toEqual(PUBLIC.filter((place) => !place.includes("[") && place !== "(shop)/search"));
  });
});

describe("the list of all public pages, where one file is not enough (D-193)", () => {
  const LIST = "/api/v1/catalog/public-pages";
  const file = async (name: string) => (await import("../app/sitemaps/[file]/route")).GET(new Request("https://markx.example"), { params: Promise.resolve({ file: name }) });
  it("is a list of files, each of them with its pages, and the first with those that are no product and no shop", async () => {
    answers[LIST] = { products: ["galaxy-a16"], stores: ["hana-phones"], categories: [], files: 3 };
    const { GET } = await import("../app/sitemap.xml/route");
    const list = await (await GET()).text();
    expect(list).toContain("<sitemapindex ");
    expect([...list.matchAll(/<loc>([^<]+)<\/loc>/g)].map(([, url]) => url)).toEqual([1, 2, 3].map((one) => `https://markx.example/sitemaps/${one}.xml`));
    const [first, second] = [await (await file("1.xml")).text(), await (await file("2.xml")).text()];
    expect(first).toContain("<loc>https://markx.example/en/help</loc>");
    expect(second).not.toContain("/en/help<");
    expect(second).toContain("<loc>https://markx.example/am/p/galaxy-a16</loc>");
    for (const name of ["4.xml", "0.xml", "x.xml", "2", "../1.xml"]) expect((await file(name)).status, name).toBe(404);
    // One that cannot be read is an error and no empty file.
    delete answers[LIST];
    await expect(file("2.xml")).rejects.toThrow();
  });
});

describe(`${BRAND}'s icon`, () => {
  it("is there in every measure the browser and the home screen ask for, in the site's green", async () => {
    const manifest = await (await import("../app/manifest")).default();
    // In a window of its own, from its first page, for every page of the site (D-203 changes P-141-4).
    expect(manifest).toMatchObject({ name: `${BRAND}`, display: "standalone", start_url: "/", scope: "/", id: "/", theme_color: "#11694e" });
    for (const { src, sizes } of manifest.icons!) {
      const png = readFileSync(new URL(`../../public${src}`, import.meta.url));
      expect(`${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`, src).toBe(sizes);
    }
    const drawn = readFileSync(new URL("../app/icon.svg", import.meta.url), "utf8");
    expect(drawn).toContain("#11694e");
    // The sign that stands beside the name (D-196): the tick alone, until there is a logo.
    const name = renderToStaticMarkup(createElement(Wordmark, { label: "" }));
    expect(SIGN.length).toBeGreaterThan(0);
    for (const { d } of SIGN) for (const one of [drawn, name]) expect(one).toContain(`d="${d}"`);
    // Browsers and phones ask for these two by themselves; no page names them.
    for (const file of ["favicon.ico", "apple-touch-icon.png"]) expect(existsSync(new URL(`../../public/${file}`, import.meta.url)), file).toBe(true);
  });
});
