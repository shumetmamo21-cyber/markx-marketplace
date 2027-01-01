// D-156: a shop applies in one sitting. One page with a box for each paper and for the
// account; nobody chooses which paper it is; and staff look at the papers on one page.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../../messages/am.json";
import { SENDS, STANDS } from "@/lib/api/examples.test.data";
import en from "../../../messages/en.json";
import { PAPERS } from "../../lib/shops";
import { PAPER, shrinkPlan } from "../../lib/shrink-photo";
import { ACCOUNT_FIELDS, APPLICATION_FIELDS, dropTyped, END_FIELDS, KEPT_DAYS, keepTyped, LEGAL_FIELDS, typedBefore } from "../../lib/typed-kept";
import { BRAND } from "@/lib/brand";

const ID = "0193a7c2-0000-7000-8000-000000000001";
let me: object = {};
let answers: Record<string, unknown> = {};
vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<object>()),
  useRouter: () => ({}),
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));
vi.mock("@/lib/session", () => ({ getMe: async () => me, getSignedIn: async () => me }));
vi.mock("@/lib/messages", () => ({ getMessages: async (lang: string) => (lang === "am" ? am : en) }));
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => ({ data: answers[path], response: { status: answers[path] === undefined ? 404 : 200 } }) }),
}));
const SHOP = "/api/v1/seller/{seller_id}";
const page = async (file: string, lang = "en") => {
  const Page = ((await import(/* @vite-ignore */ `../../app/[lang]/${file}/page.tsx`)) as { default: (props: object) => Promise<ReactElement> }).default;
  return renderToStaticMarkup(createElement("div", null, await Page({ params: Promise.resolve({ lang, sellerId: ID, id: ID }), searchParams: Promise.resolve({}) })));
};
const paper = (doc_type: string, review_status = "pending", more = {}) => ({ id: `${ID.slice(0, -4)}${doc_type.length.toString().padStart(4, "0")}`, doc_type, review_status, review_note: null, expires_on: null, content_type: "image/jpeg", size_bytes: 1, created_at: "2026-12-25T09:00:00Z", ...more });
const LEGAL = { town: STANDS, place_name: null, legal_name: "Hana Trading PLC", trade_name: "Hana Phones", tin: "0012345678", licence_number: "L-1", contact_phone: "+251911000000", shop_address: "Bole, by the church" };
const ACCOUNT = { id: ID, kind: "bank", provider_name: "Demo Bank", account_name: "Hana Trading PLC", account_last4: "6789", status: "active", effective_from: "2026-12-25T09:00:00Z" };
const applying = (more: object = {}, documents: object[] = [], accounts: object[] = []) => {
  me = { id: ID, step_proof_needed: "password", sellers: [{ seller_id: ID, status: "applied", review_state: "draft", capabilities: ["change_legal_details", "change_payout_account"] }] };
  answers = {
    [SHOP]: { id: ID, kind: "business", status: "applied", review_state: "draft", role: "owner", verification_level: 0, capabilities: ["change_legal_details"], checks: {}, missing: [], review_note: null, submitted_at: null, store: { name: "Hana Phones" }, ...more },
    [`${SHOP}/documents`]: documents, [`${SHOP}/payout-accounts`]: accounts, [`${SHOP}/legal`]: LEGAL, "/api/v1/seller/owed": { bills: [] },
  };
};
const boxes = (html: string) => [...html.matchAll(/data-box="(sent|missing)"[^>]*><div><h3[^>]*>([^<]*)</g)].map((found) => [found[2]!.replace("&#x27;", "'"), found[1]]);

beforeEach(() => applying());

