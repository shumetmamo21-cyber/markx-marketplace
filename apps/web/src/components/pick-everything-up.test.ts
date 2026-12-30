// D-187: whoever picks everything up at the shop is asked for no place, and no page of such an order
// speaks of a delivery. Drawn without a browser; the journey is `e2e/pick-everything-up.mjs`.
import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { guestDetails } from "@/lib/guest-checkout";
import { deliveryLabel, wayLabel } from "@/lib/labels";
import type { Messages } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ useRouter: () => ({}), usePathname: () => "/en/checkout", useSearchParams: () => new URLSearchParams() }));

import { ByPhone } from "./admin/ByPhone";
import { HowItWent } from "./admin/HowItWent";
import { CheckoutFrame, HowItComes, SoFar } from "./CheckoutParts";
import { OrderItems, WholeOrder } from "./OrderParts";
import { ReviewStep } from "./ReviewStep";

const both = [["en", en as unknown as Messages], ["am", am as unknown as Messages]] as const;
const draw = (element: Parameters<typeof renderToStaticMarkup>[0]) => renderToStaticMarkup(element).replaceAll("&#x27;", "'").replaceAll("\u00a0", " ");
const words = (html: string) => html.replace(/<[^>]*>/g, "|").replace(/\|+/g, "|").replace(/^\||\|$/g, "");
const how = (over: object) => ({ all: true, pickUp: false, gone: false, choose: () => undefined, ...over });

