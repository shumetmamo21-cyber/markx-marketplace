// Whoever MarkX can reach in neither way reads it where they wait for news of an order (D-166), and
// the button of an email leads to its order also when they have to sign in first. In a real
// browser: e2e/news-by-email.mjs.
import { NextRequest } from "next/server";
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { components } from "@/lib/api/schema";
import { fill, type Messages } from "@/lib/i18n";
import { SHOP_PLACE_HEADER, shopNext } from "@/lib/shop-next";

vi.mock("server-only", () => ({}));
let headers = new Headers();
let answers: Record<string, unknown> = {};
vi.mock("next/headers", () => ({ headers: async () => headers }));
vi.mock("next/navigation", async (original) => ({
  ...(await original<object>()),
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
vi.mock("@/lib/session", () => ({ getSignedIn: async () => null, getMe: async () => null }));
vi.mock("@/lib/api/server", () => ({ serverApi: async () => ({ GET: async (path: string) => ({ data: answers[path], response: { status: 200 } }) }) }));

import { NoNews } from "./NoNews";
import { BRAND } from "@/lib/brand";

type News = components["schemas"]["NewsOut"];
const both = [["en", en], ["am", am]] as unknown as ["en" | "am", Messages][];
const nobody: News = { by: "none", telegram_refuses: false, only_telegram: false, can_connect_telegram: true, email_to_do: "confirm", bot_link: null, phone_offered: true };
const draw = (news: News | undefined, who: "buyer" | "shop", lang: "en" | "am", t: Messages) => renderToStaticMarkup(createElement(NoNews, { news, who, lang, t })).replaceAll("&amp;", "&").replaceAll("&#x27;", "'");
const buttons = (html: string) => [...html.matchAll(/<a[^>]*href="([^"]+)"[^>]*>([^<]*)</g)].map(([, to, says]) => [to, says]);

describe(`${BRAND} cannot tell you when something happens`, () => {
  it.each(both)("is said to a buyer and to a shop, with both ways out of it (%s)", (lang, t) => {
    for (const who of ["buyer", "shop"] as const) {
      const html = draw(nobody, who, lang, t);
      expect(html).toContain(t.reach.title);
      expect(html).toContain(t.reach[who]);
      expect(html).not.toContain(t.reach.refuses);
      expect(buttons(html)).toEqual([
        [`/${lang}/account?show=security#sign-in-ways`, t.reach.confirmEmail],
        [`/${lang}/account?show=security#telegram`, t.reach.connect],
      ]);
    }
  });

  it.each(both)("offers only what is possible here (%s)", (lang, t) => {
    expect(buttons(draw({ ...nobody, email_to_do: "add", can_connect_telegram: false }, "shop", lang, t))).toEqual([[`/${lang}/account?show=security#sign-in-ways`, t.reach.addEmail]]);
    // Telegram is connected and refuses: the way to the bot.
    const refused = draw({ ...nobody, telegram_refuses: true, can_connect_telegram: false, email_to_do: null, bot_link: "https://t.me/demo_bot" }, "shop", lang, t);
    expect(refused).toContain(t.reach.refuses);
    expect(buttons(refused)).toEqual([["https://t.me/demo_bot", t.reach.openBot]]);
    // A server without both says so all the same, and has no button.
    const none = draw({ ...nobody, email_to_do: null, can_connect_telegram: false }, "buyer", lang, t);
    expect(none).toContain(t.reach.title);
    expect(none).not.toContain(t.reach.choose);
    expect(buttons(none)).toEqual([]);
  });

  it(`is not said to whoever hears of it, or while ${BRAND} does not know`, () => {
    for (const news of [{ ...nobody, by: "telegram" as const }, { ...nobody, by: "phone" as const }, { ...nobody, by: "email" as const }, undefined]) expect(draw(news, "buyer", "en", en as unknown as Messages)).toBe("");
  });
});

describe("the figures of these emails on Operations", () => {
  it.each(both)("say how many could not be sent, and nothing where no email goes out (%s)", async (lang, t) => {
    const { default: Page } = await import("../app/[lang]/admin/(desk)/ops/page");
    const page = async (news_by_email: object | null) => {
      answers = { "/api/v1/admin/ops/status": { open_alerts: [], jobs: [], outbox: [], notices: [], news_by_email }, "/api/v1/admin/ops/alerts": [] };
      return renderToStaticMarkup((await Page({ params: Promise.resolve({ lang }), searchParams: Promise.resolve({}) } as never)) as ReactElement).replaceAll("&#x27;", "'");
    };
    const full = await page({ sent: 117, limit: 120, no_room: 7, new_orders: 3, not_taken: 2 });
    expect(full).toContain(fill(t.admin.newsMailSent, { sent: 117, limit: 120 }));
    expect(full).toContain(fill(t.admin.newsMailNoRoom, { count: 7 }));
    expect(full).toContain(fill(t.admin.newsMailCall, { count: 3 }));
    // Only buyers' news did not go: no shop has to be called for it.
    expect(await page({ sent: 72, limit: 120, no_room: 7, new_orders: 0, not_taken: 2 })).not.toContain(fill(t.admin.newsMailCall, { count: 0 }));
    expect(full).toContain(fill(t.admin.newsMailNotTaken, { count: 2 }));
    expect(await page({ sent: 1, limit: 120, no_room: 0, new_orders: 0, not_taken: 0 })).toContain(t.admin.newsMailNoRoomNone);
    expect(await page(null)).not.toContain(t.admin.newsMailTitle);
  });
});

const SHOP = "0193a7c2-0000-7000-8000-000000000001";
const ORDER = `/am/seller/${SHOP}/orders/0193a7c2-0000-7000-8000-000000000002`;

describe("whoever has to sign in first", () => {
  it.each([ORDER, `/en/seller/${SHOP}`, `/en/seller/${SHOP}/orders?tab=new`])("comes back to %s", (place) => {
    expect(shopNext(place, "en")).toBe(place);
  });

  it.each([
    "/en/seller", "/en/seller/orders", "/en/orders", `/en/seller/${SHOP}/../../cart`, `/en/seller/${SHOP}/%2e%2e/%2e%2e/cart`, `/fr/seller/${SHOP}`, `//evil.example/en/seller/${SHOP}`,
    `https://evil.example/en/seller/${SHOP}`, `/\\evil.example/en/seller/${SHOP}`, "javascript:alert(1)", "", null, undefined,
  ])("goes to the Seller centre for %j", (place) => {
    expect(shopNext(place, "am")).toBe("/am/seller");
  });

  it("is led there by the proxy's own word, whatever the request says", async () => {
    const { proxy } = await import("../proxy");
    const answer = proxy(new NextRequest(`https://markx.example${ORDER}`, { headers: { [SHOP_PLACE_HEADER]: "/en/seller/x" } }));
    headers = new Headers({ [SHOP_PLACE_HEADER]: answer.headers.get(`x-middleware-request-${SHOP_PLACE_HEADER}`)! });
    const { default: Layout } = await import("../app/[lang]/seller/[sellerId]/layout");
    await expect((Layout as unknown as (props: object) => Promise<unknown>)({ children: null, params: Promise.resolve({ lang: "am", sellerId: SHOP }) })).rejects.toThrow(`redirect /am/sign-in?next=${encodeURIComponent(ORDER)}`);
  });
});
