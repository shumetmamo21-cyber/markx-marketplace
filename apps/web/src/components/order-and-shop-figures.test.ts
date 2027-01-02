// D-124: the numbers and amounts of checkout, of an order and of the seller
// centre's first screen, each drawn beside others that all differ, so that a
// number in the wrong place, or one that opens the wrong list, is noticed.
import { createElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { components } from "../lib/api/schema";
import type { Messages } from "../lib/i18n";

vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => "/en", useSearchParams: () => new URLSearchParams() }));

import { BillSummary } from "./BillView";
import { CartFirst, CheckoutProblem, DeliveryChoices, isMade } from "./CheckoutParts";
import { ReviewStep } from "./ReviewStep";
import { OrderContact, OrderHistory, OrderItems, OrderPart, WholeOrder } from "./OrderParts";
import { ProblemsLine, QuickActions, SellerSummary } from "./seller/SellerSummary";
import { Steps } from "./Steps";
import { BRAND } from "@/lib/brand";

type Schemas = components["schemas"];
const t = en as Messages;
const draw = (...elements: ReactNode[]) => renderToStaticMarkup(createElement("div", null, ...elements)).replaceAll("&amp;", "&").replaceAll("&#x27;", "'").replaceAll("\u00a0", " ");
/** The words of a page, those of one element apart from the next. */
const words = (html: string) => html.replace(/<[^>]*>/g, "|").replace(/\|+/g, "|").replace(/^\||\|$/g, "");
const links = (html: string) => [...html.matchAll(/<a [^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/g)].map(([, href, inside]) => [href, words(inside!)]);
const amounts = (html: string) => html.match(/ETB [\d,.]+/g);

const NOW = new Date("2026-12-22T09:00:00Z");
const summary = (fees: object = {}): Schemas["SummaryOut"] => ({
  month: "2026-12-01",
  orders_paused_since: null,
  orders: { problems: 0, problem_first: null, new: 3, answer_first: { seller_order_id: "first", order_code: "MX-FIRST", answer_by: "2026-12-22T09:30:00Z" }, to_prepare: 5 },
  sales: { completed: 7, value_santim: 12_345_00 },
  fees: { month_santim: 370_00, bills_to_pay: 1, to_pay_santim: 1_026_00, due_at: "2027-01-05T08:00:00Z", said_paid: 0, founding_free_until: null, ...fees },
  prices: null,
});
const centre = (of: Schemas["SummaryOut"], lang: "en" | "am" = "en") => draw(createElement(SellerSummary, { summary: of, base: "/shop", lang, t: (lang === "am" ? am : en) as Messages }));

describe("the seller centre's first numbers", () => {
  beforeAll(() => void vi.useFakeTimers({ now: NOW, toFake: ["Date"] }));
  afterAll(() => void vi.useRealTimers());

  it("stand under their names and open the list each one counts", () => {
    const [placed, prepare, sales, fees] = links(centre(summary()));
    expect(placed?.[0]).toBe("/shop/orders?tab=placed");
    expect(placed?.[1]).toMatch(/^3\|New orders\|/);
    expect([prepare, sales, fees]).toEqual([
      ["/shop/orders?tab=confirmed", "5|Orders to prepare|Accepted, not ready yet"],
      ["/shop/performance", "ETB 12,345|This month's sales|December 2026, completed: 7"],
      ["/shop/bills", "ETB 1,026|Fees and bills|To pay by 5 Jan 2027|Fee this month: ETB 370"],
    ]);
  });

  it("are green, with a green frame, where they wait for the shop", () => {
    const tiles = (of: Schemas["SummaryOut"]) => centre(of).split("<li").slice(1).map((tile) => [/<a [^>]*(?<=[ "])border-highland/.test(tile), /class="price [^"]*text-highland/.test(tile)]);
    const [waits, calm] = [[true, true], [false, false]];
    expect(tiles(summary())).toEqual([waits, waits, calm, waits]);
    expect(tiles({ ...summary({ bills_to_pay: 0, to_pay_santim: 0, due_at: null }), orders: { problems: 0, problem_first: null, new: 0, answer_first: null, to_prepare: 0 } })).toEqual([calm, calm, calm, calm]);
  });

  it("say what is to pay and by which day, also once that day has passed", () => {
    const bill = (fees: object, lang: "en" | "am" = "en") => links(centre(summary(fees), lang)).at(-1)?.[1];
    expect(bill({ bills_to_pay: 0, to_pay_santim: 0, due_at: null })).toBe("ETB 0|Fees and bills|Nothing to pay now|Fee this month: ETB 370");
    expect(bill({ due_at: "2026-12-22T09:00:01Z" })).toContain("|To pay by 22 Dec 2026|");
    // The whole day itself is in time (D-201).
    expect(bill({ due_at: "2026-12-22T05:00:00Z" })).toContain("|Fees and bills|To pay by 22 Dec 2026|");
    expect(bill({ due_at: "2026-12-21T09:00:00Z" })).toBe("ETB 1,026|Fees and bills|Past its due day|To pay by 21 Dec 2026|Fee this month: ETB 370");
    expect(bill({ due_at: "2026-12-21T09:00:00Z" }, "am")).toContain(`|${am.seller.billStage_overdue}|`);
    expect(centre(summary({ due_at: "2026-12-19T09:00:00Z" }))).toMatch(new RegExp(`<span class="[^"]*text-clay">${en.seller.billStage_overdue}<`));
    // The last day of the time that staff gave is no day too late (D-189).
    expect(bill({ due_at: "2026-12-22T05:00:00Z", time_given_until: "2026-12-22" })).toBe("ETB 1,026|Fees and bills|To pay by 22 Dec 2026|Fee this month: ETB 370");
    expect(bill({ due_at: "2026-12-21T05:00:00Z", time_given_until: "2026-12-21" })).toContain("|Past its due day|");
    // Several unpaid bills are one sum, and the day is the first one's.
    expect(bill({ bills_to_pay: 2 })).toContain("|2 bills, the first by 5 Jan 2027|");
  });

  it("say by when the first of the new orders wants its answer, in words right for one and for many", () => {
    const placed = (count: number) => links(centre({ ...summary(), orders: { ...summary().orders!, new: count } }))[0]?.[1];
    expect(placed(1)).toBe("1|New orders|Answer by 22 Dec 2026, 12:30");
    expect(placed(3)).toBe("3|New orders|Answer the first by 22 Dec 2026, 12:30");
  });

  it("say until when a founding shop pays no fee, by the last free day, and this month's fee afterwards", () => {
    const fee = (until: string) => links(centre(summary({ founding_free_until: until }))).at(-1)?.[1]?.split("|").at(-1);
    // The first moment of 10 March in Addis Ababa.
    expect(fee("2027-03-09T21:00:00Z")).toBe(`No ${BRAND} fee until 9 Mar 2027`);
    expect(fee("2026-12-21T21:00:00Z")).toBe("Fee this month: ETB 370");
  });

  it("leave no empty place where a role sees fewer of them", () => {
    const tiles = (of: Partial<Schemas["SummaryOut"]>) => centre({ ...summary(), ...of }).split("<li ").slice(1);
    expect(tiles({ fees: null }).map((tile) => words(`<li ${tile}`).split("|")[1])).toEqual(["New orders", "Orders to prepare", "This month's sales"]);
    expect(tiles({ orders: null, fees: null })).toHaveLength(1);
    // The last of an odd number has the whole line of a phone; a wide screen has as many columns as tiles.
    for (const tile of tiles({ fees: null })) expect(tile).toMatch(/^class="odd:last:col-span-full @2xl:odd:last:col-auto"/);
    expect(centre(summary())).toContain('<div class="@container"><ul class="grid gap-3 @min-[17rem]:grid-cols-2 @2xl:auto-cols-fr @2xl:grid-flow-col @2xl:grid-cols-none">');
    expect(centre({ ...summary(), orders: null, sales: null, fees: null })).toBe("<div></div>");
  });

  it("name above them a buyer's problem that waits for the shop, with the way to it, and nothing while none does", () => {
    const line = (problems: number, first: object | null) => draw(createElement(ProblemsLine, { orders: { ...summary().orders!, problems, problem_first: first } as Schemas["SummaryOut"]["orders"], base: "/shop", t }));
    const first = { seller_order_id: "p1", order_code: "MX-WORRY" };
    expect(links(line(1, first))).toEqual([["/shop/orders/p1", "A buyer reported a problem: MX-WORRY"]]);
    expect(links(line(3, first))).toEqual([["/shop/orders/p1", "3 reported problems wait for you. The first: MX-WORRY"]]);
    expect(line(0, null)).toBe("<div></div>");
    // A role that sees no orders is told nothing.
    expect(draw(createElement(ProblemsLine, { orders: null, base: "/shop", t }))).toBe("<div></div>");
  });

  it("offer what a shop does most, only as far as the role may, and nothing to add while the shop may not trade", () => {
    const offers = (active: boolean, ...may: string[]) => links(draw(createElement(QuickActions, { can: (one: string) => may.includes(one), active, base: "/shop", t }))).map(([href]) => href);
    const offered = (...may: string[]) => offers(true, ...may);
    expect(offers(false, "manage_offers", "handle_orders", "see_statements")).toEqual(["/shop/orders", "/shop/bills"]);
    expect(offers(false, "manage_offers")).toEqual([]);
    expect(offered("manage_offers", "handle_orders", "see_statements")).toEqual(["/shop/listings/new", "/shop/offers/new", "/shop/orders", "/shop/bills"]);
    expect(offered("handle_orders")).toEqual(["/shop/orders"]);
    expect(offered("see_statements")).toEqual(["/shop/bills"]);
    expect(offered()).toEqual([]);
  });
});

describe("a bill in a shop's list", () => {
  it("says what is to pay and by when until it is paid, and then what it came to and when it was paid", () => {
    const bill = (over: object) => words(draw(createElement(BillSummary, { bill: { id: "b", number: "447169", month: "2026-11-01", total_santim: 1_026_00, sales_santim: 1, free_sales: 0, status: "sent", due_at: "2099-01-05T08:00:00Z", paid_at: null, ...over } as unknown as Schemas["BillOut"], lang: "en", t })));
    expect(bill({})).toBe("Bill for November 2026|Waiting for payment|Bill number 447169|To pay: ETB 1,026|Pay by 5 Jan 2099");
    expect(bill({ due_at: "2026-12-05T08:00:00Z" })).toBe("Bill for November 2026|Past its due day|Bill number 447169|To pay: ETB 1,026|Pay by 5 Dec 2026");
    expect(bill({ status: "paid", paid_at: "2026-12-10T08:00:00Z" })).toBe("Bill for November 2026|Paid|Bill number 447169|ETB 1,026|Paid on 10 Dec 2026");
    // A part came (D-175): what is left stands first. And while MarkX looks at a payment, it says so.
    expect(bill({ came_santim: 26_00, left_santim: 1_000_00 })).toBe("Bill for November 2026|Waiting for payment|Bill number 447169|Left to pay: ETB 1,000|Here already: ETB 26 of ETB 1,026|Pay by 5 Jan 2099");
    expect(bill({ claim: { id: "c" }, due_at: "2026-12-05T08:00:00Z" })).toBe("Bill for November 2026|Payment being checked|Bill number 447169|To pay: ETB 1,026|Pay by 5 Dec 2026");
  });
});

const PART = {
  id: "p", store_name: "Hana Phones", status: "ready", delivery_method: "seller_rider", closed_reason: null, events: [], payment_method: "cash", paid_at: null, ready_by: null,
  items: [{ id: "i", title: "Galaxy", unit: "piece", quantity: 2, line_total_santim: 90_00, variant_label: "" }, { id: "j", title: "Case", unit: "piece", quantity: 1, line_total_santim: 10_00, variant_label: "" }],
  items_total_santim: 100_00, delivery_fee_santim: 20_00, total_santim: 120_00,
  shipment: { promised_hours: 4, rider_name: null, rider_phone: "+251911222333" }, seller_contact: null,
} as unknown as Schemas["BuyerSellerOrderOut"];
type PartProps = Parameters<typeof OrderPart>[0];

describe("a shop's part of an order", () => {
  it("adds up: the items, the delivery and the total for this shop", () => {
    const shown = (digital: boolean) => amounts(draw(createElement(OrderItems, { part: PART, digital, lang: "en", t })));
    expect(shown(false)).toEqual(["ETB 90", "ETB 10", "ETB 100", "ETB 20", "ETB 120"]);
    expect(shown(true)).toEqual(["ETB 90", "ETB 10", "ETB 120"]);
  });

  it("tells why it ended only to the person who ordered, never to whoever holds a link to follow it (D-048)", () => {
    const own = "My own words";
    const part = { ...PART, status: "cancelled", closed_reason: own, events: [{ to_status: "placed", occurred_at: "2026-12-01T09:00:00Z", reason: null }, { to_status: "cancelled", occurred_at: "2026-12-01T10:00:00Z", reason: own }] } as unknown as typeof PART;
    const shown = (reasons: boolean) => draw(createElement(OrderPart, { part, reasons, lang: "en", t } as PartProps, null), createElement(OrderHistory, { part, reasons, lang: "en", t }));
    expect(shown(true).split(own)).toHaveLength(3);
    expect(shown(false)).not.toContain(own);
    expect(shown(false).split(en.status.cancelled)).toHaveLength(3);
  });

  it("shows what the buyer needs at the door before the steps, and those before the items", () => {
    const shown = draw(createElement(OrderPart, { part: PART, reasons: true, lang: "en", t, first: "THE CODE" } as PartProps, "THE ITEMS"));
    const at = ["Hana Phones", "THE CODE", `<ol aria-label="${en.steps.order}"`, "THE ITEMS"].map((one) => shown.indexOf(one));
    expect(at).toEqual([...at].sort((one, other) => one - other));
    expect(at[0]).toBeGreaterThan(-1);
  });

  it("is paid in cash at the door, or at the shop where the goods are collected", () => {
    const paid = (delivery_method: string, payment_method = "cash") => words(draw(createElement(OrderItems, { part: { ...PART, delivery_method, payment_method } as typeof PART, digital: false, lang: "en", t })));
    expect(paid("seller_rider")).toContain("Payment: Cash at the door");
    expect(paid("shop_collection")).toContain("Payment: Cash at the shop");
    expect(paid("shop_collection", "telebirr")).toContain("Payment: telebirr");
  });

  it("comes off the whole order when it came to nothing, and the whole is shown only where there is more than one", () => {
    const whole = (...parts: [string, number][]) =>
      words(draw(createElement(WholeOrder, { order: { items_total_santim: 250_00, delivery_total_santim: 50_00, grand_total_santim: 300_00, seller_orders: parts.map(([status, total_santim]) => ({ ...PART, status, total_santim })) }, lang: "en", t })));
    expect(whole(["ready", 120_00], ["completed", 180_00])).toBe("The whole order|Items|ETB 250|Delivery|ETB 50|Grand total|ETB 300");
    expect(whole(["declined", 120_00], ["ready", 180_00])).toBe("The whole order|Items|ETB 250|Delivery|ETB 50|Parts you do not pay for|−ETB 120|Grand total|ETB 180");
    expect(whole(["declined", 120_00], ["cancelled", 180_00])).toBe("The whole order|Items|ETB 250|Delivery|ETB 50|Parts you do not pay for|−ETB 300|Grand total|ETB 0");
    expect(whole(["ready", 300_00])).toBe("");
  });

  it("gives the rider's number only while the goods are on their way, and the hours only while they are still to come", () => {
    const shown = (status: string, over: object = {}) => words(draw(createElement(OrderContact, { part: { ...PART, status, ...over } as typeof PART, lang: "en", t: en.orders, time: en.time })));
    const expected = en.orders.expected.replace("{time}", "4 hours");
    for (const coming of ["confirmed", "ready", "out_for_delivery"]) expect(shown(coming), coming).toContain(expected);
    for (const over of ["delivered", "completed", "disputed", "returned"]) expect(shown(over), over).not.toContain(expected);
    for (const other of ["confirmed", "ready", "delivery_failed", "delivered", "returned"]) expect(shown(other), other).not.toContain("+251911222333");
    expect(shown("out_for_delivery")).toContain("+251911222333");
    // The day a thing made to order will be ready stands alone: the hours count from there.
    const made = shown("confirmed", { ready_by: "2026-12-29" });
    expect(made).toContain("29 Dec 2026");
    expect(made).not.toContain(expected);
  });

  it("says that it is late instead of when it is expected, and until which day it is kept (D-184)", () => {
    const shown = (status: string, over: object = {}) => words(draw(createElement(OrderContact, { part: { ...PART, status, ...over } as typeof PART, lang: "en", t: en.orders, time: en.time })));
    const late = shown("ready", { is_late: true, can_cancel: true, last_day: "2027-01-12" });
    expect(late).toContain(en.orders.late);
    expect(late).not.toContain("Expected within");
    expect(late).toContain(`It is kept for you until 12 Jan 2027. After that ${BRAND} cancels it.`);
    // Behind the link of a buyer with an account nobody can cancel.
    expect(shown("ready", { is_late: true, can_cancel: false })).toContain(en.orders.lateCall);
    expect(shown("ready", { is_late: false })).toContain("Expected within 4 hours");
  });
});

describe("checkout", () => {
  const reviewed = (quote: object, over: object = {}, changed = false) =>
    draw(createElement(ReviewStep, { id: "r", title: "Review", review: { quote: { notice: { version: "1", title: "Before you place your order", points: ["Look first"] }, ...quote } as unknown as Schemas["QuoteOut"], changed }, to: null, payment: "", next: "", busy: false, place: () => undefined, lang: "en", t, ...over } as unknown as Parameters<typeof ReviewStep>[0], null));
  it("adds up at the review: each shop with its delivery, then all of them", () => {
    const group = (name: string, items: number, fee: number) => ({ store_slug: name, store_name: name, seller_legal_name: "", shop_address: "", return_policy: "", items: [], items_total_santim: items, delivery_fee_santim: fee, total_santim: items + fee });
    const review = (quote: object) => amounts(reviewed(quote));
    // The last one stands on the button.
    expect(review({ is_digital: false, groups: [group("a", 100_00, 20_00), group("b", 300_00, 50_00)], grand_total_santim: 470_00 })).toEqual(["ETB 100", "ETB 20", "ETB 120", "ETB 300", "ETB 50", "ETB 350", "ETB 470", "ETB 470"]);
    // One shop is the whole: its sum is said once.
    expect(review({ is_digital: false, groups: [group("a", 100_00, 20_00)], grand_total_santim: 120_00 })).toEqual(["ETB 100", "ETB 20", "ETB 120", "ETB 120"]);
    expect(review({ is_digital: true, groups: [group("a", 100_00, 0)], grand_total_santim: 100_00 })).toEqual(["ETB 100", "ETB 100", "ETB 100"]);
  });

  it("names at the review where the order goes, how it is paid, and what comes from each shop and how", () => {
    const group = (name: string, delivery_method: string, ...items: object[]) => ({ store_slug: name, store_name: `Shop ${name}`, seller_legal_name: "", shop_address: "", return_policy: "", items: items.map((item, at) => ({ offer_id: `${name}${at}`, variant_label: "", made_to_order_days: null, note: null, ...item })), items_total_santim: 1, delivery_fee_santim: 0, total_santim: 1, delivery_method });
    const quote = { is_digital: false, groups: [group("a", "seller_rider", { product_name: "Galaxy A16", variant_label: "Black", unit: "piece", quantity: 1 }), group("b", "shop_collection", { product_name: "Case", unit: "piece", quantity: 3 })], grand_total_santim: 2 };
    const shown = words(reviewed(quote, { to: "Hana · Bole Atlas · Blue gate", payment: "Cash at the door" }));
    expect(shown).toContain(`|${en.steps.address}: |Hana · Bole Atlas · Blue gate|${en.steps.payment}: |Cash at the door|`);
    const [, first, second] = shown.split("|Shop ");
    expect(first).toMatch(new RegExp(`^a\\|1 × Galaxy A16 · Black\\|.*\\|${en.checkout.delivery} · ${en.checkout.method_seller_rider}\\|`));
    // What is picked up is no delivery (D-187).
    expect(second).toMatch(new RegExp(`^b\\|3 × Case\\|.*[^·]\\|${en.checkout.method_shop_collection}\\|`));
    expect(second).not.toContain(`${en.checkout.delivery} · `);
    // What is asked of the shop that makes an item is a part of the order.
    const wallet = group("c", "seller_rider", { product_name: "Wallet", unit: "piece", quantity: 1, made_to_order_days: 7, note: "S.B. on the front" });
    expect(words(reviewed({ ...quote, groups: [wallet] }))).toContain(`1 × Wallet|${en.cart.madeToOrder.replace("{days}", "7")}|${en.cart.note}: S.B. on the front|`);
    // Nothing is carried for a digital item: no address is named.
    expect(words(reviewed({ ...quote, is_digital: true }, { to: null }))).not.toContain(`${en.steps.address}: `);
  });

  it("says that the total is another than stood there a moment ago, and only then", () => {
    const quote = { is_digital: false, groups: [], grand_total_santim: 2 };
    expect(reviewed(quote, {}, true)).toMatch(new RegExp(`<p role="alert"[^>]*>${en.checkout.newTotal}</p>`));
    expect(reviewed(quote)).not.toContain(en.checkout.newTotal);
  });

  it("promises no hours beside an item that is made first", () => {
    const options = [{ method: "seller_rider", fee_santim: 20_00, promised_hours: 4 }];
    const shown = (made: boolean) => words(draw(...(DeliveryChoices({ store: "a", town: "Addis Ababa", options, chosen: "seller_rider", onChoose: () => undefined, made, lang: "en", t }) as ReactElement[])));
    expect(shown(false)).toContain("4 hours");
    expect(shown(true)).not.toContain("hours");
    expect(isMade({ items: [{ made_to_order_days: null }, {}] })).toBe(false);
    expect(isMade({ items: [{ made_to_order_days: null }, { made_to_order_days: 10 }] })).toBe(true);
  });

  it("puts each way of delivery beside its own hours and fee, and marks the chosen one", () => {
    const options = [{ method: "seller_rider", fee_santim: 20_00, promised_hours: 4 }, { method: "partner_courier", fee_santim: 35_00, promised_hours: 24 }, { method: "shop_collection", fee_santim: 0 }];
    const ways = draw(...(DeliveryChoices({ store: "a", town: "Addis Ababa", options, chosen: "partner_courier", onChoose: () => undefined, lang: "en", t }) as ReactElement[])).split("<label").slice(1);
    expect(ways.map((way) => amounts(way))).toEqual([["ETB 20"], ["ETB 35"], ["ETB 0"]]);
    expect(ways.map((way) => /\b(4|24) hours/.exec(way)?.[1])).toEqual(["4", "24", undefined]);
    expect(ways.map((way) => way.includes('checked=""'))).toEqual([false, true, false]);
    // Whoever fetches it has to know in which town.
    expect(ways.map((way) => way.includes("Addis Ababa"))).toEqual([false, false, true]);
  });

  it("says at the review from which town goods come, in how many days, and that a bus takes no cash (D-180)", () => {
    const group = { store_slug: "a", store_name: "Shop a", seller_legal_name: "", shop_address: "", return_policy: "", items: [], items_total_santim: 100_00, delivery_fee_santim: 150_00, total_santim: 250_00, delivery_method: "transport", promised_hours: 72, to_other_town: true, town_name_en: "Bahir Dar", town_name_am: "ባሕር ዳር" };
    const quote = { is_digital: false, cash_possible: false, groups: [group], grand_total_santim: 250_00 };
    const shown = words(reviewed(quote));
    expect(shown).toContain(`${en.checkout.delivery} · ${en.checkout.method_transport}|ETB 150|From Bahir Dar, within 3 days`);
    expect(shown).toContain(en.checkout.transportPay);
    expect(words(reviewed({ ...quote, cash_possible: true }))).not.toContain(en.checkout.transportPay);
  });

  it("sends to the cart what only the cart puts right, once, and says why where nothing above does", () => {
    const cart = (...items: object[]) => ({ groups: [{ items: [item({})] }, { items }] }) as unknown as Schemas["CartOut"];
    const item = (over: object) => ({ product_name: "Case", price_changed: false, price_seen_santim: 1_000_00, price_santim: 1_000_00, problem: null, ...over });
    const first = (said: boolean, ...items: object[]) => draw(createElement(CartFirst, { cart: cart(...items), said, lang: "en", t }));
    expect(words(first(false))).toBe(`${en.cart.answerFirst}|${en.checkout.toCart}`);
    expect(links(first(true))).toEqual([["/en/cart", en.checkout.toCart]]);
    expect(first(true)).not.toContain(en.cart.answerFirst);
    // It names the first thing that needs an answer, also below a refusal.
    for (const said of [true, false]) {
      expect(words(first(said, item({ product_name: "Galaxy", price_changed: true, price_santim: 1_200_00 }), item({ problem: "out_of_stock" })))).toBe(`Galaxy: The price changed from ETB 1,000 to ETB 1,200.|${en.checkout.toCart}`);
      expect(words(first(said, item({ product_name: "Galaxy", problem: "offer_not_available" })))).toBe(`Galaxy: ${en.cart.problem_unavailable}|${en.checkout.toCart}`);
    }
    const refused = (code: string, stuck: boolean) => links(draw(createElement(CheckoutProblem, { problem: { code, text: "WHY" }, stuck, retry: () => undefined, busy: false, lang: "en", t })));
    // The button's place holds that way already.
    expect(refused("out_of_stock", true)).toEqual([]);
    expect(refused("out_of_stock", false)).toEqual([["/en/cart", en.checkout.toCart]]);
    // Another way than the cart's stands there whatever the cart says.
    for (const stuck of [true, false]) expect(refused("not_authenticated", stuck), String(stuck)).toEqual([["/en/sign-in?next=/en/checkout", en.checkout.signIn]]);
  });

  it("says to a screen reader which steps are done and at which one the reader stands", () => {
    const steps = draw(createElement(Steps, { of: "order", label: "Steps", done: "done", steps: [{ id: "a", name: "A", state: "done" }, { id: "b", name: "B", state: "now" }, { id: "c", name: "C", state: "next" }] }));
    expect(steps.split("<li").slice(1).map((step) => [step.includes('aria-current="step"'), step.includes("(done)")])).toEqual([[false, true], [true, false], [false, false]]);
  });
});