describe("the page of an application", () => {
  it(`has a box for each paper that ${BRAND} asks for, and for the account, and no list to choose from`, async () => {
    const api = readFileSync(fileURLToPath(new URL("../../../../api/markx/sellers/service.py", import.meta.url)), "utf8");
    for (const [kind, types] of Object.entries(PAPERS)) {
      const asked = new RegExp(`SellerKind\\.${kind.toUpperCase()}: \\(([^)]*)\\)`).exec(api)![1]!;
      expect([...asked.matchAll(/DocumentType\.([A-Z_]+)/g)].map((found) => found[1]!.toLowerCase()), kind).toEqual([...types]);
    }
    for (const [lang, t] of [["en", en], ["am", am]] as const) {
      const html = await page("seller/[sellerId]", lang);
      expect(boxes(html)).toEqual([...PAPERS.business.map((type) => [t.labels.docType[type], "missing"]), [t.seller.payoutTitle, "missing"]]);
      for (const type of PAPERS.business) {
        expect(html).toContain(t.applying[`good_${type}`]);
        expect(html).toMatch(new RegExp(`<input[^>]*type="file"[^>]*name="${type}"`));
      }
      expect(html).not.toContain('name="doc_type"');
      expect(html).toContain(t.applying.numberNotKept);
    }
    applying({ kind: "individual" });
    expect(boxes(await page("seller/[sellerId]")).map(([title]) => title)).toEqual([en.labels.docType.owner_id, en.seller.payoutTitle]);
  });

  it("asks for the day of a paper that has one, once its photo is there", async () => {
    const days = async () => (await page("seller/[sellerId]")).match(/type="date"/g)?.length ?? 0;
    expect(await days()).toBe(0);
    applying({}, PAPERS.business.map((type) => paper(type)));
    expect(await days()).toBe(2); // the identity card and the licence
  });

  it("says what is sent, what is right and what is not, and takes no other photo of what is right", async () => {
    applying({ review_state: "needs_documents", missing: ["document:business_licence"] }, [paper("owner_id", "accepted"), paper("business_licence", "rejected", { review_note: "Cut off" }), paper("tin_certificate"), paper("shop_photo")], [ACCOUNT]);
    const html = await page("seller/[sellerId]");
    // Staff may have asked for a paper that has no box of its own.
    expect(boxes(html)).toEqual([...PAPERS.business.map((type) => [en.labels.docType[type], type === "business_licence" ? "missing" : "sent"]), [en.applying.otherTitle, "missing"], [en.seller.payoutTitle, "sent"]]);
    expect(html).toContain(en.applying.right);
    expect(html).toContain("Not right yet: Cut off");
    expect([...html.matchAll(/type="file"[^>]*name="([a-z_]+)"/g)].map((found) => found[1])).toEqual(["business_licence", "tin_certificate", "shop_photo", "other"]);
    expect(html).toContain("Ending in 6789");
  });

  it("shows the last of the other papers that staff asked for, and every one before it", async () => {
    const other = (n: number, status: string, more = {}) => ({ ...paper("other", status, more), id: `0193a7c2-0000-7000-8000-00000000009${n}` });
    applying({ review_state: "needs_documents" }, [...PAPERS.business.map((type) => paper(type, "accepted")), other(1, "accepted"), other(2, "rejected", { review_note: "Another letter" })], [ACCOUNT]);
    const html = await page("seller/[sellerId]");
    expect(html).toContain("Not right yet: Another letter");
    expect(html.match(new RegExp(`>${en.labels.docType.other} · `, "g"))).toHaveLength(1);
    expect(html).toMatch(/type="file"[^>]*name="other"/);
  });

  it("sends from the same page as soon as nothing is missing, and says afterwards what happens next", async () => {
    applying({}, PAPERS.business.map((type) => paper(type)), [ACCOUNT]);
    answers["/api/v1/me/news"] = { by: "none", telegram_refuses: false, can_connect_telegram: false, email_to_do: null, bot_link: null, phone_offered: false };
    const before = await page("seller/[sellerId]");
    expect(before).toMatch(new RegExp(`<button type="submit"[^>]*>${en.seller.submit}</button>`));
    // Nobody waits for an answer yet.
    expect(before).not.toContain(en.reach.applicant);
    // How the answer really comes (D-207), and with it every way that is still to be had.
    const news = (by: string, more = {}) => ({ by, telegram_refuses: false, can_connect_telegram: false, email_to_do: null, bot_link: null, phone_offered: false, ...more });
    const [connected, none, off] = [{ available: true, state: "connected" }, { available: true, state: "none" }, { available: false, state: "none" }];
    const refuses = news("none", { telegram_refuses: true, bot_link: "https://t.me/a_bot" });
    for (const [telegram, by, said, never] of [
      [connected, news("telegram"), ["nextTelegram"], ["nextConnect"]],
      [none, news("none"), ["nextConnect"], ["nextTelegram", "nextEmail"]],
      [none, news("email"), ["nextEmail", "nextConnect"], ["nextTelegram"]],
      [off, news("email"), ["nextEmail"], ["nextConnect", "nextMessages"]],
      [off, news("phone"), ["nextPhone"], ["nextMessages"]],
      [off, news("none"), ["nextMessages"], ["nextTelegram", "nextConnect"]],
      [connected, refuses, ["nextMessages"], ["nextTelegram", "nextConnect"]],
    ] as const) {
      applying({ review_state: "pending" });
      answers["/api/v1/me/telegram"] = telegram;
      answers["/api/v1/me/news"] = by;
      const html = await page("seller/[sellerId]");
      for (const words of [en.applying.nextTitle, en.applying.next1, en.applying.next2, ...said.map((one) => en.applying[one])]) expect(html, words).toContain(words);
      for (const one of never) expect(html, one).not.toContain(en.applying[one]);
      // Whom nothing reaches reads it, with the way out of it; and nothing of orders, which there are none of yet.
      expect(html.includes(en.reach.applicant)).toBe(by.by === "none");
      expect(html.includes('href="https://t.me/a_bot"')).toBe(by === refuses);
      expect(html).not.toContain(en.reach.shop);
      expect(html).not.toContain("data-box");
    }
  });

  it("is where the old pages of the papers and the account lead while the shop applies", async () => {
    for (const file of ["documents", "payout"]) await expect(page(`seller/[sellerId]/${file}`)).rejects.toThrow(`redirect /en/seller/${ID}#missing`);
  });
});

