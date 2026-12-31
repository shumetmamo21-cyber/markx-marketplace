// The small repairs of D-128 on the pages, drawn without a browser from answers
// of the API that stand here. In a real browser: e2e/small-repairs.mjs and
// e2e/correct-email.mjs.
import { readFileSync } from "node:fs";

import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => "/en/account", useSearchParams: () => new URLSearchParams() }));
let me: Record<string, unknown> = {};
let mailOn = true;
// Where the goods should go is a cookie of the browser (D-180): none is said here.
vi.mock("@/lib/here", () => ({ myPlace: async () => null }));
vi.mock("@/lib/session", () => ({
  getMe: async () => me,
  getSignedIn: async () => me,
  shopRefuses: async () => null,
  getSignInMethods: async () => ({ email: true, telegram: true, sms: false, staff_phone_password: false, password_min_length: 10 }),
  getEmailOffer: async () => ({ on: mailOn, reset_minutes: 30, confirm_hours: 24 }),
}));
vi.mock("./TelegramConnection", () => ({ TelegramConnection: () => createElement("i", null, "TELEGRAM") }));
let answers: Record<string, unknown> = {};
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({ GET: async (path: string) => (path in answers ? { data: answers[path], response: { status: 200 } } : { error: { error: { code: "unknown" } }, response: { status: 500 } }) }),
}));

import AccountPage from "../app/[lang]/(shop)/account/page";
import SellerOrderPage from "../app/[lang]/seller/[sellerId]/orders/[orderId]/page";
import OverviewPage from "../app/[lang]/seller/[sellerId]/page";
import { digitalWords } from "@/lib/checkout-steps";
import { fill, type Messages } from "@/lib/i18n";
import { describeNotification } from "@/lib/notifications";
import { stillMissing } from "@/lib/shops";
import { SubmitApplicationForm } from "./seller/ApplicationForms";
import { BRAND } from "@/lib/brand";

type Page = (props: never) => Promise<ReactElement>;
const ID = "11111111-1111-4111-8111-111111111111";
const both = [["en", en], ["am", am]] as unknown as ["en" | "am", Messages][];
const draw = async (page: unknown, lang: "en" | "am" = "en", query: Record<string, string> = {}) =>
  renderToStaticMarkup(await (page as Page)({ params: Promise.resolve({ lang, sellerId: ID, orderId: ID, id: ID }), searchParams: Promise.resolve(query) } as never)).replaceAll("&amp;", "&").replaceAll("&#x27;", "'");
