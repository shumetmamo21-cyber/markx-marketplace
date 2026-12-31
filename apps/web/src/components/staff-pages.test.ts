import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import { BRAND } from "@/lib/brand";

// The staff's lists (D-148): a list that could not be read never says that nothing waits,
// and one that a role may not open says that.
vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => "/en/admin", useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/session", () => ({
  getMe: async () => ({ staff: { role: "super_admin", capabilities: ["approve_money", "change_fees", "handle_cases"] } }),
  getSignedIn: async () => ({ staff: { role: "super_admin", capabilities: ["approve_money", "change_fees", "handle_cases"] } }),
}));
vi.mock("@/lib/messages", () => ({ getMessages: async () => en }));
let answer: { data?: unknown; status: number } = { status: 500 };
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => (path === "/api/v1/help" ? { data: undefined, response: { status: 500 } } : { data: answer.data, response: { status: answer.status } }) }),
}));

const page = async (name: string, query: Record<string, string> = {}) => {
  const Page = ((await import(/* @vite-ignore */ `../app/[lang]/admin/(desk)/${name}page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
  return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang: "en", id: "00000000-0000-4000-8000-000000000001" }), searchParams: Promise.resolve(query) })));
};
const LISTS = ["problems/", "sellers/", "listings/", "dispatch/", "catalog/", "products/", "reviews/", "reports/", "audit/", "invitations/", "staff/", "settings/", "delivery/"];

describe("the staff's lists", () => {
  beforeEach(() => {
    answer = { status: 500 };
  });
  it.each(["", ...LISTS, "bills/", "fees/", "search/", "sellers/[id]/", "bills/[id]/"])("/admin/%s is an error with “Try again” when it could not be read", async (name) => {
    await expect(page(name)).rejects.toThrow("the API answered 500");
  });
  it.each([...LISTS, "search/", "sellers/[id]/"])("/admin/%s says so to a role that may not open it", async (name) => {
    answer = { status: 403 };
    expect(await page(name)).toContain(en.admin.notAllowed);
  });
  it(`say that nothing waits when that is what ${BRAND} answers`, async () => {
    answer = { status: 200, data: [] };
    expect(await page("problems/")).toContain(en.admin.noProblems);
    expect(await page("sellers/")).toContain(en.admin.noSellers);
    answer = { status: 200, data: { waiting: [], goal: null } };
    expect(await page("")).toContain(en.today.nothing);
  });
  it.each(["products/", "catalog/"])("/admin/%s says which language a product's name is in", async (name) => {
    answer = { status: 200, data: [{ id: "1", slug: "jebena", name: "ነጭ ጀበና", category: "Home", status: "approved", image_count: 0, photo_count: 0, created_at: "2026-12-01T09:00:00Z", proposed_by_seller_id: null }] };
    expect(await page(name)).toMatch(/lang="am"[^>]*>ነጭ ጀበና</);
  });
  it("tell an order that nobody has from one that could not be asked for", async () => {
    await expect(page("orders/", { code: "MX-ACDEFG" })).rejects.toThrow("the API answered 500");
    answer = { status: 404 };
    expect(await page("orders/", { code: "MX-ACDEFG" })).toContain(en.admin.notFound);
    answer = { status: 403 };
    expect(await page("orders/", { code: "MX-ACDEFG" })).toContain(en.admin.notAllowed);
  });
});
