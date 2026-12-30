import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { amountToSantim, PRICE_PATTERN, priceToSantim, santimAsTyped, typedSantim } from "./amounts";
import { birrToSantim } from "./bills";
import { readFilters } from "./browse";
import { listingRequest } from "./listing";

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");
const typed = JSON.parse(read("../../../api/tests/fixtures/typed_amounts.json")) as { read: [string, number][]; read_when_paid: [string, number][]; refused: string[]; nothing: string[] };

describe("an amount of birr as people type it (D-189)", () => {
  it.each(typed.read)("reads %j", (text, santim) => {
    expect([amountToSantim(text), priceToSantim(text)]).toEqual([santim, santim]);
    // And what the form shows comes back the same.
    expect(amountToSantim(santimAsTyped(santim))).toBe(santim);
  });

  it.each(typed.read_when_paid)("reads %j of money that was paid, and refuses it as a price", (text, santim) => {
    expect([amountToSantim(text), priceToSantim(text)]).toEqual([santim, null]);
  });

  it.each(typed.refused)("does not guess %j", (text) => expect([typedSantim(text), priceToSantim(text)]).toEqual([null, null]));

  it("is asked for by a browser without a script just as the page reads it", () => {
    const takes = new RegExp(`^(?:${PRICE_PATTERN})$`, "v");
    const seen = typed.read.filter(([text]) => !/[\x1c-\x1f\x85\u200b-\u200f\ufeff]/.test(text));
    for (const [text, santim] of seen) expect(takes.test(text), text).toBe(santim >= 100);
    for (const text of [...typed.read_when_paid.map(([one]) => one), ...typed.refused.filter((one) => one.trim()), ...typed.nothing, "1,234 567", "123,456,789"]) expect(takes.test(text), text).toBe(false);
  });

  it("knows nothing from no amount", () => {
    for (const text of typed.nothing) expect([typedSantim(text), amountToSantim(text)], text).toEqual([0, null]);
  });

  it("says how to write it, in both languages", () => {
    for (const words of [en, am]) {
      expect(words.apiErrors.amount_unclear).toContain("1500.50");
      expect(words.apiErrors.amount_least).toMatch(/1/);
      expect(words.billPay.badAmount).toContain("1,500");
    }
  });
});

describe("where an amount is typed", () => {
  it("is read by these rules in the price of a listing, in the most a fee may be and in the search", () => {
    const form = (price: string) => ({ get: (name: string) => ({ banned: "on", price, sold: "stock", quantity: "1" })[name] ?? null });
    expect(listingRequest(form("12,500 ብር"))?.price_santim).toBe(1_250_000);
    expect(birrToSantim("1,500 birr")).toBe(150_000);
    expect(birrToSantim("1.500")).toBeUndefined();
    expect(readFilters({ max: "1,500 ብር" }).max).toBe("1500");
    for (const max of ["1.500", "12,50"]) expect(readFilters({ max }).max, max).toBe(""); // and not 1 birr, or 12
    expect(listingRequest(form("12,50"))?.price_santim).toBe(0); // which the API refuses
    expect(birrToSantim("1500,5")).toBeUndefined();
  });

  it("is a field for an amount: a browser's own field for numbers takes no comma and says nothing useful", () => {
    for (const path of ["../components/SellerOfferRow.tsx", "../components/seller/SellerForms.tsx", "../components/seller/ListingForm.tsx", "../components/seller/DeliveryForm.tsx", "../components/admin/StaffActions.tsx"]) {
      expect(read(path), path).toContain("<BirrField");
      expect(read(path), path).not.toMatch(/Number\([^)]*(price|fee)[^)]*\)+ \* 100/);
    }
  });
});
