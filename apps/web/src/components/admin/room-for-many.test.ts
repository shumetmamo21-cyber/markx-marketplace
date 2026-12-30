// D-193: lists of the staff that go on with "more", and the drafts of one month sent together.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../../messages/am.json";
import en from "../../../messages/en.json";
import { askedMore } from "@/lib/more";
import { questionsAsked } from "../Questions";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}) }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
let may: string[] = [];
vi.mock("@/lib/session", () => ({ getMe: async () => ({ staff: { capabilities: may } }), getSignedIn: async () => null }));
const asked: { path: string; query: Record<string, unknown> }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string, init?: { params?: { query?: Record<string, unknown> } }) => {
    asked.push({ path, query: init?.params?.query ?? {} });
    const answer = answers[path];
    return answer === undefined ? { error: {}, response: { status: 500 } } : { data: answer, response: { status: 200 } };
  } }),
}));
const page = async (file: string, query: Record<string, string> = {}, lang = "en", params: Record<string, string> = {}) => {
  const Page = ((await import(/* @vite-ignore */ `../../app/[lang]/${file}/page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
  return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang, ...params }), searchParams: Promise.resolve(query) }))).replaceAll("&amp;", "&").replaceAll("&#x27;", "'");
};
const DESK = "admin/(desk)";
const times = <T,>(count: number, one: (n: number) => T): T[] => Array.from({ length: count }, (_, n) => one(n));
const AT = "2027-05-01T09:00:00Z";
const last = (path: string) => asked.filter((one) => one.path === path).at(-1)?.query;

beforeEach(() => {
  asked.length = 0;
  answers = {};
  may = ["approve_money", "manage_staff_and_settings"];
});

describe("a list that goes on", () => {
  it("asks for one more than it shows, more with each press, and never for less", () => {
    expect([undefined, "", "0", "x", "-4"].map((more) => askedMore(more, 100))).toEqual([100, 100, 100, 100, 100]);
    expect([askedMore("1", 100), askedMore(["3", "9"], 50)]).toEqual([200, 200]);
    // What an address asks for that somebody wrote: the API gives 20,000 at the most.
    expect(askedMore("99999999", 200) + 1).toBeLessThanOrEqual(20_000);
    expect([undefined, "50", "51", "150", "9999999"].map((more) => questionsAsked(more ?? ""))).toEqual([6, 50, 100, 150, 1000]);
  });

  const product = (n: number) => ({ id: `p${n}`, slug: `p-${n}`, name: `Product ${n}`, photo_count: 1, created_at: AT, proposed_by_seller_id: null });
  it("shows as many as were asked for, and leads on only where there are others", async () => {
    const PATH = "/api/v1/admin/catalog/products";
    answers[PATH] = times(201, product);
    const html = await page(`${DESK}/products`, { status: "draft" });
    expect(last(PATH)).toMatchObject({ limit: 201, status: "draft" });
    expect(html).toContain("Product 199");
    expect(html).not.toContain("Product 200");
    expect(html).toContain('href="/en/admin/products?status=draft&more=1"');
    answers[PATH] = times(200, product);
    expect(await page(`${DESK}/products`, { status: "draft" })).not.toContain("more=");
    await page(`${DESK}/products`, { more: "2" });
    expect(last(PATH)).toMatchObject({ limit: 601 });
  });

  it("goes on where one of the kinds of problems has others, and shows each of them", async () => {
    const PATH = "/api/v1/admin/orders/problems";
    const one = (kind: string) => (n: number) => ({ seller_order_id: `${kind}${n}`, order_code: `MX-${kind}${n}`, store_slug: "alpha", problem_type: kind, status: "open", opened_at: AT, decision_due_at: AT, stage: "staff" });
    // Of three kinds together more than a hundred, and of none too many: nothing follows.
    answers[PATH] = [...times(60, one("damaged")), ...times(50, one("paid_not_released"))];
    const all = await page(`${DESK}/problems`);
    expect(all).not.toContain("more=");
    expect(all.match(/data-|MX-[a-z_]+\d+/g)?.length).toBeGreaterThanOrEqual(110);
    answers[PATH] = [...times(60, one("damaged")), ...times(101, one("paid_not_released"))];
    expect(await page(`${DESK}/problems`)).toContain('href="/en/admin/problems?more=1"');
    answers[PATH] = times(101, one("damaged"));
    expect(await page(`${DESK}/problems`, { show: "between" })).toContain('href="/en/admin/problems?show=between&more=1"');
  });

  it("is there for the bills too, whose number the API says", async () => {
    answers["/api/v1/admin/bills"] = { bills: [], more: true, payment_details: null, due_days: 7, pause_after_days: 7 };
    expect(await page(`${DESK}/bills`, { status: "sent" })).toContain('href="/en/admin/bills?status=sent&more=1"');
    expect(last("/api/v1/admin/bills")).toEqual({ status: "sent", limit: 200 });
  });
});

describe("the drafts of one month", () => {
  const PATH = "/api/v1/admin/bills/drafts";
  const draft = (n: number, more: object = {}) => ({ id: `b${n}`, number: `10${n}`, shop_name: `Shop ${n}`, month: "2027-04-01", total_santim: 50_000, asks_santim: 50_000, own: false, ...more });
  const terms = { payment_details: "telebirr 0911 000 000", due_days: 7, pause_after_days: 7 };

  it("say how many they are and what they ask for in all, before anybody sends them", async () => {
    answers[PATH] = { ...terms, month: "2027-04-01", months: ["2027-04-01", "2027-05-01"], drafts: [draft(1), draft(2, { asks_santim: 20_000 }), draft(3, { asks_santim: 0 }), draft(4, { own: true })] };
    const html = await page(`${DESK}/bills/send`);
    // The reader's own shop is not among those that go out.
    expect(html).toContain("3 of 4 drafts for April 2027");
    expect(html).toContain("They ask for ETB 700 in all");
    expect(html).toContain("Send to the shops: 3");
    expect(html.match(/type="checkbox"/g)).toHaveLength(4);
    expect(html.match(/checked=""/g)).toHaveLength(3);
    expect(html).toContain(en.admin.draftsOwn);
    expect(html).toContain(en.admin.draftsNothing);
    expect(html).toContain('href="/en/admin/bills/send?month=2027-05-01"');
    expect(await page(`${DESK}/bills/send`, {}, "am")).toContain("ከ4 ውስጥ 3");
  });
  it("wait while nobody has written where shops pay, and lead there whoever may write it", async () => {
    answers[PATH] = { ...terms, payment_details: null, month: "2027-04-01", months: ["2027-04-01"], drafts: [draft(1)] };
    const html = await page(`${DESK}/bills/send`);
    expect(html).toContain(en.admin.draftsNowhere);
    expect(html).not.toContain("<form");
    expect(html).toContain("settings#billing.markx_payment_details");
    may = ["approve_money"];
    expect(await page(`${DESK}/bills/send`)).not.toContain("settings#");
    may = [];
    expect(await page(`${DESK}/bills/send`)).toContain(en.admin.notAllowed);
  });
  it("are led to from the list of drafts", async () => {
    answers["/api/v1/admin/bills"] = { bills: [{ id: "b1", number: "101", shop_name: "Shop 1", month: "2027-04-01", status: "draft", total_santim: 5, left_santim: 5, created_at: AT, lines: [] }], more: false, ...terms };
    expect(await page(`${DESK}/bills`, { status: "draft" })).toContain('href="/en/admin/bills/send"');
    expect(await page(`${DESK}/bills`)).not.toContain('href="/en/admin/bills/send"');
  });
});
