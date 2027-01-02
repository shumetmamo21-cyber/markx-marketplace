import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { needsInTheCart as itemNeeds } from "./cart-says";
import { itemNeeds as atCheckout } from "./cart-words";
import { refusalWords } from "./checkout-steps";
import { deliveryLabel, paymentLabel, paymentLabels, statusLabel } from "./labels";
import { BRAND, BRAND_AM } from "@/lib/brand";

// D-124: what the cart, checkout and an order say, in words that are true for
// this item, this shop and this way of getting the goods.

describe("what an item in the cart needs an answer to", () => {
  const item = (over: object) => ({ unit: "piece" as const, unit_seen: "piece" as const, available: 0, most_per_order: null, price_changed: false, price_seen_santim: 1_000_00, price_santim: 1_000_00, problem: null, ...over });
  it("is nothing for an item that can be ordered as it is", () => {
    expect(itemNeeds(en, item({}), "en")).toEqual([]);
  });
  it("is its new price, with the old one, and what else is wrong with it", () => {
    expect(itemNeeds(en, item({ price_changed: true, price_santim: 1_200_00 }), "en")).toEqual(["The price changed from ETB 1,000 to ETB 1,200."]);
    expect(itemNeeds(en, item({ price_changed: true, price_santim: 900_00, problem: "out_of_stock" }), "en")).toEqual(["The price changed from ETB 1,000 to ETB 900.", en.cart.problem_none_left]);
  });
  it("is said for every problem the cart names, in both languages", () => {
    for (const t of [en, am]) {
      const says = (problem: string) => itemNeeds(t, item({ problem }), "en");
      expect(says("buyer_note_required")).toEqual([t.cart.problem_note]);
      expect(says("cart_mixes_digital")).toEqual([t.digital.cartMixed]);
      // None left, and too few left, are two things (D-212); a checkout has room for one of them.
      expect(says("out_of_stock")).toEqual([t.cart.problem_none_left]);
      expect(says("not_enough_stock")).toEqual([t.cart.problem_out_of_stock]);
      for (const problem of ["offer_not_available", "store_not_available", "product_not_available"]) expect(says(problem), problem).toEqual([t.cart.problem_unavailable]);
      // How many there are, where a buyer wants more, and how many a shop gives (D-215).
      expect(itemNeeds(t, item({ problem: "not_enough_stock", available: 10, unit: "kilo" }), "en")).toEqual([t.cart.problem_only.replace("{count}", `10 ${t.units.kilo_many}`)]);
      expect(itemNeeds(t, item({ problem: "most_per_order", most_per_order: 2 }), "en")).toEqual([t.cart.problem_most.replace("{count}", "2")]);
      // A checkout has room for one word of them, and leads back to the cart.
      for (const problem of ["out_of_stock", "not_enough_stock"]) expect(atCheckout(t, item({ problem }), "en")).toEqual([t.cart.problem_out_of_stock]);
      for (const problem of ["digital_not_here", "most_per_order"]) expect(atCheckout(t, item({ problem }), "en")).toEqual([t.cart.problemGeneric]);
      expect(says("something_new")).toEqual([t.cart.problemGeneric]);
    }
  });
});

describe("a refused order", () => {
  it("says which shop's way is gone and which one stands chosen now, before anything else", () => {
    const gone = { store: "Hana Phones", before: "seller_rider", now: "shop_collection" };
    for (const code of ["delivery_method_unavailable", "total_changed", "price_changed"]) {
      expect(refusalWords(en, code, gone, "OTHER"), code).toBe(`Hana Phones does not offer this any more: ${en.checkout.method_seller_rider}. Chosen now: ${en.checkout.method_shop_collection}.`);
    }
    expect(refusalWords(am, "delivery_method_unavailable", gone, "OTHER")).toContain(am.checkout.method_shop_collection);
  });
  it("says that the total or a price changed, and else what the API's refusal says", () => {
    expect(refusalWords(en, "total_changed", undefined, "OTHER")).toBe(en.checkout.totalChanged);
    expect(refusalWords(en, "price_changed", undefined, "OTHER")).toBe(en.checkout.priceChanged);
    expect(refusalWords(en, "address_not_served", undefined, "OTHER")).toBe("OTHER");
  });
  it(`names the neighbourhood, not the shop, where ${BRAND} does not deliver there now`, () => {
    // The API refuses so only where the area or its sub-city is switched off.
    for (const words of [en, am]) {
      expect(words.apiErrors.address_not_served).not.toBe(words.apiErrors.delivery_method_unavailable);
      expect(words.apiErrors.address_not_served).toMatch(new RegExp(String.raw`^(${BRAND}|${BRAND_AM}) `));
    }
  });
});

describe("the ways to get and to pay for the goods", () => {
  it("have words, never the API's code", () => {
    for (const t of [en, am]) {
      for (const method of ["seller_rider", "partner_courier", "shop_collection", "digital"]) expect(deliveryLabel(t, method), method).not.toBe(method);
      // telebirr is its own name.
      for (const method of ["cash", "bank_transfer", "ethqr"]) expect(paymentLabel(t, method, "seller_rider"), method).not.toBe(method);
    }
    expect(deliveryLabel(en, "by_drone")).toBe("by_drone");
  });
  it("say that cash is paid at the shop where the goods are collected, and at the door where they are brought", () => {
    expect(paymentLabels(en, "cash", ["seller_rider"])).toBe(en.checkout.pay_cash);
    expect(paymentLabels(en, "cash", ["shop_collection", "shop_collection"])).toBe(en.checkout.pay_cash_shop);
    // Two shops, two ways: both are true.
    expect(paymentLabels(en, "cash", ["seller_rider", "shop_collection", "partner_courier"])).toBe(`${en.checkout.pay_cash} · ${en.checkout.pay_cash_shop}`);
    expect(paymentLabels(en, "telebirr", ["seller_rider", "shop_collection"])).toBe(en.checkout.pay_telebirr);
  });
  it("never call delivered what was collected at the shop", () => {
    expect(statusLabel(en, "delivered", "shop_collection")).toBe("Handed over");
    expect(statusLabel(am, "delivered", "shop_collection")).toBe(am.steps.collected);
    expect(statusLabel(en, "delivered", "seller_rider")).toBe(en.status.delivered);
    // Of both kinds together, as on the dashboard (D-200).
    expect(statusLabel(en, "delivered")).toBe("Handed over");
    expect(statusLabel(en, "ready", "shop_collection")).toBe(en.status.ready);
    expect(statusLabel(en, "something_new")).toBe("something_new");
  });
});
