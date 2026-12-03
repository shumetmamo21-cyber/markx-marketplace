import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { apiErrorText } from "./i18n";
import { REPORT_ERRORS, reportTexts } from "./report";

describe("reportTexts", () => {
  it("gives a report form the words of every error a report can come back with, and no others", () => {
    for (const messages of [en, am]) {
      const t = reportTexts(messages);
      expect(Object.keys(t.apiErrors).sort()).toEqual([...REPORT_ERRORS].sort());
      for (const code of REPORT_ERRORS) {
        expect(messages.apiErrors[code]).toBeTruthy();
        expect(apiErrorText(t, code)).toBe(messages.apiErrors[code]);
      }
      // Any other code reads as the generic line.
      expect(apiErrorText(t, "cart_mixes_digital")).toBe(messages.apiErrors.unknown);
    }
  });

  it("gives every form on a page the same table, so the page carries it once", () => {
    expect(reportTexts(en).apiErrors).toBe(reportTexts(en, true).apiErrors);
    expect(reportTexts(am).apiErrors).not.toBe(reportTexts(en).apiErrors);
  });

  it("reports a shop's own listing as a listing", () => {
    expect(reportTexts(en, true).report.product).toBe(en.report.offer);
    expect(reportTexts(en).report).toBe(en.report);
    expect(reportTexts(en).reasons).toBe(en.labels.reportReason);
  });
});

describe("apiErrorText", () => {
  it("takes only the table's own words, never something every object has", () => {
    expect(apiErrorText(en, "constructor")).toBe(en.apiErrors.unknown);
    expect(apiErrorText(en, "toString")).toBe(en.apiErrors.unknown);
    expect(apiErrorText(en, "rate_limited")).toBe(en.apiErrors.rate_limited);
  });
});
