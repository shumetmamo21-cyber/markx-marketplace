// D-150: small things the last report left. A product's name in a sentence says its
// language; the staff's list of proposals hides nothing; MarkX has one name in Amharic and
// says what is sold here.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { BRAND, BRAND_AM } from "@/lib/brand";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<object>()),
  useRouter: () => ({}),
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
vi.mock("@/lib/session", () => ({ shopRefuses: async () => null, getSignInMethods: async () => ({ telegram_app: null }) }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
vi.mock("@/lib/share", async (original) => ({ ...(await original<object>()), publicOrigin: () => "https://markx.example" }));
const asked: { path: string; query: Record<string, unknown> }[] = [];
let answers: (path: string, query: Record<string, unknown>) => unknown = () => undefined;
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string, init?: { params?: { query?: Record<string, unknown> } }) => {
    const query = init?.params?.query ?? {};
    asked.push({ path, query });
    const data = answers(path, query);
    return { data, response: { status: data === undefined ? 404 : 200 } };
  } }),
}));

const NAME = "ነጭ ጀበና";
const page = async (file: string, params: object, query: Record<string, string> = {}) => {
  const Page = ((await import(/* @vite-ignore */ `../app/[lang]/${file}/page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
  return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang: "en", ...params }), searchParams: Promise.resolve(query) })));
};
beforeEach(() => {
  asked.length = 0;
});

describe("a product's name in another language", () => {
  it("is marked inside a sentence, and only there", async () => {
    const { Naming } = await import("./ShopWords");
    const said = (words: string, name: string, at?: string) => renderToStaticMarkup(createElement(Naming, { words, page: "en", at } as Parameters<typeof Naming>[0], name));
    expect(said("Share {name}", NAME)).toBe(`Share <span lang="am">${NAME}</span>`);
    expect(said(en.orders.reorderUnavailable, NAME, "title")).toBe(`<span lang="am">${NAME}</span> is no longer sold by this shop.`);
    expect(said("Share {name}", "Jebena")).toBe("Share Jebena");
    // Words that look like a place for a name are the shop's words, and stay so.
    expect(said("Share {name}", "{name}")).toBe("Share {name}");
  });

  it("is marked in “Order again”, as the API says it", async () => {
    const { named } = await import("./ReorderButton");
    const said = (words: string, title_lang: string | null) => renderToStaticMarkup(named(words, { title: NAME, title_lang }));
    expect(said(en.orders.reorderUnavailable, "am")).toBe(`<span lang="am">${NAME}</span> is no longer sold by this shop.`);
    expect(said(am.orders.reorderPriceChanged, null)).toBe(am.orders.reorderPriceChanged.replace("{title}", `<span>${NAME}</span>`));
  });

  it("is marked on the page for sharing it", async () => {
    answers = (path) => (path.endsWith("/offers") ? { offers: [], lowest_price_santim: null } : { name: NAME, slug: "p-bcdfghj" });
    expect(await page("(shop)/p/[slug]/share", { slug: "p-bcdfghj" })).toMatch(new RegExp(`<h1[^>]*>Share <span lang="am">${NAME}</span></h1>`));
  });

  it("is marked where a shop makes another like it", async () => {
    answers = (path) => (path.endsWith("/listings/{product_id}") ? { product_id: "1", title: NAME, title_en: NAME, title_am: NAME, description_en: "", description_am: "", photos: [], price_santim: 100 } : path === "/api/v1/help" ? undefined : []);
    const html = await page("seller/[sellerId]/listings/new", { sellerId: "2" }, { like: "00000000-0000-4000-8000-000000000001" });
    expect(html).toContain(`Copied from “<span lang="am">${NAME}</span>”`);
  });
});

describe("the products that shops propose", () => {
  const row = (n: number, name = `Fan ${n}`) => ({ id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`, slug: `fan-${n}`, name, status: "pending_review", photo_count: 1, created_at: "2026-12-01T09:00:00Z", proposed_by_seller_id: "s" });

  it("come with the one that waits longest first, and lead on to those that follow", async () => {
    answers = (_, query) => (query.status === "approved" ? [row(900, NAME)] : Array.from({ length: Number(query.limit) }, (_, n) => row(n)));
    const html = await page("admin/(desk)/catalog", {});
    expect(asked[0]!.query).toMatchObject({ status: "pending_review", oldest_first: true, after: undefined });
    expect(html).toContain("Fan 19<");
    expect(html).not.toContain("Fan 20<");
    expect(html).toContain(`href="/en/admin/catalog?after=${row(19).id}"`);
    expect(html).not.toContain(en.admin.catalogFirst);
    // What it may repeat says its language as well, and no shop's own listing is among it.
    expect(html).toContain(`<option value="${row(900).id}" lang="am">${NAME}</option>`);
    expect(asked.filter(({ query }) => query.status === "approved").every(({ query }) => query.shared_only === true)).toBe(true);
  });

  it("have a way back to the first, and the last page leads no further", async () => {
    answers = (_, query) => (query.status === "approved" ? [] : [row(20)]);
    const html = await page("admin/(desk)/catalog", {}, { after: row(19).id });
    expect(asked[0]!.query.after).toBe(row(19).id);
    expect(html).toContain(en.admin.catalogFirst);
    expect(html).not.toContain(en.admin.catalogNext);
    // Decided meanwhile, all of them: the first page again, never "nothing waits".
    answers = () => [];
    await expect(page("admin/(desk)/catalog", {}, { after: row(19).id })).rejects.toThrow(/redirect \/en\/admin\/catalog$/);
  });

  it("may repeat any product of the shared catalogue, however many there are", async () => {
    answers = (_, query) => (query.status !== "approved" ? [row(1)] : query.after ? [row(777)] : Array.from({ length: Number(query.limit) }, (_, n) => row(n + 100)));
    const html = await page("admin/(desk)/catalog", {});
    expect(html.match(/<option value="0000/g)).toHaveLength(201);
    expect(html).toContain("Fan 777");
  });
});

describe("the name, and what is sold", () => {
  const texts = (value: unknown): string[] => (typeof value === "string" ? [value] : Object.values(value as object).flatMap(texts));

  it("is written in one way on the Amharic pages", () => {
    expect(texts(am).filter((words) => words.includes(`${BRAND}`))).toEqual([]);
    expect(texts(am).filter((words) => words.includes(`${BRAND_AM}`)).length).toBeGreaterThan(300);
  });

  it("says in both languages that anything legal is sold here", () => {
    expect(en.meta.description).toMatch(/anything legal/i);
    expect(am.meta.description).toContain("ማንኛውም ሕጋዊ ዕቃ");
    for (const words of [en.meta.description, am.meta.description]) {
      expect(words).not.toMatch(/phone|electronic|ስልክ|ኤሌክትሮኒክስ/i);
      expect(words.length).toBeLessThanOrEqual(200); // a card has room for no more
    }
  });
});
