import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { cartChanged, checkoutStage, checkoutSteps, chosenAgain, NOT_SERVED, notLookedFor, totalsSoFar, wayOut } from "./checkout-steps";
import { BRAND } from "@/lib/brand";

// D-124: checkout's four steps and its running total.

describe("the steps of checkout", () => {
  const states = (ready: boolean, reviewed: boolean) => checkoutSteps({ ready, reviewed }).map((step) => step.state);
  it("goes from the address to the review", () => {
    expect(checkoutSteps({ ready: false, reviewed: false }).map((step) => step.id)).toEqual(["address", "delivery", "payment", "review"]);
    expect(states(false, false)).toEqual(["now", "next", "next", "next"]);
    expect(states(true, false)).toEqual(["done", "now", "now", "next"]);
    expect(states(true, true)).toEqual(["done", "done", "done", "now"]);
  });
  it("never says a review is open while the address is still asked for", () => {
    expect(states(false, true)[3]).toBe("next");
  });
});

describe("where the delivery and the payment are chosen", () => {
  const stage = (over: Partial<Parameters<typeof checkoutStage>[0]>) => checkoutStage({ ready: false, failed: "", cartRead: true, digital: false, addressId: "a-1", zone: "bole", ...over });
  it("stand the choices, or why they are not there", () => {
    expect(stage({ ready: true })).toBe("choices");
    for (const failed of ["network", "not_authenticated"]) expect(stage({ cartRead: false, failed }), failed).toBe("failed");
    expect(stage({ cartRead: false })).toBe("reading");
    // The address is in another sub-city than the one the cart was read for.
    expect(stage({})).toBe("reading");
    expect(stage({ addressId: "", zone: undefined })).toBe("address");
  });
  it(`never waits for an address in a sub-city that ${BRAND} has switched off`, () => {
    expect(stage({ zone: undefined })).toBe("closed");
    // Until the cart is there nobody knows whether anything is to be carried.
    expect(stage({ zone: undefined, cartRead: false })).toBe("reading");
    expect(stage({ zone: undefined, digital: true, ready: true })).toBe("choices");
    expect(stage({ zone: undefined, cartRead: false, failed: "network" })).toBe("failed");
    // Or one that was switched off after the page was opened: the cart is not
    // read for it, whether it was read for another before or not.
    for (const cartRead of [true, false]) expect(stage({ failed: NOT_SERVED, cartRead }), String(cartRead)).toBe("closed");
  });
});

describe("how each shop delivers, once the cart was read again", () => {
  const shop = (store_slug: string, ...methods: string[]) => ({ store_slug, delivery_options: methods.map((method) => ({ method })) });
  it("stays as it was chosen while the shop still offers it, else its first", () => {
    const before = { a: "shop_collection", b: "partner_courier", gone: "seller_rider" };
    expect(chosenAgain([shop("a", "seller_rider", "shop_collection"), shop("b", "seller_rider")], before, "none")).toEqual({ a: "shop_collection", b: "seller_rider" });
    expect(chosenAgain([shop("c", "partner_courier", "seller_rider")], before, "none")).toEqual({ c: "partner_courier" });
  });
  it("is what the page says for a shop that offers nothing there", () => {
    expect(chosenAgain([shop("a"), { store_slug: "b", delivery_options: null }, { store_slug: "c" }], { a: "seller_rider" }, "none")).toEqual({ a: "none", b: "none", c: "none" });
  });
});

