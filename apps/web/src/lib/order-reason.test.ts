import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { reasonText } from "./order-reason";
import { BRAND } from "@/lib/brand";

// D-124: no code of MarkX's own stands on an order page.

describe("why an order ended", () => {
  it(`is said in the page's language when ${BRAND} noted it`, () => {
    expect(reasonText(en, "no_answer_in_time")).toBe("The shop did not answer in time");
    expect(reasonText(am, "no_answer_in_time")).toBe("ሱቁ በጊዜው መልስ አልሰጠም");
    for (const code of ["cancelled_by_buyer", "no_answer_in_time", "fulfilment_hold_expired", "payment_not_received", ...Object.keys(en.problemType), ...Object.keys(en.decision)]) {
      for (const words of [reasonText(en, code), reasonText(am, code)]) {
        expect(words, code).toBeTruthy();
        expect(words, code).not.toMatch(/_/);
      }
      expect(reasonText(am, code), code).not.toBe(reasonText(en, code));
    }
  });
  it("is what the shop or the buyer wrote otherwise", () => {
    expect(reasonText(en, "  Sold out since this morning. ")).toBe("Sold out since this morning.");
    expect(reasonText(en, "constructor")).toBe("constructor");
  });
  it("is nothing when nothing was noted", () => {
    for (const none of [null, undefined, "", "   "]) expect(reasonText(en, none)).toBeNull();
  });
});
