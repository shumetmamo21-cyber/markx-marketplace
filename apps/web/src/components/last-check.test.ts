// D-191, the last check of D-187 to D-190: what a shop reads once it has closed, and of a payment of which
// another amount came than it had said.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { Messages } from "@/lib/i18n";
import { tellNextPage } from "@/lib/next-page";
import { ShopSaid } from "./BillPaid";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}) }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
vi.mock("@/lib/api/server", () => ({ serverApi: async () => ({ GET: async () => ({ data: undefined, response: { status: 200 } }) }) }));
vi.mock("@/lib/session", () => ({ hidesSomething: async () => false }));
vi.mock("@/lib/here", () => ({ myPlace: async () => null }));

describe("a shop that has just closed", () => {
  afterEach(() => tellNextPage(null));

  it("is told so on the page it goes on to, in both languages, and nobody else is", async () => {
    const { default: HomePage } = await import("../app/[lang]/(shop)/page");
    const home = async (lang: string) => renderToStaticMarkup(await HomePage({ params: Promise.resolve({ lang }), searchParams: Promise.resolve({}) } as never));
    expect(await home("en")).not.toContain("is closed.");
    tellNextPage("shop-closed", "Selam Mobile");
    expect(await home("en")).toMatch(/role="status"[^>]*>Selam Mobile is closed\. /);
    expect(await home("am")).toContain("Selam Mobile ተዘግቷል።");
  });
});

describe("a payment of which another amount came", () => {
  const said = { id: "c", said_at: "2026-12-30T09:00:00Z", paid_on: "2026-12-30", method: "telebirr", amount_santim: 100_00, reference: "R", answer: "part", answered_at: "2026-12-30T10:00:00Z", answer_words: null };
  const came = (over: object = {}) => ({ kind: "paid", at: said.answered_at, amount_santim: 60_00, for_bill_santim: 60_00, ...over });
  const read = (payments: object[], lang: "en" | "am" = "en") => renderToStaticMarkup(createElement(ShopSaid, { bill: { status: "sent", claim: null, claims: [said], payments } as never, lang, t: (lang === "am" ? am : en) as unknown as Messages }));

  it("is said with what came", () => {
    expect(read([came({ at: "2026-12-29T10:00:00Z", amount_santim: 5_00 }), came()])).toContain("You had said ETB 100 (30 Dec 2026). What came is ETB 60.");
    expect(read([came()], "am")).toContain("የደረሰው 60 ብር ነው።");
    // Never another payment's amount.
    expect(read([came({ at: "2026-12-29T10:00:00Z" })])).not.toContain("What came is");
  });
});
