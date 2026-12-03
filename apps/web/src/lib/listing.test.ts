import { describe, expect, it } from "vitest";

import { cleanNote, listingRequest, listingState, readyByBounds } from "./listing";

function form(values: Record<string, string>) {
  return { get: (name: string) => (name in values ? (values[name] ?? null) : null) };
}

const BASE = {
  banned: "on", category_id: "c-1", title_en: " Hand-woven basket ", description_en: "Made of grass",
  condition: "new", price: "450.50", collection: "on",
};

describe("listingRequest (D-114)", () => {
  it("sends nothing until the shop confirms the list of things never sold", () => {
    expect(listingRequest(form({ ...BASE, banned: "" }))).toBeNull();
  });
  it("sends a stock listing with its count and no days", () => {
    const body = listingRequest(form({ ...BASE, sold: "stock", quantity: "3", days: "7" }));
    expect(body).toMatchObject({ title_en: "Hand-woven basket", price_santim: 45050, quantity: 3, made_to_order_days: null, accepts_banned_list: true });
    expect(body?.title_am).toBeNull();
    expect(body?.offers_shop_collection).toBe(true);
    expect(body?.delivers_by_seller_rider).toBe(false);
  });
  it("sends a made-to-order listing with the days and no stock", () => {
    const body = listingRequest(form({ ...BASE, sold: "made_to_order", quantity: "3", days: "7", handmade: "on" }));
    expect(body).toMatchObject({ quantity: 0, made_to_order_days: 7, handmade: true });
  });
  it("falls back to new for a condition the API does not know", () => {
    expect(listingRequest(form({ ...BASE, condition: "broken" }))?.condition).toBe("new");
  });
});

describe("readyByBounds", () => {
  it("runs from today in Addis Ababa to 90 days ahead", () => {
    // 22:30 UTC is already the next day in Addis Ababa (UTC+3).
    expect(readyByBounds(new Date("2026-12-03T22:30:00Z"))).toEqual({ min: "2026-12-04", max: "2027-03-04" });
  });
});

describe("listingState", () => {
  const live = { status: "approved", offer_status: "active", removed_by_staff: false, shown_to_buyers: true };
  it("tells live, hidden, ended and taken down apart", () => {
    expect(listingState(live)).toBe("live");
    expect(listingState({ ...live, shown_to_buyers: false })).toBe("hidden");
    expect(listingState({ ...live, status: "archived", offer_status: "removed" })).toBe("ended");
    expect(listingState({ ...live, offer_status: "removed", removed_by_staff: true })).toBe("takenDown");
  });
});

describe("cleanNote", () => {
  it("trims, empties to null and keeps to 300 characters", () => {
    expect(cleanNote("  size M  ")).toBe("size M");
    expect(cleanNote("   ")).toBeNull();
    expect(cleanNote("x".repeat(400))).toHaveLength(300);
  });
});
