// Nobody gets stuck at the door, or at the second order (D-183), drawn without a browser. In a real
// browser: e2e/lost-phone.mjs.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { fill, type Messages } from "@/lib/i18n";
import { reasonText } from "@/lib/order-reason";

import { ByPhone } from "./admin/ByPhone";
import { AnyPhone } from "./AnyPhone";
import { CheckoutProblem } from "./CheckoutParts";
import { PickUpHere } from "./OrderParts";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {} }), usePathname: () => "/en", useSearchParams: () => new URLSearchParams() }));

const LANGS = [["en", en as unknown as Messages], ["am", am as unknown as Messages]] as const;
const plain = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, " ").trim();

describe("the buyer has confirmed by phone", () => {
  type Said = Parameters<typeof ByPhone>[0]["part"]["by_phone"];
  const draw = (by_phone: Said, lang: "en" | "am", t: Messages) => renderToStaticMarkup(createElement(ByPhone, { part: { id: "1", by_phone }, who: "Demo Buyer", where: "Bole, the blue gate", numbers: ["+251911000001", "+251911000002"], lang, t }));
  it.each(LANGS)("names what only the buyer knows, both numbers, and asks for the staff password (%s)", (lang, t) => {
    const html = draw({ possible: true }, lang, t);
    for (const says of [t.admin.phoneTitle, t.admin.phoneLead, t.admin.phoneWhat, "Demo Buyer", "Bole, the blue gate", t.admin.phoneReached, t.admin.phoneNumber, t.admin.phonePassword]) expect(plain(html)).toContain(plain(says));
    for (const number of ["+251911000001", "+251911000002"]) expect(html).toContain(`href="tel:${number}"`);
    expect(html).toMatch(/<form [^>]*method="post"/);
    expect(html).toMatch(/name="password"[^>]*type="password"|type="password"[^>]*name="password"/);
  });
  it.each(LANGS)("says whom staff reached, and is not offered where it cannot be (%s)", (lang, t) => {
    const done = plain(draw({ possible: false, reached: "Demo Buyer", phone: "0911 00 00 03", confirmed_at: "2026-12-30T09:00:00Z" }, lang, t));
    expect(done).toContain("Demo Buyer");
    expect(done).toContain("0911 00 00 03");
    expect(draw({ possible: false }, lang, t)).toBe("");
    // Whoever may not reach the buyer is told nothing at all.
    expect(draw(null, lang, t)).toBe("");
    // Both sides read in the history why there was no code.
    expect(reasonText(t, "confirmed_by_phone")).toBe(t.orders.reason_confirmed_by_phone);
  });
});

describe("whoever has only Telegram", () => {
  it.each(LANGS)("reads how an order opens on any phone, with the way there and one to put it away (%s)", (lang, t) => {
    const html = renderToStaticMarkup(createElement(AnyPhone, { href: `/${lang}/account?show=security#sign-in-ways`, t }));
    for (const says of [t.orders.anyPhoneTitle, t.orders.anyPhone, t.orders.anyPhoneGo, t.orders.anyPhoneNo]) expect(plain(html)).toContain(says);
    expect(html).toContain(`href="/${lang}/account?show=security#sign-in-ways"`);
  });
});

describe("a refusal of one more order", () => {
  it("has the way to the order that is still open", () => {
    const draw = (problem: Parameters<typeof CheckoutProblem>[0]["problem"]) => renderToStaticMarkup(createElement(CheckoutProblem, { problem, stuck: false, retry: () => {}, busy: false, lang: "en", t: en as unknown as Messages }));
    const said = draw({ code: "too_many_open_orders", text: "Order MX-ABC123 is still open.", way: { href: "/en/orders/1", words: "Open order MX-ABC123" } });
    expect(said).toContain("Order MX-ABC123 is still open.");
    expect(said).toMatch(/href="\/en\/orders\/1"[^>]*>Open order MX-ABC123</);
    expect(draw({ code: "too_many_open_orders", text: "x" })).not.toContain("<a ");
  });
});

describe("the link of a buyer with an account", () => {
  it.each(LANGS)("says where the code will be, because it never shows one (%s)", (lang, t) => {
    const here = { address: "Shop 12", latitude: null, longitude: null, town_name_en: "Jimma", town_name_am: "ጅማ", opening: null, week: null, working_hours: "" };
    const draw = (codeHere: boolean) => plain(renderToStaticMarkup(createElement(PickUpHere, { part: { pick_up: here, handover_code: null, status: "confirmed" } as unknown as Parameters<typeof PickUpHere>[0]["part"], codeHere, lang, t })));
    expect(draw(true)).toContain(t.orders.pickUpWait);
    expect(draw(false)).toContain(t.orders.pickUpWaitElsewhere);
    expect(draw(false)).not.toContain(t.orders.pickUpWait);
  });
});

describe("where the code is typed", () => {
  it("both languages name the contact, and say to keep the goods", () => {
    for (const [, t] of LANGS) for (const words of [t.seller.noCode, t.rider.noCode]) expect(fill(words, { contact: "@demo" })).toContain("@demo");
  });
});
