import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { addToCartLabels } from "./add-to-cart";

// D-123: why the cart did not take an item, in words that help.

describe.each([["en", en], ["am", am]] as const)("the words of an \"Add to cart\" button (%s)", (_lang, t) => {
  it("say why, where trying again would not help", () => {
    const labels = addToCartLabels(t);
    expect(labels.add).toBe(t.product.addToCart);
    for (const code of ["cart_mixes_digital", "cart_full", "shop_takes_no_orders"]) {
      expect(labels.refused[code], code).toBeTruthy();
      expect(labels.refused[code], code).not.toBe(labels.failed);
    }
    expect(labels.refused.cart_mixes_digital).toBe(t.apiErrors.cart_mixes_digital);
    expect(labels.refused.offer_not_found).toBeUndefined();
  });

  it("can be another button's, as on an order whose shop declined", () => {
    expect(addToCartLabels(t, t.orders.alternativeAdd).add).toBe(t.orders.alternativeAdd);
  });
});
