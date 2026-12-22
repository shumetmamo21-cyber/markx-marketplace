import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { orderTotalText } from "../components/OrderParts";
import { ENDED } from "./order-progress";
import { orderTotals } from "./order-total";

// D-124: nobody is told to pay for what a shop declined or the buyer cancelled.

const order = (...parts: [string, number][]) => ({
  grand_total_santim: parts.reduce((sum, [, total]) => sum + total, 0),
  seller_orders: parts.map(([status, total_santim]) => ({ status, total_santim })),
});

describe("what an order comes to", () => {
  it("is everything that was ordered while every part goes on", () => {
    expect(orderTotals(order(["placed", 1_000_00], ["completed", 250_50]))).toEqual({ lost: 0, total: 1_250_50, nothing: false });
    expect(orderTotals(order(["disputed", 1_000_00], ["delivery_failed", 50_00]))).toEqual({ lost: 0, total: 1_050_00, nothing: false });
  });
  it("leaves out each part that came to nothing, whatever the way", () => {
    for (const status of ENDED) {
      expect(orderTotals(order(["confirmed", 1_000_00], [status, 250_50])), status).toEqual({ lost: 250_50, total: 1_000_00, nothing: false });
    }
    expect(orderTotals(order(["declined", 100], ["expired", 200], ["delivered", 700]))).toEqual({ lost: 300, total: 700, nothing: false });
  });
  it("comes to nothing once no part is left to pay for, and is never called so before", () => {
    expect(orderTotals(order(["cancelled", 1_000_00]))).toEqual({ lost: 1_000_00, total: 0, nothing: true });
    expect(orderTotals(order(["declined", 100], ["cancelled", 200]))).toEqual({ lost: 300, total: 0, nothing: true });
  });
  it("is said in words: the sum, or that there is nothing to pay any more", () => {
    expect(orderTotalText(order(["confirmed", 1_000_00], ["declined", 500_00]), "en", en.orders)).toBe("Total ETB 1,000");
    for (const status of ENDED) expect(orderTotalText(order([status, 1_000_00]), "en", en.orders), status).toBe(en.orders.nothingToPay);
    expect(orderTotalText(order(["cancelled", 1]), "am", am.orders)).toBe(am.orders.nothingToPay);
  });
});