describe("the first step", () => {
  it.each(both)("asks how it comes only where all of it can be picked up (%s)", (_, t) => {
    const shown = (over: object) => draw(createElement(HowItComes, { how: how(over), t } as never));
    const asked = shown({});
    expect(asked).toMatch(/^<fieldset[^>]*><legend/);
    expect(words(asked)).toBe([t.checkout.how, t.checkout.bring, t.checkout.pickUp].join("|"));
    // Brought, until somebody says otherwise.
    const chosen = (html: string) => html.split("<label").slice(1).map((one) => one.includes('type="radio"') && one.includes('checked=""'));
    expect(chosen(asked)).toEqual([true, false]);
    expect(chosen(shown({ pickUp: true }))).toEqual([false, true]);
    expect(shown({ all: false })).toBe("");
  });

  it.each(both)("says why it asks for the place again, and takes the reader there (%s)", (_, t) => {
    const shown = draw(createElement(HowItComes, { how: how({ all: false, gone: true }), t } as never));
    expect(words(shown)).toBe(t.checkout.pickUpGone);
    expect(shown).toContain('tabindex="-1"');
  });

  it("is named after what it asks for, and the second after what the shop does", () => {
    const names = (props: object) => words(draw(createElement(CheckoutFrame, { ready: true, reviewed: false, collected: false, t: en, side: null, ...props } as never, null))).split("|").filter((name) => !/^[\d ]|^\(|^ /.test(name));
    expect(names({})).toEqual([en.steps.address, en.steps.delivery, en.steps.payment, en.steps.review]);
    expect(names({ first: "who", collected: true })).toEqual([en.steps.who, en.steps.pickUp, en.steps.payment, en.steps.review]);
    // An address was given, and then the shop's counter was chosen for everything.
    expect(names({ collected: true })).toEqual([en.steps.address, en.steps.pickUp, en.steps.payment, en.steps.review]);
    expect(names({ first: "noAddress" })[0]).toBe(en.steps.noAddress);
  });
});

describe("what is sent", () => {
  it("is a name and a number alone, whatever was typed of a place", () => {
    const form = { recipient: " Hana ", phone: " 0911445566 ", area: "a1", landmark: "Blue gate", notes: "Ring", phone2: "0922445566", town: "Shebedino", place: { latitude: 9, longitude: 38 } };
    expect(guestDetails(form, true)).toEqual({ recipient_name: "Hana", phone: "0911445566" });
    expect(guestDetails(form)).toMatchObject({ delivery_area_id: "a1", landmark: "Blue gate", phone2: "0922445566" });
  });
});

describe("no word of a delivery", () => {
  const group = { store_slug: "a", store_name: "Shop a", seller_legal_name: "", shop_address: "", return_policy: "", items: [], items_total_santim: 100_00, delivery_fee_santim: 0, total_santim: 100_00, delivery_method: "shop_collection" };
  const delivery = (t: Messages) => new RegExp(`(?:^|\\|)(?:${t.checkout.delivery}|${t.steps.address}|${t.steps.delivery})(?: ·|:|\\|)`);

  it.each(both)("stands at the review, which says who comes for it (%s)", (lang, t) => {
    const quote = { is_digital: false, cash_possible: true, groups: [group], grand_total_santim: 100_00, notice: { version: "1", title: "Before", points: ["Look"] } };
    const shown = words(draw(createElement(ReviewStep, { id: "r", title: "Review", review: { quote, changed: false }, to: "Hana · 0911445566", payment: "", next: "", busy: false, place: () => undefined, lang, t } as never, null)));
    expect(shown).toContain(`${t.checkout.pickUpBy}: |Hana · 0911445566`);
    expect(shown).toContain(`|${t.checkout.method_shop_collection}|`);
    expect(shown).not.toMatch(delivery(t));
  });

  it.each(both)("stands in the sum so far (%s)", (lang, t) => {
    const groups = [{ store_slug: "a", items_total_santim: 100_00, delivery_options: [{ method: "shop_collection", fee_santim: 0 }] }];
    const sums = (collected: boolean) => words(draw(createElement(SoFar, { groups, chosen: { a: "shop_collection" }, digital: false, collected, lang, t } as never)));
    expect(sums(true)).not.toMatch(delivery(t));
    expect(sums(true)).toContain(t.checkout.method_shop_collection);
    expect(sums(false)).toContain(`|${t.checkout.delivery}|`);
  });

  it("names every other way beside the delivery", () => {
    expect(wayLabel(en, "seller_rider")).toBe(`${en.checkout.delivery} · ${en.checkout.method_seller_rider}`);
    expect(wayLabel(en, "shop_collection")).toBe(deliveryLabel(en, "shop_collection"));
  });
});

describe("the buyer's page of an order", () => {
  const PART = { id: "p", store_name: "Shop a", status: "completed", delivery_method: "shop_collection", items: [], items_total_santim: 1_000_00, delivery_fee_santim: 0, total_santim: 1_000_00, given_back_santim: 0, payment_method: "cash", paid_at: null };
  const sums = (part: object, lang: "en" | "am", t: Messages) => words(draw(createElement(OrderItems, { part: { ...PART, ...part }, digital: false, lang, t } as never)));

  it.each(both)("has the line of what the shop gave back, as the shop's page has it (%s)", (lang, t) => {
    expect(sums({ given_back_santim: 200_00 }, lang, t)).toMatch(new RegExp(`\\|${t.orders.partTotal}\\|[^|]*1,000[^|]*\\|${t.orders.givenBack}\\|[^|]*200[^|]*\\|`));
    expect(sums({}, lang, t)).not.toContain(t.orders.givenBack);
    // All the money back: the page says that there is nothing to pay.
    expect(sums({ status: "refunded", given_back_santim: 1_000_00 }, lang, t)).not.toContain(t.orders.givenBack);
  });

  it("has it in the sums of the whole order too", () => {
    const whole = (...backs: number[]) => words(draw(createElement(WholeOrder, { order: { items_total_santim: 2_000_00, delivery_total_santim: 0, grand_total_santim: 2_000_00, seller_orders: backs.map((given_back_santim) => ({ ...PART, given_back_santim })) }, lang: "en", t: en } as never)));
    expect(whole(200_00, 50_00)).toBe(`${en.orders.wholeTitle}|Items|ETB 2,000|${en.checkout.method_shop_collection}|ETB 0|Grand total|ETB 2,000|${en.orders.givenBack}|ETB 250`);
    expect(whole(0, 0)).not.toContain(en.orders.givenBack);
  });

  it.each(both)("says what was picked up without a word of a delivery (%s)", (lang, t) => {
    expect(sums({}, lang, t)).toContain(`|${t.checkout.method_shop_collection}|`);
    expect(sums({}, lang, t)).not.toContain(t.orders.deliveryFee);
    expect(sums({ delivery_method: "seller_rider" }, lang, t)).toContain(`${t.orders.deliveryFee} · ${t.checkout.method_seller_rider}`);
  });
});

describe("the staff's page of an order", () => {
  const shipment = { to_other_town: true, courier_name: "Selam Bus", courier_phone: "0911 22 33 44", arrives_on: "2026-12-29", rider_name: null, rider_phone: null };
  const went = (part: object, lang: "en" | "am", t: Messages) => words(draw(createElement(HowItWent, { part: { delivery_method: "transport", shipment, town_name_am: "ባሕር ዳር", town_name_en: "Bahir Dar", ...part }, to: "Hawassa", lang, t } as never)));

  it.each(both)("says how the goods went, with whom and for which day (%s)", (lang, t) => {
    const bus = went({}, lang, t);
    for (const said of [lang === "am" ? "ባሕር ዳር" : "Bahir Dar", "Hawassa", "Selam Bus", "0911 22 33 44"]) expect(bus).toContain(said);
    expect(went({ delivery_method: "seller_rider" }, lang, t)).toContain(t.admin.wentFar.split("{from}")[0]!);
    // Not sent yet: only where it goes.
    expect(went({ shipment: { ...shipment, courier_name: null, courier_phone: null, arrives_on: null } }, lang, t)).not.toMatch(/[{}]|null/);
    // In the shop's own town nothing is said.
    expect(went({ delivery_method: "seller_rider", shipment: { ...shipment, to_other_town: false } }, lang, t)).toBe("");
  });

  it.each(both)("asks for no place of a buyer who gave none (%s)", (lang, t) => {
    const asks = (where: string) => words(draw(createElement(ByPhone, { part: { id: "p", by_phone: { possible: true } }, who: "Hana", where, numbers: ["+251911445566"], lang, t } as never)));
    expect(asks("")).toContain(t.admin.phoneLeadPickUp);
    expect(asks("")).not.toContain(t.admin.phoneLead);
    expect(asks("Bole, Blue gate")).toContain(t.admin.phoneLead);
  });
});

describe("“Record the payment” of what a bus brought", () => {
  it("offers no cash, and says why", () => {
    const source = readFileSync(new URL("SellerOrderActions.tsx", import.meta.url), "utf8");
    expect(source).toContain('const ways: readonly Payment[] = byTransport ? DIGITAL_PAYMENTS : ["cash", ...DIGITAL_PAYMENTS];');
    expect(source).toContain("{ways.map((m) => <option");
    expect(source).toMatch(/byTransport \? <p id="no-cash"[^>]*>\{s\.noCashByBus\}<\/p>/);
    // A page from before, or a changed one: the refusal speaks to the shop, not to a buyer.
    expect(source).toContain('code === "cash_not_by_transport") setProblem({ code, text: s.noCashByBus, retry });');
  });
});
