import { describe, expect, it } from "vitest";

import { billStage, birrToSantim, feeLine, formatMonth, formatRate, percentToBps } from "./bills";

describe("MarkX's fee and monthly bills (D-116)", () => {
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
