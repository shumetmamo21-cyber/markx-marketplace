import { describe, expect, it } from "vitest";

import * as daysAhead from "./days-ahead";
import { cleanNote, listingRequest, listingState, MADE_TO_ORDER_MAX_DAYS } from "./listing";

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
  it("sends a carried item as not digital", () => {
    const body = listingRequest(form({ ...BASE, sold: "stock", quantity: "3", selling: "carried", digital_kind: "file" }));
    expect(body).toMatchObject({ digital_delivery: null, digital_link: null, quantity: 3 });
  });
});

describe("listingRequest for a digital item (D-115)", () => {
  const DIGITAL = { ...BASE, selling: "digital", condition: "used", sold: "made_to_order", days: "7", quantity: "5", rider: "on", courier: "on", warranty_months: "6" };
  it("sends a file listing as new, with no stock, no days and nothing carried", () => {
    expect(listingRequest(form({ ...DIGITAL, digital_kind: "file", digital_link: "https://example.com/x" }))).toMatchObject({
      digital_delivery: "file",
      digital_link: null,
      condition: "new",
      quantity: 0,
      made_to_order_days: null,
      warranty_months: 0,
      delivers_by_seller_rider: false,
      delivers_by_partner_courier: false,
      offers_shop_collection: false,
      price_santim: 45050,
      accepts_banned_list: true,
    });
  });
  it("sends the shop's link only for a link listing", () => {
    expect(listingRequest(form({ ...DIGITAL, digital_kind: "link", digital_link: " https://downloads.example.com/guide.pdf " }))).toMatchObject({
      digital_delivery: "link",
      digital_link: "https://downloads.example.com/guide.pdf",
    });
    expect(listingRequest(form({ ...DIGITAL, digital_kind: "key", digital_link: "https://example.com/x" }))).toMatchObject({ digital_delivery: "key", digital_link: null });
  });
  it("sends nothing for a way of delivery the API does not know", () => {
    expect(listingRequest(form({ ...DIGITAL, digital_kind: "program" }))).toBeNull();
  });
});

const { readyByBounds } = daysAhead;
describe("readyByBounds", () => {
  it("counts as many days as the form for a new product allows", () => {
    expect(MADE_TO_ORDER_MAX_DAYS).toBe(daysAhead.MADE_TO_ORDER_MAX_DAYS);
  });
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
