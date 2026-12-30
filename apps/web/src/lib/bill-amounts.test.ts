import { describe, expect, it } from "vitest";

import en from "../../messages/en.json";
import { sayPaidWords } from "./bill-pay-words";
import { amountToSantim, billStage, santimAsTyped } from "./bills";
import type { Messages } from "./i18n";

describe("an amount of money as people type it (D-175)", () => {
  it("is read to the santim", () => {
    for (const [typed, santim] of [
      ["555", 55_500], [" 555.5 ", 55_550], ["555.50", 55_550], ["0.01", 1], ["1,200", 120_000], ["1,234,567.89", 123_456_789], ["555,50", 55_550], ["12 000", 1_200_000], ["1.10", 110],
    ] as const) expect(amountToSantim(typed), typed).toBe(santim);
  });

  it("is refused when it is none", () => {
    for (const typed of ["", "0", "0.00", "-5", "twelve", "5.555", "1.2.3", "5 dollars", "1e3", "123456789", "٥٥"]) expect(amountToSantim(typed), typed).toBeNull();
  });

  it("stands in the form as it would be typed, and comes back the same", () => {
    for (const santim of [1, 110, 55_500, 55_550, 123_456_789]) expect(amountToSantim(santimAsTyped(santim))).toBe(santim);
    expect([santimAsTyped(55_500), santimAsTyped(55_550)]).toEqual(["555", "555.50"]);
  });
});

describe("where a bill stands", () => {
  it("is being looked at while the shop's word waits, also past its due day and once it is paid", () => {
    const bill = { status: "sent" as const, total_santim: 5, due_at: "2020-01-01T00:00:00Z" };
    expect(billStage(bill)).toBe("overdue");
    expect(billStage({ ...bill, claim: { id: "c" } })).toBe("looking");
    expect(billStage({ ...bill, status: "paid", claim: { id: "c" } })).toBe("looking");
    expect(billStage({ ...bill, status: "paid", claim: null })).toBe("paid");
  });
});

it("the form sends only its own words along", () => {
  const words = sayPaidWords(en as Messages);
  expect(Object.keys(words)).toEqual(["billPay", "apiErrors"]);
  expect(words.apiErrors.bill_claims_used_up).toContain("too many times");
  expect(Object.keys(words.apiErrors).length).toBeLessThan(20);
});
