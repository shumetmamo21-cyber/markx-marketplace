// D-155: a shop that was closed while its application waited stands among the closed shops, not
// among those that wait; and a form whose rules changed reads its page again.
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import { SENDS, STANDS } from "@/lib/api/examples.test.data";
import en from "../../messages/en.json";
import { BRAND } from "@/lib/brand";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}) }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
const asked: { path: string; query: Record<string, unknown> }[] = [];
let answers: (path: string, query: Record<string, unknown>) => unknown = () => undefined;
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string, init?: { params?: { query?: Record<string, unknown> } }) => {
    const query = init?.params?.query ?? {};
    asked.push({ path, query });
    const data = answers(path, query);
    return { data, response: { status: data === undefined ? 404 : 200 } };
  } }),
}));
const page = async (file: string, params: object, query: Record<string, string> = {}) => {
  const Page = ((await import(/* @vite-ignore */ `../app/[lang]/${file}/page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
  return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang: "en", ...params }), searchParams: Promise.resolve(query) })));
};
const ID = (n: number) => `0193a7c2-0000-7000-8000-${String(n).padStart(12, "0")}`;
const shop = (n: number, review_state: string, status = "closed") => ({ id: ID(n), trade_name: `Shop ${n}`, legal_name: "Somebody", status, review_state, submitted_at: null });

beforeEach(() => {
  asked.length = 0;
});

describe("the staff's applications", () => {
  it("say how each closed shop ended, the newest first, page by page", async () => {
    answers = (_, query) => (query.after ? [shop(1, "approved")] : [shop(60, "pending"), shop(59, "needs_documents"), shop(58, "rejected"), ...Array.from({ length: 48 }, (_unused, n) => shop(57 - n, "approved"))]);
    const html = await page("admin/(desk)/sellers", {}, { show: "closed" });
    expect(asked).toEqual([{ path: "/api/v1/admin/sellers", query: { status: "closed", newest_first: true, limit: 51, after: undefined } }]);
    expect(html.match(new RegExp(String.raw`Closed before ${BRAND} decided`, "g"))).toHaveLength(2);
    expect(html).not.toContain(en.labels.reviewState.pending);
    expect(html).toContain(en.labels.reviewState.rejected);
    expect(html.match(/<li>/g)!.length).toBeGreaterThanOrEqual(50);
    expect(html).toContain(`href="/en/admin/sellers?show=closed&amp;after=${ID(11)}"`);
    expect(await page("admin/(desk)/sellers", {}, { show: "closed", after: ID(11) })).not.toContain("after=");
    answers = () => [];
    expect(await page("admin/(desk)/sellers", {}, { show: "closed" })).toContain(en.admin.noClosedSellers);
  });

  it("offer no decision on one whose shop is closed", async () => {
    const detail = { ...shop(1, "pending"), legal: { town: STANDS, place_name: null, trade_name: "Shop 1", legal_name: "Somebody", tin: null, licence_number: null, shop_address: "Bole", contact_phone: "+251911000000" }, earlier_shops: [], documents: [], checks: {}, verification_level: 0, shop_visited_at: null, seen_how: null, delivery: SENDS, verified_at: null, recheck_due_on: null, rules_version: null, rules_accepted_at: null, payout_accounts: [], members: [], ended: { delivered: 0, all_back: 0, part_back: 0, another_piece: 0, given_back_santim: 0 } };
    answers = (path) => (path.includes("{seller_id}") ? detail : undefined);
    const closed = await page("admin/(desk)/sellers/[id]", { id: ID(1) });
    expect(closed).toContain(en.admin.closedUndecided);
    expect(closed).not.toContain(en.admin.rejectReasonHint);
    detail.status = "applied";
    const open = await page("admin/(desk)/sellers/[id]", { id: ID(1) });
    expect(open).toContain(en.admin.rejectReasonHint);
    expect(open).toContain(en.labels.reviewState.pending);
  });
});

describe("a form whose rules changed", () => {
  it("knows both refusals and no other", async () => {
    const { rulesChanged } = await import("../lib/rules-changed");
    expect(["markx_rules_changed", "rules_not_accepted", "tin_taken", "network_unavailable"].map(rulesChanged)).toEqual([true, true, false, false]);
    for (const t of [en, am]) expect(t.apiErrors.markx_rules_changed).not.toMatch(/Load the page|ገጹን እንደገና/);
  });
});