describe("an order the API refuses", () => {
  // Every code a checkout may be refused with, as the API's own code names it.
  const folder = fileURLToPath(new URL("../../../api/markx/orders/", import.meta.url));
  // A place that is no longer there is said where the ways to it are worked out (D-180).
  const API = [...readdirSync(folder).filter((name) => name.endsWith(".py")), "../delivery/ways.py"].map((name) => readFileSync(folder + name, "utf8")).join("\n");
  const CODES = ["cart_empty", "buyer_note_required", "delivery_choice_missing", "delivery_choice_unknown", "phone_invalid", "cart_mixes_digital", "cart_item_unavailable", "delivery_method_unavailable", "address_not_served", "out_of_stock", "price_changed", "total_changed", "own_store", "too_many_open_orders", "order_too_large", "new_buyer_order_too_large", "digital_needs_account", "guest_network_cooldown", "bot_check_failed", "address_required", "digital_payment_method", "zone_not_found", "delivery_changed", "cash_not_by_transport"];

  it("is put right in the cart, by signing in, or here, and each code is one the API has", () => {
    for (const code of CODES) expect(API, code).toContain(`"${code}"`);
    expect(CODES.filter((code) => wayOut(code) === "cart")).toEqual(["buyer_note_required", "cart_mixes_digital", "cart_item_unavailable", "out_of_stock", "price_changed", "own_store", "order_too_large", "new_buyer_order_too_large"]);
    expect(wayOut("not_authenticated")).toBe("sign_in");
    for (const code of ["total_changed", "phone_invalid", "network", "something_new"]) expect(wayOut(code), code).toBeNull();
  });
  it("is reviewed again where what it was made of has changed, and stays as it stands where it has not", () => {
    expect(CODES.filter(cartChanged)).toEqual(["cart_empty", "buyer_note_required", "delivery_choice_missing", "delivery_choice_unknown", "cart_mixes_digital", "cart_item_unavailable", "delivery_method_unavailable", "out_of_stock", "price_changed", "total_changed", "digital_needs_account", "address_required", "digital_payment_method", "delivery_changed", "cash_not_by_transport"]);
    // A dropped connection keeps the review, and with it the key that stops a second order (G.5).
    for (const code of ["network", "server_unavailable", "bot_check_failed", "something_new"]) expect(cartChanged(code), code).toBe(false);
  });
  it("was never placed before either, unless the API answered before it looked for it", () => {
    expect([...CODES, "not_authenticated", "rate_limited"].filter(notLookedFor)).toEqual(["not_authenticated", "rate_limited"]);
  });
  it("is refused for its area in the words of an address, whichever of the two the API names", () => {
    expect(CODES).toContain(NOT_SERVED);
    for (const words of [en.apiErrors, am.apiErrors]) expect(words[NOT_SERVED]).not.toBe(words.zone_not_found);
  });
  it("says of a changed price where it is accepted, which a changed delivery fee does not need", () => {
    expect(en.checkout.priceChanged).toContain("cart");
    expect(am.checkout.priceChanged).toContain("ቅርጫት");
    for (const words of [en.checkout, am.checkout]) expect(words.priceChanged).not.toBe(words.totalChanged);
  });
});

describe("the total so far", () => {
  const groups = [
    { store_slug: "a", items_total_santim: 1_000_00, delivery_options: [{ method: "seller_rider", fee_santim: 150_00 }, { method: "shop_collection", fee_santim: 0 }] },
    { store_slug: "b", items_total_santim: 250_50, delivery_options: [{ method: "partner_courier", fee_santim: 90_00 }] },
  ];
  it("adds each shop's chosen delivery to the items", () => {
    expect(totalsSoFar(groups, { a: "seller_rider", b: "partner_courier" })).toEqual({ items: 1_250_50, delivery: 240_00, total: 1_490_50 });
    expect(totalsSoFar(groups, { a: "shop_collection", b: "partner_courier" })).toEqual({ items: 1_250_50, delivery: 90_00, total: 1_340_50 });
  });
  it("says no total while a shop's delivery is not known", () => {
    const known: Record<string, string>[] = [{}, { a: "seller_rider" }, { a: "seller_rider", b: "seller_rider" }];
    for (const chosen of known) {
      expect(totalsSoFar(groups, chosen)).toEqual({ items: 1_250_50, delivery: null, total: null });
    }
    expect(totalsSoFar([{ store_slug: "c", items_total_santim: 500, delivery_options: null }], { c: "seller_rider" })).toEqual({ items: 500, delivery: null, total: null });
  });
  it("is nothing for an empty cart", () => {
    expect(totalsSoFar([], {})).toEqual({ items: 0, delivery: 0, total: 0 });
  });
});
