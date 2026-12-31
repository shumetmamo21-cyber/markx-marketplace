import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { EndedByStaff } from "@/components/DigitalPayPart";
import { nextActions } from "@/components/SellerOrderActions";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { cleanReference, copiedNumber, lastSaid, shownNumber } from "./digital-pay";
import { fill } from "./i18n";
import { describeNotification } from "./notifications";
import { BRAND, BRAND_AM } from "@/lib/brand";

const claim = { id: "c-1", method: "telebirr", reference: "TESTONLY01", claimed_at: "2026-12-23T08:00:00Z", answer: null, answered_at: null };
const payment = { can_end: false, ended_by_staff: false, can_answer_staff: false, answer_staff_days: 9, hold_back: null, pay_to: null, claims: [], can_claim: true, can_answer: false, can_report_problem: false, problem_opens_at: null, problem_reported_at: null, problem_text: null };

describe("paying for a digital item (D-132)", () => {
  it("shows a telebirr number as people type it, and copies it without spaces", () => {
    const telebirr = { kind: "telebirr" as const, account_number: "+251911000999" };
    expect(shownNumber(telebirr)).toBe("0911 000 999");
    expect(copiedNumber(telebirr)).toBe("0911000999");
    expect(shownNumber({ kind: "bank", account_number: "100020003000" })).toBe("100020003000");
    expect(shownNumber({ kind: "bank", account_number: null })).toBe("");
  });
  it("takes a reference as telebirr and the banks write it, and nothing else", () => {
    expect(cleanReference(" cd 12ab 34 ")).toBe("CD12AB34");
    expect(cleanReference("FT24/001.2-3_4")).toBe("FT24/001.2-3_4");
    for (const bad of ["", "AB1", "see http://x.example", "ከፍያለሁ", "A".repeat(41), "-ABC1"]) expect(cleanReference(bad), bad).toBeNull();
  });
  it("knows what the buyer said last and how the shop answered", () => {
    expect(lastSaid({ claims: [] })).toBe("nothing");
    expect(lastSaid({ claims: [claim] })).toBe("waiting");
    expect(lastSaid({ claims: [claim, { ...claim, answer: "not_received", answered_at: claim.claimed_at }] })).toBe("not_received");
  });
  it("lets a shop accept only once it has said where buyers pay, and answer only what was said", () => {
    const order = { delivery_method: "digital", paid_at: null, problem: null };
    expect(nextActions({ ...order, status: "placed", where_to_pay_missing: true })).toEqual(["decline"]);
    expect(nextActions({ ...order, status: "placed", where_to_pay_missing: false })).toEqual(["confirm", "decline"]);
    expect(nextActions({ ...order, status: "confirmed", digital_payment: payment })).toEqual(["release"]);
    expect(nextActions({ ...order, status: "confirmed", digital_payment: { ...payment, claims: [claim], can_answer: true } })).toEqual(["release", "unpaid"]);
    expect(nextActions({ ...order, status: "confirmed", digital_payment: { ...payment, claims: [{ ...claim, answer: "not_received" as const }], can_end: true } })).toEqual(["release", "endUnpaid"]);
  });
  it("says how long an answer is read only while one is (D-137)", () => {
    for (const t of [en, am]) {
      const says = (can_answer_staff: boolean, ended_by_staff = true) => renderToStaticMarkup(createElement(EndedByStaff, { payment: { ended_by_staff, can_answer_staff, answer_staff_days: 9 }, t }));
      expect(says(true)).toContain(fill(t.digitalPay.staffEnded, { days: 9 }));
      expect(says(true)).toMatch(/9 (days|ቀናት)/);
      expect(says(false)).toContain(t.digitalPay.staffEndedOver);
      expect(says(false)).not.toMatch(/\b[79]/);
      expect(says(false, false)).toBe("");
    }
  });
  it(`says in both languages that ${BRAND} holds no money, and to look for the name`, () => {
    expect(en.digitalPay.helpLead).toContain(`${BRAND} never holds your money`);
    expect(am.digitalPay.helpLead).toContain(`${BRAND_AM} ገንዘብዎን ፈጽሞ አይይዝም`);
    expect(en.digitalPay.buyerSaidDo).toContain("Look in your own telebirr or bank account");
    expect(am.digitalPay.buyerSaidDo).toContain("የራስዎን የቴሌብር ወይም የባንክ ሂሳብ ይመልከቱ");
    expect(Object.keys(am.digitalPay)).toEqual(Object.keys(en.digitalPay));
  });
  it("leads the message about changed details to the page where they are put right", () => {
    expect(describeNotification(en, "en", { template: "seller.payment_details_changed", params: { seller_id: "s-1" } }).href).toBe("/en/seller/s-1/buyers-pay");
  });
});