describe("what the phone keeps", () => {
  beforeEach(() => {
    const kept = new Map<string, string>();
    vi.stubGlobal("localStorage", { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value), removeItem: (key: string) => void kept.delete(key) });
  });

  it("is never an account number or a password", () => {
    const all = [APPLICATION_FIELDS, LEGAL_FIELDS, ACCOUNT_FIELDS, END_FIELDS].flatMap((fields) => [...fields] as string[]);
    for (const never of ["account_number", "password"]) expect(all).not.toContain(never);
    expect([...ACCOUNT_FIELDS]).toEqual(["kind", "provider_name", "account_name"]);
  });

  it("is each form's own, for some days, and goes when it was sent", () => {
    const now = Date.parse("2026-12-25T09:00:00Z");
    keepTyped("new:a", { legal_name: "Hana" }, now);
    keepTyped("new:b", { legal_name: "Abel" }, now);
    expect(typedBefore("new:a", now)).toEqual({ legal_name: "Hana" });
    dropTyped("new:a", now);
    expect([typedBefore("new:a", now), typedBefore("new:b", now)]).toEqual([null, { legal_name: "Abel" }]);
    expect(typedBefore("new:b", now + KEPT_DAYS * 86_400_000)).toBeNull();
  });
});

describe("a photo of a paper", () => {
  it("is made smaller, but not so small as a product's", () => {
    expect(shrinkPlan({ type: "image/jpeg", size: 22_000_000 }, { width: 8160, height: 6144 }, PAPER)).toEqual({ shrink: true, width: 3000, height: 2259, type: "image/jpeg" });
    expect(shrinkPlan({ type: "image/jpeg", size: 1_200_000 }, { width: 2900, height: 2000 }, PAPER)).toEqual({ shrink: false, reason: "already_small" });
  });
});

describe("the staff's page of one application", () => {
  it("opens each paper on the page, beside what the shop wrote, with two answers below it", async () => {
    const detail = { id: ID, status: "applied", review_state: "pending", submitted_at: null, legal: LEGAL, earlier_shops: [], documents: [paper("business_licence"), paper("shop_photo", "rejected", { review_note: "Too dark" })], payout_accounts: [ACCOUNT], checks: {}, verification_level: 0, shop_visited_at: null, seen_how: null, delivery: SENDS, verified_at: null, recheck_due_on: null, rules_version: null, rules_accepted_at: null, members: [] };
    answers = { "/api/v1/admin/sellers/{seller_id}": detail };
    const html = await page("admin/(desk)/sellers/[id]");
    const [, licence, photo] = html.split(/data-paper=/);
    for (const words of [en.admin.paperOpen, en.admin.paperRight, en.admin.paperWrong, "Hana Trading PLC", "Hana Phones", "0012345678", "L-1"]) expect(licence).toContain(words);
    expect(photo).toContain("Bole, by the church");
    expect(photo).toContain("Too dark");
    expect(html).toContain("Papers that nobody has looked at yet: 1");
    expect(html).toContain("Ending in 6789");
    // What is asked for begins with what is not right.
    expect(html).toContain('value="Photo of the shop: Too dark"');
    expect(html).not.toMatch(/target="_blank"/);
    // The approval stands below the papers, as before.
    expect(html.indexOf(en.admin.approveTitle)).toBeGreaterThan(html.lastIndexOf("data-paper"));
  });
});
