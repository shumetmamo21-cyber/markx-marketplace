// D-215, and what its review found: a price says what it is for wherever it stands, and whoever goes by ear
// hears what comes while a number is changed.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import type { PriceHistory, Reorder } from "@/lib/api/types";

vi.mock("next/navigation", () => ({ useRouter: () => ({}) }));

import { PriceHistoryChart } from "./PriceHistoryChart";
import { QuantityField } from "./QuantityField";
import { sameAsPaid } from "./ReorderButton";
import { type Room, RoomNotice } from "./RoomNotice";

describe("what a shop has", () => {
  it("does not put three kilos for three pieces into the cart without a word", () => {
    const line = { unit_price_santim: 90_000, paid_unit_price_santim: 90_000, unit: "piece", paid_unit: "piece" } as Reorder["added"][number];
    expect(sameAsPaid(line)).toBe(true);
    expect(sameAsPaid({ ...line, unit: "kilo" })).toBe(false);
    expect(sameAsPaid({ ...line, unit_price_santim: 95_000 })).toBe(false);
  });
  it("says in the history of prices what each is for", () => {
    const steps = [{ day: "2027-01-01", price_santim: 90_000 }, { day: "2027-01-02", price_santim: 95_000 }];
    const history = { product_slug: "honey", variant_id: null, unit: "kilo", days: 90, from_day: "2027-01-01", to_day: "2027-01-02", series: [{ condition: "new", offers: 1, current_santim: 95_000, lowest_santim: 90_000, highest_santim: 95_000, steps }] } as PriceHistory;
    const html = renderToStaticMarkup(createElement(PriceHistoryChart, { history, lang: "en", t: en }));
    const prices = html.match(/ETB\s9\d0( a kilo)?/g) ?? [];
    expect(prices.length).toBeGreaterThan(6);
    expect(prices.filter((price) => !price.endsWith(" a kilo"))).toEqual([]);
  });
  it("is heard when it comes while somebody changes the number", () => {
    const room = { words: ["You can order at most 5 of it."], confirm: null, confirmed: null } as unknown as Room;
    const html = renderToStaticMarkup(createElement(RoomNotice, { room, onConfirmed: () => undefined }));
    // The place for it is there before it comes: a browser says only what changes in it.
    expect(html).toMatch(/^<p role="status" class="sr-only"><\/p><div [^>]*data-room/);
    expect(html).toContain("You can order at most 5");
    expect(renderToStaticMarkup(createElement(RoomNotice, { room: null, onConfirmed: () => undefined }))).toBe('<p role="status" class="sr-only"></p>');
    const t = { quantity: "How many", fewer: "Less", more: "More" };
    expect(renderToStaticMarkup(createElement(QuantityField, { value: 3, onPick: () => undefined, unit: "kilos", t }))).toMatch(/role="status" class="sr-only"/);
  });
});
