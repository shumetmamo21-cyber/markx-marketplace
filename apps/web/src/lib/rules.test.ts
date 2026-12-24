import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { fill } from "./i18n";
import { describeNotification } from "./notifications";
import { listingRules, type Rules, staffRules } from "./rules";

const RULES = { photos_at_most: 31, made_to_order_days_at_most: 32, document_link_minutes: 33, export_days_at_most: 34, telegram_proof_minutes: 35, wrong_checks_days: 36, digital_look_again_days: 37 } as Rules;

describe("older texts take their numbers from the rules (D-145)", () => {
  it("puts each number where it belongs, in both languages", () => {
    for (const t of [en, am]) {
      const l = listingRules(t.listings, RULES);
      expect(l.photosHint).toMatch(/\b31\b/);
      expect(l.madeToOrderDays).toMatch(/\b32\b/);
      const a = staffRules(t.admin, RULES);
      expect(a.viewDocument).toMatch(/33 ?(minutes|ደቂቃ)/);
      expect(a.exportsLead).toMatch(/34 (days|ቀናት)/);
      expect(a.accountsThroughTelegram).toMatch(/35 (minutes|ደቂቃ)/);
      expect(fill(a.accountsWrongChecks, { count: 5 })).toMatch(/36 (days|ቀናት).*5/);
      expect(a.reportLookNote).toMatch(/37 (days|ቀናት)/);
      for (const text of [l.photosHint, l.madeToOrderDays, a.viewDocument, a.exportsLead, a.accountsThroughTelegram, a.reportLookNote]) expect(text).not.toMatch(/[{}]/);
    }
  });

  it("makes no number up when the rules did not arrive", () => {
    expect(listingRules(en.listings, undefined).photosHint).toContain("up to –");
  });

  it("leaves no number of minutes, days or photos in a text, but those with no room or no rule", () => {
    // The account page is full (telegramOff, account), checkout too; an answer of the API
    // (apiErrors) has words only; and "problemSent" is shown on no page.
    const kept = /^(checkout\.next|orders\.problemSent|apiErrors\.|telegramOff\.|account\.)/;
    const number = /(?:\b\d+|\bone|\btwo|\bthree|\bfour|\bfive|\bsix|\bseven|\bten|\bthirty|\bninety) (?:minutes?|days?|hours?|photos?)\b|(?:\b\d+|አንድ|ሁለት|ሦስት|ሶስት|አምስት|ሰባት|አሥር|ሰላሳ) ?(?:ደቂቃ|ቀናት|ቀን|ሰዓት|ፎቶዎች)/i;
    const walk = (part: object, path: string): string[] => Object.entries(part).flatMap(([key, value]) => (typeof value === "string" ? (number.test(value) ? [`${path}${key}`] : []) : walk(value, `${path}${key}.`)));
    for (const t of [en, am]) expect(walk(t, "").filter((name) => !kept.test(name) && !OTHER.includes(name))).toEqual([]);
  });

  it("says for how many days staff may be answered, also for a message from before", () => {
    const message = (params: Record<string, unknown>) => describeNotification(en, "en", { template: "order.ended_by_staff", params: { order_code: "MX-1", ...params } }).text;
    expect(message({ days: 9 })).toContain("for 9 days");
    expect(message({})).toContain("for 7 days");
  });
});

// Not a number that somebody changes: "at least one photo", "usually within a minute".
const OTHER = ["admin.photoNeeded", "listings.photosHint", "listings.publishedSoon", "store.confirmTimeFast", "guide.product4"];
