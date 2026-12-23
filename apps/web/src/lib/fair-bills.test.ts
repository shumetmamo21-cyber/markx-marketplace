// Fair bills, and an address that comes back to its owner (D-131). Every test
// here fails on the code before D-131.
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";

const ETHIOPIC = /[ሀ-፿]/;
const read = (path: string) => readFileSync(join(__dirname, "..", path), "utf8");

describe("a bill of an earlier shop comes first (D-131)", () => {
  it("says so in place of the application, with what is owed and how to pay", () => {
    const page = read("app/[lang]/seller/page.tsx");
    expect(page.indexOf("{owed ? (")).toBeGreaterThan(0);
    expect(page.indexOf("{owed ? (")).toBeLessThan(page.indexOf("eligibility.may_apply ? ("));
    expect(page).toContain("<OwedBills");
    expect(read("components/OwedBills.tsx")).toContain("<PaymentTerms");
    // A closed shop's own page has them too: the message about a bill leads there.
    expect(read("app/[lang]/seller/[sellerId]/layout.tsx")).toContain("<OwedBills");
    // And so does an application that was begun before the bill came.
    const applying = read("app/[lang]/seller/[sellerId]/page.tsx");
    expect(applying.indexOf("<OwedBills")).toBeGreaterThan(0);
    expect(applying.indexOf("<OwedBills")).toBeLessThan(applying.indexOf("<SubmitApplicationForm"));
  });

  it("has every word in both languages", () => {
    for (const key of ["owesTitle", "owesLead", "owesThen", "owesClosed"] as const) {
      expect(en.seller[key], key).toBeTruthy();
      expect(am.seller[key], key).toMatch(ETHIOPIC);
    }
    expect(en.apiErrors.earlier_bill_unpaid).toContain("Pay it first");
    expect(am.apiErrors.earlier_bill_unpaid).toMatch(ETHIOPIC);
  });
});

describe("what staff see of an application (D-131)", () => {
  it("shows the earlier shops before the decision, and says to tell nobody", () => {
    const page = read("app/[lang]/admin/(desk)/sellers/[id]/page.tsx");
    expect(page.indexOf("<EarlierShops")).toBeGreaterThan(0);
    expect(page.indexOf("<EarlierShops")).toBeLessThan(page.indexOf("<SellerDecision"));
    expect(en.admin.earlierLead).toContain("tell the applicant nothing");
    const words = Object.keys(en.admin).filter((key) => key.startsWith("earlier")) as (keyof typeof en.admin)[];
    expect(words.length).toBeGreaterThan(12);
    for (const key of words) {
      expect(am.admin[key as keyof typeof am.admin], key).toMatch(ETHIOPIC);
      const holes = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
      expect(holes(String(am.admin[key as keyof typeof am.admin])), key).toEqual(holes(String(en.admin[key])));
    }
  });

  it("“Forgot password?” says that an unused account's address gets a link too", () => {
    expect(en.email.wayEmailText).toContain("not used for anything yet");
    expect(en.email.linkAsked).toContain("not used for anything yet");
    expect(am.email.linkAsked).toMatch(ETHIOPIC);
  });
});
