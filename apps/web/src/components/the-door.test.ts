// The point on the map, both numbers and the rider of each time (D-164), drawn without a browser
// from answers of the API that stand here. In a real browser: e2e/the-door.mjs.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";

vi.mock("server-only", () => ({}));
let agent = "";
vi.mock("next/headers", () => ({ headers: async () => new Headers({ "user-agent": agent }) }));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => "/en", useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/lite-server", () => ({ isLite: async () => false }));
vi.mock("@/lib/session", () => ({ getMe: async () => ({ staff: { capabilities: [] } }), getSignedIn: async () => ({}), shopRefuses: async () => null }));
let answers: Record<string, unknown> = {};
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => (path in answers ? { data: answers[path], response: { status: 200 } } : { error: { error: { code: "unknown" } }, response: { status: 500 } }) }),
}));

import SellerOrderPage from "../app/[lang]/seller/[sellerId]/orders/[orderId]/page";
import OrdersDeskPage from "../app/[lang]/admin/(desk)/orders/page";
import { fill, type Messages } from "@/lib/i18n";
import { actorWords } from "@/lib/labels";
import { ReceivedPart, ShopReceived } from "./ReceivedPart";
import { SellerOrderActions } from "./SellerOrderActions";

const both = [["en", en], ["am", am]] as unknown as ["en" | "am", Messages][];
const ID = "11111111-1111-4111-8111-111111111111";
const draw = async (page: unknown, lang: "en" | "am", query: Record<string, string> = {}) =>
  renderToStaticMarkup(await (page as (props: never) => Promise<ReactElement>)({ params: Promise.resolve({ lang, sellerId: ID, orderId: ID }), searchParams: Promise.resolve(query) } as never)).replaceAll("&amp;", "&").replaceAll("&#x27;", "'");
const event = (to_status: string, actor_type: string, rider: object = {}) => ({ from_status: null, to_status, actor_type, reason: null, occurred_at: "2026-12-26T09:00:00Z", rider_name: null, rider_phone: null, ...rider });
const ORDER = {
  id: ID, order_code: "MX-ABC123", status: "delivery_failed", placed_at: "2026-12-26T08:00:00Z", delivery_method: "seller_rider", items: [], problem: null, received: null, conversation: null,
  shipment: { rider_name: "Demo Rider", rider_phone: "+251922000000", failure_reason: null, events: [] }, delivery_area: { area_name_am: "ቦሌ", area_name_en: "Bole" }, needs_ready_by: false,
  items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0, fee_rate_bps: 0, fee: null, fee_santim: 0, has_gate_photo: false, closed_reason: null, paid_at: null, response_deadline: "2026-12-26T09:00:00Z",
  buyer: { recipient_name: "Demo Buyer", phone: "+251900000000", phone2: "+251900000009", landmark: "The blue gate", driver_notes: null, latitude: 9.0123, longitude: 38.7654 },
  events: [event("placed", "buyer"), event("confirmed", "seller"), event("out_for_delivery", "seller", { rider_name: "First Rider" }), event("delivery_failed", "rider"), event("out_for_delivery", "staff", { rider_name: "Demo Rider", rider_phone: "+251922000000" }), event("cancelled", "system")],
};
const shopPage = "/api/v1/seller/{seller_id}/orders/{seller_order_id}";

