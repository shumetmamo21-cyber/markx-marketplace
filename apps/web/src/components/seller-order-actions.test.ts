// What a shop may do next with an order (G.6). A digital order (D-115) is
// never packed or carried: once accepted, recording the buyer's payment
// releases the item, and nothing comes before or after it.
import { describe, expect, it } from "vitest";

import { nextActions } from "./SellerOrderActions";

const order = (status: string, delivery_method: string, paid_at: string | null = null) => ({ status, delivery_method, paid_at, problem: null });

describe("nextActions", () => {
  it("records a carried order's payment only after the handover (D-087)", () => {
    expect(nextActions(order("confirmed", "seller_rider"))).toEqual(["ready"]);
    expect(nextActions(order("delivered", "seller_rider"))).toEqual(["payment"]);
    expect(nextActions(order("delivered", "seller_rider", "2026-12-03T10:00:00Z"))).toEqual([]);
  });

  it("releases an accepted digital order by recording its payment, never by packing it", () => {
    expect(nextActions(order("placed", "digital"))).toEqual(["confirm", "decline"]);
    expect(nextActions(order("confirmed", "digital"))).toEqual(["release"]);
    // Released: the payment is recorded and the item is the buyer's.
    expect(nextActions(order("delivered", "digital", "2026-12-03T10:00:00Z"))).toEqual([]);
    expect(nextActions(order("completed", "digital", "2026-12-03T10:00:00Z"))).toEqual([]);
  });

  it("still answers a problem on a digital order", () => {
    const disputed = { ...order("disputed", "digital", "2026-12-03T10:00:00Z"), problem: { status: "open" } };
    expect(nextActions(disputed as Parameters<typeof nextActions>[0])).toEqual(["reply"]);
  });
});
