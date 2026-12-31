// D-189: more time for a bill and what stops a shop's new orders, as the shop reads it; the shop whose
// goods are often wrong, and the way to its problems; and a field for an amount.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { billStage } from "@/lib/bills";
import type { Messages } from "@/lib/i18n";
import { birrProblem } from "./BirrField";
import { MoreTime } from "./BillPaid";
import { PaymentTerms } from "./BillView";
import { BRAND } from "@/lib/brand";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}) }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
const asked: { path: string; query: Record<string, unknown> }[] = [];
let answer: unknown;
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string, init?: { params?: { query?: Record<string, unknown> } }) => {
    asked.push({ path, query: init?.params?.query ?? {} });
    return { data: answer, response: { status: 200 } };
  } }),
}));
const page = async (file: string, query: Record<string, string> = {}, lang = "en") => {
  const Page = ((await import(/* @vite-ignore */ `../app/[lang]/admin/(desk)/${file}/page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
  return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang }), searchParams: Promise.resolve(query) })));
};
const SHOP = "0193a7c2-0000-7000-8000-000000000001";
const read = (bill: object, rule = true, lang: "en" | "am" = "en") => renderToStaticMarkup(createElement("div", null, MoreTime({ bill: { status: "sent", paused_at: null, saying_holds_pause: true, more_time: [], ...bill } as never, lang, t: (lang === "am" ? am : en) as unknown as Messages, rule })));

/** Without the apostrophe, which a page writes in its own way. */
const HOLDS = en.billPay.moreTimeHolds.split("shop's")[0];

beforeEach(() => {
  asked.length = 0;
  vi.useFakeTimers({ now: new Date("2027-05-10T09:00:00Z") });
  return () => vi.useRealTimers();
});

describe("a bill for which staff gave more time", () => {
  const given = { more_time: [{ until: "2027-05-20", words: "Until your new goods sell.", at: "2027-05-09T09:00:00Z" }, { until: "2027-05-12", words: "Older.", at: "2027-05-01T09:00:00Z" }] };

  it(`says until when and what ${BRAND} wrote, the newest alone, and until that day is over`, () => {
    const html = read(given);
    expect(html).toContain("You have more time for this bill: until 20 May 2027.");
    expect(html).toContain(`${BRAND} wrote: Until your new goods sell.`);
    expect(html).toContain(HOLDS);
    expect(html).not.toContain("Older.");
    expect(read(given, true, "am")).toContain("ተጨማሪ ጊዜ አለዎት");
    vi.setSystemTime(new Date("2027-05-20T20:59:00Z")); // the last minute of that day in Addis Ababa
    expect(read(given)).toContain("data-more-time");
    vi.setSystemTime(new Date("2027-05-20T21:00:00Z"));
    expect(read(given)).toBe("<div></div>");
  });

  it("says nothing of the orders of a shop that may be closed, and nothing once it is paid", () => {
    expect(read(given, false)).not.toContain(HOLDS);
    expect(read({ ...given, paused_at: "2027-05-01T05:00:00Z" }, false)).not.toContain("data-bill-stops");
    expect(read({ ...given, status: "paid" })).toBe("<div></div>");
  });
});

describe("a bill that stops the shop's new orders", () => {
  it("says since when, and what starts them again; not the press that would not", () => {
    const html = read({ paused_at: "2027-05-01T05:00:00Z" });
    expect(html).toContain("since 1 May 2027. They go on once what is left is paid.");
    expect(html).toContain(en.billPay.stopsSay);
    const two = read({ paused_at: "2027-05-01T05:00:00Z", another_stops: true });
    expect(two).toContain("They go on once all of them are paid.");
    expect(two).not.toContain(en.billPay.stopsSay);
    expect(read({ paused_at: "2027-05-01T05:00:00Z", saying_holds_pause: false })).not.toContain(en.billPay.stopsSay);
  });
});

describe("a shop whose goods are often wrong", () => {
  const shop = { seller_id: SHOP, store_name: "Alpha", contact_phone: "+251911000001", owner_name: "Almaz", owner_on_telegram: true, hidden: 0, soon: 0, first_day: null, hidden_from: null, told_on: null, questions: 0 };

  it("stands in “Shops to call” with its numbers and the way to its problems", async () => {
    answer = { limit_days: 14, soon_days: 3, more: false, wrong_goods_days: 30, shops: [{ ...shop, wrong_goods: { delivered: 14, all_back: 1, part_back: 2, another_piece: 4, given_back_santim: 2_250_000 } }, { ...shop, seller_id: "b", questions: 2, questions_since: "2027-05-01T09:00:00Z" }] };
    const html = await page("shops-to-call");
    expect(html).toContain("Of the 14 orders that it handed over in the last 30 days, 7 ended with money back or another piece: all the money 1, a part 2, another piece 4. Given back: ETB 22,500.");
    expect(html).toContain(`href="/en/admin/problems?shop=${SHOP}"`);
    expect(html.match(/data-wrong-goods/g)).toHaveLength(1);
    expect(await page("shops-to-call", {}, "am")).toContain("14 ትዕዛዞች ውስጥ 7 ትዕዛዞች");
  });

  it("has all its problems on one page, with how each ended", async () => {
    const one = { seller_order_id: "1", order_code: "MX-ACDEFG", store_slug: "alpha", store_name: "Alpha", problem_type: "damaged", status: "resolved", opened_at: "2027-05-01T09:00:00Z", decision_due_at: "2027-05-05T09:00:00Z", stage: "done", ended_at: "2027-05-04T09:00:00Z", given_back_santim: 30_000 };
    answer = [{ ...one, seller_order_id: "2", stage: "shop", decision: null, ended_at: null, given_back_santim: 0, act_by: "2027-05-12T09:00:00Z" }, { ...one, decision: "part_back" }, { ...one, seller_order_id: "3", decision: "another_piece", given_back_santim: 0 }];
    const html = await page("problems", { shop: SHOP });
    expect(asked).toEqual([{ path: "/api/v1/admin/orders/problems", query: { limit: 101, seller_id: SHOP } }]);
    for (const part of ["All problems of Alpha", "Ended on 4 May 2027 with a part of the money back: ETB 300.", "Ended on 4 May 2027 with another piece.", "The shop answers until"]) expect(html).toContain(part);
    answer = [];
    expect(await page("problems", { shop: SHOP })).toContain(en.admin.noProblemsOfShop);
    // Anything else in the address is the usual list.
    expect(await page("problems", { shop: "nonsense" })).toContain(en.admin.problemsTitle);
    expect(asked.at(-1)?.query).toEqual({ limit: 101, between_them: false });
  });
});

describe("a field for an amount of birr", () => {
  it("says how to write what it cannot read, and takes nothing for a delivery alone", () => {
    const words = en.apiErrors;
    for (const typed of ["", " ", "1,500", "1500 ብር", "1"]) expect(birrProblem(typed, words, false), typed).toBe("");
    for (const typed of ["1.500", "abc", "15 00", "12,50", "1፣5"]) expect(birrProblem(typed, words, true), typed).toBe(words.amount_unclear);
    expect([birrProblem("0", words, false), birrProblem("0.50", words, false), birrProblem("0", words, true)]).toEqual([words.amount_least, words.amount_least, ""]);
  });
});

describe("the last day of the time that staff gave", () => {
  it("is not called past its day", () => {
    const bill = { status: "sent" as const, total_santim: 5, due_at: "2027-05-10T05:00:00Z" };
    const now = new Date("2027-05-10T09:00:00Z");
    // On its day it is not past its day (D-201), and from midnight in Addis Ababa it is.
    expect(billStage(bill, now)).toBe("due");
    expect(billStage(bill, new Date("2027-05-10T20:59:59Z"))).toBe("due");
    expect(billStage(bill, new Date("2027-05-10T21:00:00Z"))).toBe("overdue");
    expect(billStage({ ...bill, more_time: [{ until: "2027-05-10" }] }, now)).toBe("due");
    expect(billStage({ ...bill, more_time: [{ until: "2027-05-10" }] }, new Date("2027-05-10T21:00:00Z"))).toBe("overdue");
  });
});

describe("the day from which a bill stops new orders", () => {
  it("stands on the bill's page in place of the general rule, and nothing of a shop that may be closed", () => {
    const terms = { payment_details: null, pause_after_days: 7 };
    const shown = (more: object) => renderToStaticMarkup(PaymentTerms({ terms, t: en as unknown as Messages, ...more }));
    expect(shown({})).toContain("7 days later");
    expect(shown({ stops: "from that day" })).toContain("from that day");
    expect(shown({ stops: "from that day" })).not.toContain("7 days later");
    expect(shown({ stops: "from that day", rule: false })).not.toContain("from that day");
    expect(en.billPay.stopsFrom).toContain("still unpaid on {date}");
  });
});