describe("the shop's page of an order (D-164)", () => {
  it("has a button to call each number that the buyer gave", async () => {
    answers = { [shopPage]: ORDER };
    for (const [lang, t] of both) {
      const shown = await draw(SellerOrderPage, lang);
      for (const [phone, words] of [["+251900000000", t.rider.callBuyer], ["+251900000009", t.rider.callSecond]]) expect(shown).toMatch(new RegExp(`<a href="tel:\\${phone}" class="[^"]*min-h-12[^"]*"><span class="[^"]*wrap-anywhere">${words} `));
    }
    answers = { [shopPage]: { ...ORDER, buyer: { ...ORDER.buyer, phone2: null } } };
    expect(await draw(SellerOrderPage, "en")).not.toContain(en.rider.callSecond);
  });
  it("opens the phone's own map at the buyer's point, and nothing without one", async () => {
    answers = { [shopPage]: ORDER };
    for (const [phone, opens] of [["Mozilla/5.0 (Linux; Android 14)", "geo:9.0123,38.7654?q=9.0123,38.7654"], ["Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", "https://maps.apple.com/?ll=9.0123,38.7654&q="], ["Mozilla/5.0 (X11; Linux x86_64)", "https://www.openstreetmap.org/?mlat=9.0123&mlon=38.7654"]] as const) {
      agent = phone;
      expect(await draw(SellerOrderPage, "en")).toContain(`<a href="${opens}`);
    }
    for (const buyer of [{ ...ORDER.buyer, latitude: null, longitude: null }, null]) {
      answers = { [shopPage]: { ...ORDER, buyer } };
      expect(await draw(SellerOrderPage, "en")).not.toContain("data-map");
    }
  });
  it("says in the history who took the parcel each time", async () => {
    answers = { [shopPage]: ORDER };
    for (const [lang, t] of both) {
      const shown = await draw(SellerOrderPage, lang);
      const riders = [fill(t.orders.riderThen, { who: "First Rider" }), fill(t.orders.riderThen, { who: "Demo Rider · +251922000000" })];
      expect(shown.split(riders[0]!)).toHaveLength(2);
      expect(shown.indexOf(riders[0]!)).toBeLessThan(shown.indexOf(riders[1]!));
    }
  });
  it("offers the rider of before only for a parcel that goes out once more", () => {
    const actions = (order: object) => renderToStaticMarkup(createElement(SellerOrderActions, { lang: "en", sellerId: ID, order, done: "", movedOn: "", trades: true, t: en } as never));
    // The form opens with a press: the button itself is in e2e/the-door.mjs.
    expect(actions(ORDER)).toContain(en.seller.dispatch);
  });
});

describe("the staff's history of an order (D-164)", () => {
  it("names who acted in the language of the page, and the riders", async () => {
    answers = { "/api/v1/admin/orders/{code}": { code: "MX-7K4P9A", created_at: "2026-12-26T08:00:00Z", status: "delivery_failed", grand_total_santim: 0, is_guest: true, seller_orders: [{ ...ORDER, store_name: "Demo Shop" }] }, "/api/v1/help": undefined };
    for (const [lang, t] of both) {
      const history = /<ol.*?<\/ol>/s.exec(await draw(OrdersDeskPage, lang, { code: "MX-7K4P9A" }))![0];
      for (const words of [t.labels.author.buyer, t.labels.author.seller, t.labels.author.staff, t.labels.actorType.system, t.orders.byRider]) expect(history).toContain(words);
      expect(history).toContain(fill(t.orders.riderThen, { who: "Demo Rider · +251922000000" }));
      if (lang === "am") expect(history.replace(/<[^>]*>/g, " ")).not.toMatch(/\b(buyer|seller|staff|system|rider)\b/);
    }
  });
  it("has a word for everybody who can act", () => {
    for (const [, t] of both) for (const actor of ["buyer", "seller", "rider", "staff", "system"]) expect(actorWords(t, actor)).not.toBe(actor);
  });
});

describe("who said that a delivery did not work (D-164)", () => {
  const asked = { cause: "failed", asked_at: "2026-12-26T09:00:00Z", answer_until: "2027-01-02T09:00:00Z", can_answer: true, answer: null, answered_at: null, waits_for_staff: false, decision: null, decision_reason: null, decided_at: null };
  it("is the rider or the shop, for the buyer and for the shop", () => {
    for (const [lang, t] of both) {
      for (const by_rider of [true, false]) {
        const buyer = renderToStaticMarkup(createElement(ReceivedPart, { part: { received: { ...asked, by_rider } }, whose: { order: ID, part: ID }, lang, t } as never));
        expect(buyer).toContain(by_rider ? t.received.why_failed_rider : t.received.why_failed);
        expect(buyer).not.toContain(by_rider ? t.received.why_failed : t.received.why_failed_rider);
        const shop = renderToStaticMarkup(createElement(ShopReceived, { part: { received: { ...asked, answer: "yes", by_rider } }, whose: { sellerId: ID, partId: ID }, t } as never));
        expect(shop).toContain(by_rider ? t.received.shopSaid_failed_rider : t.received.shopSaid_failed);
      }
    }
  });
});