const source = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("an address that is not confirmed yet (F-38, D-128)", () => {
  const part = async (lang: "en" | "am" = "en") => /<section id="sign-in-ways".*?<\/section>/s.exec(await draw(AccountPage, lang, { show: "security" }))![0];
  beforeEach(() => {
    mailOn = true;
    answers = {};
    me = { id: ID, name: "Sara", phone: null, email: "sara@exmaple.com", email_confirmed: false, new_email: null, has_password: true, sellers: [], unread_notifications: 0, language: "en", session_kind: "customer" };
  });

  it("can be corrected with the password, where this server sends email; not once it is confirmed, nor without a password of its own", async () => {
    for (const [lang, t] of both) {
      const shown = await part(lang);
      expect(shown).toContain(t.email.correctTitle);
      expect(shown).toContain(fill(t.email.correctLead, { email: "sara@exmaple.com" }));
      const form = /<details data-correct-email="">.*?<\/details>/s.exec(shown)![0];
      // Sent in the body also when the page's scripts have not run yet (D-122).
      expect(form).toMatch(/<form [^>]*method="post"/);
      expect(form).toMatch(/<input[^>]*name="email"[^>]*>/);
      expect(/<input[^>]*name="password"[^>]*>/.exec(form)![0]).toMatch(/type="password".*autoComplete="current-password"/i);
      expect(form).toContain(`>${t.email.correct}</button>`);
      expect(shown).not.toContain("data-new-email");
    }
    for (const change of [{ email_confirmed: true }, { has_password: false }]) {
      me = { ...me, ...change };
      expect(await part()).not.toContain("data-correct-email");
      me = { ...me, email_confirmed: false, has_password: true };
    }
    mailOn = false;
    expect(await part()).not.toContain("data-correct-email");
    expect(await part()).toContain(en.email.notConfirmedWhy);
  });

  it("shows the corrected one while it waits, and never says whether somebody else has it", async () => {
    me.new_email = "sara@example.com";
    for (const [lang, t] of both) {
      const shown = await part(lang);
      expect(shown).toContain(fill(t.email.waitingFor, { email: "sara@example.com" }));
      expect(shown).toContain("sara@exmaple.com");
    }
    // What is said then is true for an address somebody has as well as for a free one.
    expect(en.email.waitingFor).toContain(`No link comes if another ${BRAND} account has it.`);
    expect(en.email.correctSent).toMatch(new RegExp(String.raw`^If no other ${BRAND} account has this address, `));
    // The same words when it is asked for again: the link from before then still works (D-122).
    for (const t of [en, am]) expect(t.email.correctSent).not.toMatch(/[Oo]lder links|የቀድሞዎቹ/);
    // Asked for again, too: the words of a link that surely comes are for the account's own address.
    const settings = source("./EmailSettings.tsx");
    expect(settings).toContain("fill(corrected ? t.email.correctSent : t.email.confirmSent, { hours })");
    expect(source("../app/[lang]/(shop)/account/page.tsx")).toContain("corrected={Boolean(me.new_email)}");
    // Opened where nobody is signed in: the new address signs nobody in yet.
    expect(en.email.confirmSignIn).toContain("If you corrected your address, sign in with the one you used until now.");
    expect(am.email.confirmSignIn).toContain("አድራሻዎን አስተካክለው ከሆነ፣ እስካሁን በተጠቀሙበት ይግቡ።");
    // The page behind the link names the address it is for.
    expect(source("../app/[lang]/(shop)/confirm-email/page.tsx")).toContain("address: me.new_email ?? me.email ?? null");
  });

  it("is told of afterwards, in words and with the way to where it stands", () => {
    for (const [lang, t] of both) {
      const { text, href } = describeNotification(t, lang, { template: "auth.email_corrected", params: {} });
      expect(text).toBe(t.notifications.auth_email_corrected);
      expect(href).toBe(`/${lang}/account?show=security`);
    }
  });
});

describe("an application (D-128)", () => {
  const MISSING = ["document:owner_id", "document:tin_certificate", "payout_account"];
  beforeEach(() => {
    me = { id: ID, sellers: [{ seller_id: ID, status: "applied", capabilities: ["change_legal_details"] }] };
  });
  const overview = async (missing: string[], lang: "en" | "am" = "en") => {
    answers = { "/api/v1/seller/{seller_id}": { id: ID, status: "applied", review_state: "draft", role: "owner", verification_level: 0, capabilities: ["change_legal_details"], checks: {}, missing, review_note: null, store: { name: "Hana Phones" } }, "/api/v1/seller/{seller_id}/documents": [], "/api/v1/seller/{seller_id}/payout-accounts": [], "/api/v1/seller/{seller_id}/legal": { legal_name: "Hana Trading PLC", trade_name: "Hana Phones", tin: null, licence_number: null, contact_phone: "+251911000000", shop_address: "Bole" }, "/api/v1/seller/owed": { bills: [] } };
    return draw(OverviewPage, lang);
  };

  it("says what is missing before it can be sent, and is sent with one press once nothing is", async () => {
    for (const [lang, t] of both) {
      const shown = await overview(MISSING, lang);
      const button = new RegExp(`<button[^>]*>${t.seller.submit}</button>`).exec(shown)![0];
      expect(button).toMatch(/ disabled=""/);
      expect(button).toContain('type="button"');
      const [, by] = /aria-describedby="([^"]+)"/.exec(button)!;
      const items = [t.labels.docType.owner_id, t.labels.docType.tin_certificate, t.seller.payoutTitle].join(lang === "am" ? "፣ " : ", ");
      expect(shown).toContain(`<p id="${by}" class="text-sm font-semibold">${fill(t.seller.submitWaits, { items })}</p>`);
      // A box for each stands above (D-156), where the list with the way to each stood.
      expect(shown.indexOf(`>${t.seller.missingTitle}</h2>`)).toBeLessThan(shown.indexOf(button));
    }
    const shown = await overview([]);
    const button = new RegExp(`<button[^>]*>${en.seller.submit}</button>`).exec(shown)![0];
    expect(button).toContain('type="submit"');
    expect(button).not.toContain(' disabled=""');
    expect(shown).not.toContain("data-still-missing");
  });

  it("names what it does not know rather than leaving it out", () => {
    expect(stillMissing(en as unknown as Messages, "en", ["document:something_new", "a_new_step"])).toBe("something_new, a_new_step");
    expect(stillMissing(en as unknown as Messages, "en", [])).toBe("");
    expect(renderToStaticMarkup(createElement(SubmitApplicationForm, { sellerId: ID, missing: "", t: en as unknown as Messages }))).toContain('type="submit"');
  });
});

