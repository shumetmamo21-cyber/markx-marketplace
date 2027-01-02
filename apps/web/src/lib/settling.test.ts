import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { amountToSantim, feeLine, shopKeeps } from "./bills";
import type { Messages } from "./i18n";
import { ANSWER_HOURS, endText, offerText, type Problem, shopProblemWords, SILENT_DAYS, until, wishText, wrongGoods } from "./settling";

const both = [["en", en], ["am", am]] as [("en" | "am"), Messages][];
const offer = (over: object = {}) => ({ number: 1, way: "part_back", amount_santim: 700_000, goods_back: false, reason: null, offered_at: "2026-12-03T09:00:00Z", ...over }) as NonNullable<Problem["offer"]>;
const problem = (over: object = {}) => ({ stage: "buyer", wish: "part_back", goods: [{ order_item_id: "a", quantity: 1 }], offer: offer(), answer_due_at: "2026-12-04T09:00:00Z", decision_due_at: "2026-12-06T09:00:00Z", do_by: "2026-12-08T09:00:00Z", said_done_at: "2026-12-05T09:00:00Z", decision: null, ...over }) as unknown as Problem;

describe("how a problem is settled, in words (D-176)", () => {
  it("counts the same hours and days as the API", () => {
    const api = readFileSync(fileURLToPath(new URL("../../../api/markx/orders/settling.py", import.meta.url)), "utf8");
    expect(api).toContain(`ANSWER_WITHIN = timedelta(hours=${ANSWER_HOURS})`);
    expect(api).toContain(`SILENT_AFTER = timedelta(days=${SILENT_DAYS})`);
  });

  it("says what the buyer gets, and of digital goods in words that fit", () => {
    expect(offerText(offer(), false, "en", en)).toBe("ETB 7,000 back");
    expect(offerText(offer({ way: "all_back" }), false, "en", en)).toContain("with the delivery");
    expect(offerText(offer({ way: "all_back" }), true, "en", en)).not.toContain("delivery");
    expect(offerText(offer({ way: "another_piece", amount_santim: null }), true, "en", en)).toBe("another file or key");
    expect(wishText("another_piece", true, en)).toBe("Another file or key");
    for (const [lang, t] of both) for (const way of ["another_piece", "part_back", "all_back"]) expect(offerText(offer({ way }), false, lang, t)).not.toMatch(/[{}]|undefined/);
  });

  it("says until when somebody has to act, three days after a question to the buyer", () => {
    expect(until(problem({ stage: "shop" }), "en")).toContain("4 Dec 2026");
    expect(until(problem({ stage: "buyer" }), "en")).toContain("6 Dec 2026");
    expect(until(problem({ stage: "doing" }), "en")).toContain("8 Dec 2026");
    expect(until(problem({ stage: "check" }), "en")).toContain("8 Dec 2026");
    expect(until(problem({ stage: "staff" }), "en")).toContain("6 Dec 2026");
    // The day that MarkX gives goes before one of the page's own (D-181): the way to another town is on it.
    for (const stage of ["buyer", "check"] as const) expect(until(problem({ stage, silent_at: "2026-12-11T09:00:00Z" }), "en")).toContain("11 Dec 2026");
  });

  it("says how it ended, also of a problem that was decided before there were offers", () => {
    const done = (over: object) => endText(problem({ stage: "done", ...over }), false, "en", en, en.decision);
    expect(done({ decision: "part_back" })).toBe("How it ended: ETB 7,000 back");
    expect(done({ decision: "no_action" })).toContain(en.decision.no_action);
    expect(done({ decision: "seller_refunded", offer: null })).toContain(en.decision.seller_refunded);
  });

  it("names the goods that are wrong, and sends a shop's forms their own words only", () => {
    expect(wrongGoods(problem(), [{ id: "a", title: "Phone", variant_label: "Black", quantity: 2, unit: "piece" }], "en", {})).toBe("1 × Phone (Black)");
    // Three kilos are not three pieces (D-215).
    expect(wrongGoods(problem(), [{ id: "a", title: "Coffee", quantity: 2, unit: "kilo" }], "en", en.units)).toBe("1 kilo Coffee");
    for (const [, t] of both) {
      const words = shopProblemWords(t);
      expect(Object.values(words).every((one) => one.trim())).toBe(true);
      expect(JSON.stringify(words).length).toBeLessThan(JSON.stringify(t.settle).length * 0.6);
    }
  });

  it("reads staff's part of the money to the cent, as the shop's own (D-177)", () => {
    const form = readFileSync(fileURLToPath(new URL("../components/admin/StaffActions.tsx", import.meta.url)), "utf8");
    expect(form).toContain('decision === "part_back" ? amountToSantim(');
    expect(amountToSantim("100,50")).toBe(100_50);
    expect(amountToSantim("3000.33")).toBe(3_000_33);
    expect(amountToSantim("3,000")).toBe(3_000_00);
  });

  it("promises the shop no sum while a problem is open (D-177)", () => {
    const open = { status: "disputed", estimated_fee_santim: 533_33, fee_rate_bps: 300, total_santim: 17_927_77 };
    expect(feeLine(open).kind).toBe("open");
    expect(shopKeeps(open)).toBeNull();
    // Where no fee comes at all, it says so with a problem too.
    const founding = { ...open, estimated_fee_santim: 0, fee_free_until: "2027-03-09T21:00:00Z", fee_after_free_santim: 533_33 };
    expect(feeLine(founding).kind).toBe("founding");
    expect(feeLine({ ...open, estimated_fee_santim: 0, fee_rate_bps: 0 }).kind).toBe("free");
    expect(shopKeeps(founding)).toBeNull();
    expect(shopKeeps({ ...open, status: "delivered" })).toBe(17_927_77 - 533_33);
  });
});
