import { describe, expect, it } from "vitest";

import { allFree, billStage, birrToSantim, feeLine, formatMonth, formatRate, lastFreeDay, firstPaidBill, percentToBps, stillFree } from "./bills";
import { BRAND } from "@/lib/brand";

describe(`${BRAND}'s fee and monthly bills (D-116)`, () => {
  it("shows a rate as a percentage", () => {
    expect(formatRate(300)).toBe("3%");
    expect(formatRate(250)).toBe("2.5%");
    expect(formatRate(0)).toBe("0%");
    expect(formatRate(1_234)).toBe("12.34%");
  });

  it("names a bill's month in both languages", () => {
    expect(formatMonth("2026-11-01", "en")).toBe("November 2026");
    expect(formatMonth("2026-11-01", "am")).toMatch(/2026/);
    expect(formatMonth("2026-11-01", "am")).toMatch(/[ሀ-፿]/);
    expect(formatMonth("2026-13-01", "en")).toBe("2026-13-01");
    expect(formatMonth("November", "en")).toBe("November");
  });

  it("reads the rate staff type, refusing a slip of the finger", () => {
    expect(percentToBps("3")).toBe(300);
    expect(percentToBps(" 2.5 % ")).toBe(250);
    expect(percentToBps("2,75")).toBe(275);
    expect(percentToBps("0")).toBe(0);
    expect(percentToBps("20")).toBe(2_000);
    expect(percentToBps("30")).toBeNull(); // 30%, not 3%
    expect(percentToBps("")).toBeNull();
    expect(percentToBps("-1")).toBeNull();
    expect(percentToBps("3.125")).toBeNull();
    expect(percentToBps("three")).toBeNull();
  });

  it("reads the maximum per order in whole birr; empty is none", () => {
    expect(birrToSantim("1500")).toBe(150_000);
    expect(birrToSantim("1,500")).toBe(150_000);
    expect(birrToSantim("")).toBeNull();
    expect(birrToSantim("0")).toBeUndefined();
    expect(birrToSantim("12.50")).toBeUndefined();
    expect(birrToSantim("2000000")).toBeUndefined();
    // A decimal comma is no thousand (D-177).
    expect(birrToSantim("100,50")).toBeUndefined();
    expect(birrToSantim("1,500,0")).toBeUndefined();
  });

  it("tells where a bill stands", () => {
    const now = new Date("2026-12-20T09:00:00Z");
    expect(billStage({ status: "draft", total_santim: 55_500 }, now)).toBe("draft");
    expect(billStage({ status: "sent", total_santim: 55_500, due_at: "2026-12-29T09:00:00Z" }, now)).toBe("due");
    expect(billStage({ status: "sent", total_santim: 55_500, due_at: "2026-12-15T09:00:00Z" }, now)).toBe("overdue");
    expect(billStage({ status: "sent", total_santim: -55_500, due_at: "2026-12-15T09:00:00Z" }, now)).toBe("nothing");
    expect(billStage({ status: "paid", total_santim: 55_500, due_at: "2026-12-15T09:00:00Z" }, now)).toBe("paid");
  });

  it("says what the fee on an order is before the shop accepts, and after", () => {
    const placed = { status: "placed", estimated_fee_santim: 55_500, fee_santim: null, fee_rate_bps: 300, fee_status: "estimate" };
    expect(feeLine(placed)).toEqual({ kind: "estimate", amount: 55_500 });
    expect(feeLine({ ...placed, status: "completed", fee_santim: 55_500, fee_status: "charged" })).toEqual({ kind: "charged", amount: 55_500 });
    expect(feeLine({ ...placed, status: "completed", fee_santim: 55_500, fee_status: "reversed" })).toEqual({ kind: "reversed", amount: 55_500 });
    expect(feeLine({ ...placed, status: "declined", fee_status: "none" })).toEqual({ kind: "none", amount: 0 });
    expect(feeLine({ ...placed, estimated_fee_santim: 0, fee_rate_bps: 0 })).toEqual({ kind: "free", amount: 0 });
  });
});

describe("Founding shops' free months (D-117)", () => {
  const placed = { status: "placed", estimated_fee_santim: 0, fee_santim: null, fee_rate_bps: 300, fee_status: "estimate" };
  const until = "2027-03-09T21:00:00Z"; // 10 March 2027, 00:00 in Addis Ababa

  it("shows a fee of 0 before the shop accepts, the day the free months end and the fee after them", () => {
    expect(feeLine({ ...placed, fee_free_until: until, fee_after_free_santim: 55_500 })).toEqual({ kind: "founding", amount: 0, freeUntil: until, after: 55_500 });
  });

  it("says a sale completed in the free months was free, and charges what a later one paid", () => {
    expect(feeLine({ ...placed, status: "completed", fee_santim: 0, fee_status: "charged", fee_free_until: until })).toEqual({ kind: "foundingFree", amount: 0, freeUntil: until });
    expect(feeLine({ ...placed, status: "completed", fee_santim: 55_500, fee_status: "charged", fee_free_until: null })).toEqual({ kind: "charged", amount: 55_500 });
    expect(feeLine({ ...placed, estimated_fee_santim: 55_500, fee_free_until: null, fee_after_free_santim: null })).toEqual({ kind: "estimate", amount: 55_500 });
  });

  it("names the last free day in Addis Ababa", () => {
    expect(lastFreeDay(until)).toBe("2027-03-09");
    expect(lastFreeDay("2027-02-28T21:00:00Z")).toBe("2027-02-28"); // free through 28 February
  });

  it("knows whether the free months still run", () => {
    expect(stillFree(until, new Date("2027-03-09T20:59:00Z"))).toBe(true);
    expect(stillFree(until, new Date("2027-03-09T21:00:00Z"))).toBe(false);
  });

  it("tells a bill of free sales from one that carries a credit", () => {
    expect(allFree({ total_santim: 0, reversals_santim: 0, credit_santim: 0, free_sales: 2 })).toBe(true);
    expect(allFree({ total_santim: 63_000, reversals_santim: 0, credit_santim: 0, free_sales: 1 })).toBe(false);
    expect(allFree({ total_santim: 0, reversals_santim: 55_500, credit_santim: 0, free_sales: 1 })).toBe(false);
    expect(allFree({ total_santim: -55_500, reversals_santim: 0, credit_santim: 55_500, free_sales: 0 })).toBe(false);
  });
});

// What a shop reads before its first bill (D-206).
describe("the first bill with something to pay", () => {
  it("is counted from the first day that is no longer free, also at the end of a month and of a year", () => {
    // Each `freeUntil` is midnight in Addis Ababa, three hours before that of the world's clock.
    for (const [freeUntil, lastFree, comes] of [
      ["2027-03-31T21:00:00Z", "2027-03-31", "2027-05-01"], // the first paid sale is one of April
      ["2027-04-01T21:00:00Z", "2027-04-01", "2027-05-01"],
      ["2027-02-28T21:00:00Z", "2027-02-28", "2027-04-01"],
      ["2027-11-30T21:00:00Z", "2027-11-30", "2028-01-01"],
      ["2027-12-30T21:00:00Z", "2027-12-30", "2028-01-01"],
      ["2027-12-31T21:00:00Z", "2027-12-31", "2028-02-01"],
      // A shop approved at noon: what is sold on the last morning is free, and in the afternoon it is not.
      ["2027-03-31T09:00:00Z", "2027-03-31", "2027-04-01"],
    ] as const) {
      expect(lastFreeDay(freeUntil), freeUntil).toBe(lastFree);
      expect(firstPaidBill(freeUntil), freeUntil).toBe(comes);
    }
  });
});