describe(`a problem that ${BRAND} has decided (D-128)`, () => {
  it("shows the shop the decision and takes nothing more; what was said last stands under the heading", async () => {
    const problem = { stage: "done", wish: "unknown", goods: [], offer: null, settled_by: null, done_by: null, staff_why: null, problem_type: "damaged", description: "The box was open.", status: "resolved", decision: "seller_refunded", decision_due_at: "2026-12-05T09:00:00Z", messages: [] };
    const order = {
      id: ID, order_code: "MX-ABC123", status: "refunded", placed_at: "2026-12-01T09:00:00Z", delivery_method: "shop_collection", items: [], events: [], shipment: {}, problem, delivery_area: { area_name_am: "ቦሌ", area_name_en: "Bole" },
      items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0, fee_rate_bps: 0, fee: null, fee_santim: 0, has_gate_photo: false, buyer: null, closed_reason: null, paid_at: null, response_deadline: "2026-12-01T10:00:00Z",
    };
    me = { id: ID, sellers: [{ seller_id: ID, status: "active", capabilities: ["handle_orders"] }] };
    answers = { "/api/v1/seller/{seller_id}/orders/{seller_order_id}": order, "/api/v1/seller/{seller_id}/orders/{seller_order_id}/problem/photos": [] };
    const shown = await draw(SellerOrderPage);
    expect(shown).toContain(fill(en.orders.problemDecision, { decision: en.seller.decisionRefunded }));
    expect(shown).not.toContain('name="body"');
    expect(shown).not.toContain('type="file"');
    // Both pages have a place for words that outlive the form, and the two
    // forms say there that nothing was added.
    for (const [page, card] of [["../app/[lang]/seller/[sellerId]/orders/[orderId]/page.tsx", "./seller/ShopProblemCard.tsx"], ["../app/[lang]/(shop)/orders/[id]/page.tsx", "./ProblemCard.tsx"], ["../app/[lang]/(shop)/track/[id]/page.tsx", "./ProblemCard.tsx"]] as const) {
      expect(source(page)).toMatch(/<Notices/);
      expect(source(page)).toContain(`<${card.match(/(\w+)\.tsx/)![1]}`);
      expect(source(card).match(/decided[:=]/g)?.length).toBe(2);
    }
    for (const form of ["./ProblemMessageForm.tsx", "./PhotoUpload.tsx"]) expect(source(form)).toMatch(/code === DECIDED && say\) \{\s+say\((words\.)?decided, true\);\s+return true;/);
    expect(source("../lib/problems.ts")).toContain('"problem_already_resolved"');
    expect(source("../../../api/markx/orders/service.py")).toContain('Conflict("problem_already_resolved"');
    expect(source("../../../api/markx/images/service.py")).toContain('Conflict("problem_already_resolved"');
  });
});

describe("the checkout pages (D-128)", () => {
  it("send only the words about digital items they show, far fewer than all of them", () => {
    const weight = (words: object) => new TextEncoder().encode(JSON.stringify(words)).length;
    for (const [, t] of both) {
      for (const who of ["guest", "buyer"] as const) {
        const sent = digitalWords(who, t.digital);
        for (const [word, text] of Object.entries(sent)) expect(text, word).toBe(t.digital[word as keyof Messages["digital"]]);
        expect(weight(sent)).toBeLessThan(weight(t.digital) * 0.25);
      }
    }
    expect(source("../app/[lang]/(shop)/checkout/guest/page.tsx")).toContain('digital: digitalWords("guest", t.digital)');
    expect(source("../app/[lang]/(shop)/checkout/page.tsx")).toContain('digital: digitalWords("buyer", t.digital)');
  });
});
