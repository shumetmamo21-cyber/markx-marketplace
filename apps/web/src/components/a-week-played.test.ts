// D-207: what the last check found when it played a real week with all parts together.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fill, type Messages } from "@/lib/i18n";
import { formatPrice } from "@/lib/price";
import type { Places } from "@/lib/places";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { PlaceList } from "./PlaceFinder";
import { PassOnList } from "./seller/PassOnList";

const ID = "0193a7c2-0000-7000-8000-000000000001";
const LANGS = [["en", en], ["am", am]] as unknown as ["en" | "am", Messages][];
let order: object = {};
let answers: Record<string, unknown> = {};
vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}) }));
vi.mock("@/lib/session", () => ({ getMe: async () => ({ id: ID, sellers: [{ seller_id: ID, status: "active", capabilities: ["handle_orders"] }] }), shopRefuses: () => false, getInsideTelegram: async () => ({ bot: "a_bot" }) }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => {
    const data = /\/orders\/\{(order_id|seller_order_id)\}$/.test(path) ? order : answers[path];
    return { data, response: { status: data === undefined ? 404 : 200 } };
  } }),
}));

describe("where a buyer in Addis Ababa says the own place", () => {
  const region = (code: string, name_en: string) => ({ code, name_en, name_am: name_en });
  const place = (zone: string, of: string, is_other: boolean) => ({ zone, area_id: ID, region: of, name_en: zone, name_am: zone, others: "", in_en: null, in_am: null, is_other });
  const list = (...more: object[]) => ({ regions: [region("addis_ababa", "Addis Ababa"), region("oromia", "Oromia")], places: [place("other_addis_ababa", "addis_ababa", true), place("other_oromia", "oromia", true), ...more] }) as Places;
  const shown = (t: Messages, lang: "en" | "am", first: Places) => renderToStaticMarkup(createElement(PlaceList, { lang, t, typed: "Kality", first, other: true }));
  it("types its name as long as no neighbourhood is on the list, and takes the nearest once there are some", () => {
    for (const [lang, t] of LANGS) {
      const before = shown(t, lang, list());
      expect(before).toContain(">Addis Ababa</option>");
      expect(before).not.toContain(t.town.nearest);
      const after = shown(t, lang, list(place("bole", "addis_ababa", false)));
      expect(after).not.toContain(">Addis Ababa</option>");
      expect(after).toContain(t.town.nearest);
      for (const html of [before, after]) expect(html).toContain(">Oromia</option>");
    }
  });
});

describe("the price list for Telegram", () => {
  it("says that what is digital stands only in the other one", () => {
    for (const [, t] of LANGS) {
      const words = { ...t, share: t.share.telegram, priceListCopy: "", priceListCopied: "", priceListCopyFailed: "" };
      const html = (noDigital: boolean) => renderToStaticMarkup(createElement(PassOnList, { text: "a", forTelegram: "b", noDigital, chat: null, t: words }));
      expect(html(true)).toContain(t.telegramApp.copyNoDigital);
      expect(html(false)).not.toContain(t.telegramApp.copyNoDigital);
    }
  });
});

describe("the fee that a shop reads before it accepts an order", () => {
  const FEES = { fee_rate_bps: 300, fee_cap_santim: 150_000 };
  const page = async (lang: string) => {
    const Page = (await import("../app/[lang]/seller/[sellerId]/orders/[orderId]/page")).default as unknown as (props: object) => Promise<ReactElement>;
    return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang, sellerId: ID, orderId: ID }), searchParams: Promise.resolve({}) })));
  };
  const placed = (items: number, more: object) => ({ id: ID, order_code: "MX-A", status: "placed", placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method: "seller_rider", delivery_area: {}, total_santim: items + 15_000, items_total_santim: items, delivery_fee_santim: 15_000, items: [], events: [], buyer: null, problem: null, closed_reason: null, has_gate_photo: false, shipment: {}, ...FEES, ...more });
  beforeEach(() => void vi.stubGlobal("location", { hash: "", search: "" }));
  it("is never called a share of the goods where it is the most for one order", async () => {
    for (const [lang, t] of LANGS) {
      const plain = (words: string) => words.replaceAll("'", "&#x27;");
      order = placed(6_000_000, { estimated_fee_santim: 150_000 });
      let html = await page(lang);
      expect(html).toContain(plain(fill(t.seller.feeMostBeforeAccept, { amount: formatPrice(150_000, lang), payout: formatPrice(6_015_000 - 150_000, lang) })));
      expect(html).not.toContain("3%");
      order = placed(6_000_000, { estimated_fee_santim: 0, fee_free_until: "2027-04-01T21:00:00Z", fee_after_free_santim: 150_000 });
      html = await page(lang);
      expect(html).toContain(formatPrice(150_000, lang));
      expect(html).not.toContain("3%");
      // Below it, it is one, and says so.
      order = placed(100_000, { estimated_fee_santim: 3_000 });
      expect(await page(lang)).toContain("3%");
    }
  });
});

describe("a link that is shared in Telegram", () => {
  const STORE = { slug: "a-shop", name: "A shop", verification_level: 2 };
  const shared = async (file: "s" | "p") => {
    const Page = ((await import(/* @vite-ignore */ `../app/[lang]/(shop)/${file}/[slug]/share/page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
    const html = renderToStaticMarkup(await Page({ params: Promise.resolve({ lang: "en", slug: "a-shop" }), searchParams: Promise.resolve({}) }));
    return decodeURIComponent(/https:\/\/t\.me\/share\/url\?url=([^&"]+)/.exec(html)![1]!);
  };
  it("leads to the site where everything is digital, which nobody can buy inside Telegram", async () => {
    answers = { "/api/v1/catalog/stores/{slug}": { ...STORE, only_digital: false } };
    expect(await shared("s")).toBe("https://t.me/a_bot?startapp=en_s_a-shop");
    answers = { "/api/v1/catalog/stores/{slug}": { ...STORE, only_digital: true } };
    expect(await shared("s")).toBe("http://localhost:3000/en/s/a-shop");
    const product = (digital_delivery: string | null, only_on_the_site = false) => ({ "/api/v1/catalog/products/{slug}": { slug: "a-shop", name: "A thing" }, "/api/v1/catalog/products/{slug}/offers": { offers: only_on_the_site ? [] : [{ store_slug: "a", digital_delivery }], only_on_the_site, lowest_price_santim: 100 } });
    answers = product(null);
    expect(await shared("p")).toBe("https://t.me/a_bot?startapp=en_p_a-shop");
    for (const digital of [product("key"), product(null, true)]) {
      answers = digital;
      expect(await shared("p")).toBe("http://localhost:3000/en/p/a-shop");
    }
  });
});
